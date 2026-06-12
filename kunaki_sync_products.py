#!/usr/bin/env python3
"""
Kunaki Product Registry Sync

Logs in, reads the publisher's Products List, and records every product's
PX… Product ID + title into the registry JSON. This is how a freshly-created
product's Product ID is collected: Kunaki assigns it after production
transmission (hours after submission), so it appears here once ready.

Run on a schedule to keep the registry current and to backfill PIDs for
products that were submitted but hadn't finished transmitting yet.

Usage:
    KUNAKI_USER_ID=you@email.com KUNAKI_PASSWORD=pw \
      python kunaki_sync_products.py [--registry path/to/kunaki-products.json]

Exit code 0 always (a sync that finds nothing new is still a success).
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

try:
    import nodriver as uc
except ImportError:
    print("ERROR: nodriver not installed. Run: pip install nodriver")
    sys.exit(1)

import kunaki_create_product as k

DEFAULT_REGISTRY = Path(__file__).parent / "kunaki-products.json"

# Pull (PID, title) pairs from the Products List. Each product row has a
# "configure physical options" link to productconfig.asp?PID=PX…; the title is
# the most prominent text in the same row.
EXTRACT_JS = r"""
(function(){
  var out = [];
  var links = document.querySelectorAll('a[href*="productconfig.asp?PID="]');
  links.forEach(function(a){
    var m = a.getAttribute('href').match(/PID=(PX[0-9A-Z]{8})/i);
    if(!m) return;
    var pid = m[1].toUpperCase();
    // Walk up to the enclosing row, then grab a plausible title.
    var row = a.closest('tr') || a.parentElement;
    var title = '';
    if(row){
      // Prefer bold/strong/heading text; else the longest text cell.
      var strong = row.querySelector('b,strong,h1,h2,h3,font[size]');
      if(strong) title = strong.innerText.trim();
      if(!title){
        var best = '';
        row.querySelectorAll('td').forEach(function(td){
          var t = td.innerText.trim();
          if(t.length > best.length && !/configure|view|download|delete|virtual|option/i.test(t)) best = t;
        });
        title = best;
      }
    }
    out.push({pid: pid, title: (title||'').replace(/\s+/g,' ').slice(0,120)});
  });
  // De-dup by pid.
  var seen = {}, res = [];
  out.forEach(function(o){ if(!seen[o.pid]){ seen[o.pid]=1; res.push(o); } });
  // Return a JSON string — nodriver's evaluate mangles arrays of objects.
  return JSON.stringify(res);
})()
"""


async def run(registry_path: Path, today: str) -> int:
    uid = os.environ.get("KUNAKI_USER_ID", "")
    pw = os.environ.get("KUNAKI_PASSWORD", "")
    if not uid or not pw:
        print("ERROR: set KUNAKI_USER_ID and KUNAKI_PASSWORD.")
        return 1

    browser = await uc.start(headless=True,
                             browser_args=["--no-first-run", "--no-default-browser-check"])
    tab = browser.main_tab
    try:
        print("[sync] Logging in…")
        if not await asyncio.wait_for(k.login(tab, uid, pw), timeout=90):
            print("[sync] FAILED login.")
            return 1
        await tab.get(k.ACCOUNT_URL)
        await asyncio.sleep(3)
        raw = await tab.evaluate(EXTRACT_JS)
        try:
            products = json.loads(raw) if isinstance(raw, str) else (raw or [])
        except (ValueError, TypeError):
            products = []
        print(f"[sync] Found {len(products)} product(s) in the account.")
    finally:
        browser.stop()

    # Load + update the registry.
    registry = {}
    if registry_path.exists():
        try:
            registry = json.loads(registry_path.read_text())
        except Exception:
            registry = {}
    catalog = registry.setdefault("_catalog", {})

    new_ids = []
    for p in products:
        pid, title = p.get("pid"), p.get("title", "")
        if not pid:
            continue
        if pid not in catalog:
            new_ids.append((pid, title))
        entry = catalog.setdefault(pid, {})
        if title and not entry.get("title"):
            entry["title"] = title
        entry["last_synced"] = today

    registry_path.write_text(json.dumps(registry, indent=2))
    print(f"[sync] Registry updated: {registry_path}")
    if new_ids:
        print("[sync] Newly registered product IDs:")
        for pid, title in new_ids:
            print(f"        {pid}  {title}")
    else:
        print("[sync] No new product IDs.")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Sync Kunaki product IDs into the registry")
    ap.add_argument("--registry", default=str(DEFAULT_REGISTRY), help="Path to registry JSON")
    ap.add_argument("--today", default="", help="Date stamp (YYYY-MM-DD); defaults to env or blank")
    args = ap.parse_args()
    today = args.today or os.environ.get("KUNAKI_SYNC_DATE", "")
    code = asyncio.run(run(Path(args.registry), today))
    sys.exit(code)


if __name__ == "__main__":
    main()
