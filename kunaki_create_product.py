#!/usr/bin/env python3
"""
Kunaki Product Creator — nodriver browser automation

Uses nodriver for anti-bot/stealth browser control.
nodriver patches Chrome at the binary level to bypass bot detection —
the approach that works where Playwright + flags does not.

Usage:
    pip install nodriver
    python kunaki_create_product.py --config path/to/product.json
"""

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Optional

try:
    import nodriver as uc
except ImportError:
    print("ERROR: nodriver not installed. Run: pip install nodriver")
    sys.exit(1)


# ─── URLs ──────────────────────────────────────────────────────────────────────

LOGIN_URL   = "https://kunaki.com/login2024.asp"
# After login, Kunaki lands the publisher on their products list.
ACCOUNT_URL = "https://kunaki.com/accounting/2024ProductsList.asp"

PRODUCT_URLS = {
    "cd":       "https://kunaki.com/product-cd.html",
    "dvd":      "https://kunaki.com/product-dvd.html",
    "bluray":   "https://kunaki.com/product-bluray.html",
    "vinyl":    "https://kunaki.com/product-vinyl.html",
    "cassette": "https://kunaki.com/product-cassette.html",
}

# ─── Artwork spec reference ────────────────────────────────────────────────────

ARTWORK_SPECS = {
    "cd_jewel": {
        "disc":      (1394, 1394, "Square disc print"),
        "front":     (1423, 1411, "Front cover"),
        "back":      (1423, 1411, "Inside insert (back)"),
        "tray":      (1772, 1385, "Tray card (includes both spines)"),
    },
    "cd_jacket": {
        "disc":      (1394, 1394, "Square disc print"),
        "cover":     (3000, 1500, "Jacket cover"),
    },
    "cd_dvdcase": {
        "disc":      (1394, 1394, "Square disc print"),
        "cover":     (3236, 2173, "DVD case cover + spine"),
        "insert":    (1500, 2175, "DVD case insert"),
    },
    # Verified against the live ProductSubmissionVinyl2023.asp form (recon 2026-06-18):
    # four artwork slots — front jacket, back jacket, Side A label, Side B label.
    "vinyl_12_black": {
        "front":     (3675, 3675, "Front vinyl jacket"),
        "back":      (3675, 3675, "Back vinyl jacket"),
        "disc_a":    (1200, 1200, "Side A record label"),
        "disc_b":    (1200, 1200, "Side B record label"),
    },
    "vinyl_12_picture": {
        "cover":     (3675, 3675, "12-inch jacket cover"),
        "picture_a": (3540, 3540, "Side A picture (under grooves)"),
        "picture_b": (3540, 3540, "Side B picture (under grooves)"),
    },
    "vinyl_7": {
        "cover":     (2185, 2185, "7-inch jacket cover"),
        "label_a":   (992,  992,  "Side A center label"),
        "label_b":   (992,  992,  "Side B center label"),
    },
    "cassette": {
        "label":     (1050, 496,  "Cassette label (full)"),
        "j_card":    (1200, 1110, "J-card (case card)"),
    },
}


# ─── Submission-form widget maps ────────────────────────────────────────────────
#
# Captured from the live canvas3/ProductSubmission2024.asp page. Each artwork
# slot is uploaded by the page's own StartFileUpload(fileId, btnId, progressId,
# formId) JS, which XHR-POSTs the form to ProductSubmissions/ArtworkSubmission.dll
# and, on HTTP 200, flips the button's value to "files uploaded".
#
# Maps config artwork-key -> (file_input_id, upload_button_id, progress_id, form_id).
# Add a new spec-key block here as each format/case is mapped against the live page.

ARTWORK_WIDGETS = {
    "cd_jewel": {
        "front": ("JewelCaseFrontFile",  "idFrontFileUpload",  "FrontProgressBar",  "MyFrontForm"),
        "back":  ("JewelCaseInsideFile", "idInsideFileUpload", "InsideProgressBar", "MyInsideForm"),
        "disc":  ("JewelCaseDiscFile",   "idDiscFileUpload",   "DiscProgressBar",   "MyDiscForm"),
        "tray":  ("JewelCaseBackFile",   "idBackFileUpload",   "BackProgressBar",   "MyBackForm"),
    },
    # 12" black vinyl — captured from live ProductSubmissionVinyl2023.asp (recon 2026-06-18).
    # Note Kunaki reuses the CD progress/form ids (Front/Inside/Disc/Back) across the
    # four vinyl slots; the file-input + button ids are the vinyl-specific part.
    "vinyl_12_black": {
        "front":  ("VinylFrontFile",  "idVinylFrontFileUpload", "FrontProgressBar",  "MyFrontForm"),
        "back":   ("VinylBackFile",   "idVinylBackFileUpload",  "InsideProgressBar", "MyInsideForm"),
        "disc_a": ("VinylDiscAFile",  "idVinylDiscAFileUpload", "DiscProgressBar",   "MyDiscForm"),
        "disc_b": ("VinylDiscBFile",  "idVinylDiscBFileUpload", "BackProgressBar",   "MyBackForm"),
    },
    # cd_jacket / cd_dvdcase / vinyl_12_picture / vinyl_7 / cassette: map when assets are available.
}

# Per-format navigation: the "Make new …" button on the products list, and the
# config-page submit that opens the audio+artwork submission form.
FORMAT_NAV = {
    "cd":    {"make_button": "Make new CD",    "upload_submit": "upload audio files"},
    "vinyl": {"make_button": "Make new Vinyl", "upload_submit": "upload Audio files and artwork"},
    # dvd / bluray / cassette: fill in after live recon with real assets.
}

# The vinyl config page (product-vinyl.html) shows several vinyl variants, each in its
# own <form>. The submit buttons are identically labelled, so we pick the right one by
# the form's action URL. Only 12_black is fully mapped (artwork widgets known); the
# others are navigable but need their own submission-form recon before they'll fill.
VINYL_SUBMIT_ACTION = {
    "12_black":   "ProductSubmissionVinyl2023.asp",
    "12_picture": "ProductSubmissionPictureVinyl2023.asp",
    "7":          "ProductSubmissionVinyl2024.asp",
    "color":      "ProductSubmissionColorVinyl2024.asp",
}

# Marker text shown on the post-submit ProductSubmissionStatus page = success.
SUBMIT_SUCCESS_MARKERS = (
    "transmitted to production",
    "product is ready",
    "received product information",
)
MARKER_STATUS_URL = "ProductSubmissionStatus"


def spec_key(cfg: dict) -> str:
    """Map product_type + case_type to an ARTWORK_SPECS / ARTWORK_WIDGETS key."""
    pt = cfg.get("product_type", "")
    case = (cfg.get("case_type", "") or "").lower()
    if pt == "cd":
        if case in ("jacket", "cardboard"):
            return "cd_jacket"
        if case in ("dvdcase", "dvd"):
            return "cd_dvdcase"
        return "cd_jewel"
    if pt == "vinyl":
        ct = (cfg.get("vinyl_type", "12_black") or "12_black")
        return f"vinyl_{ct}"
    return pt


# ─── Config ────────────────────────────────────────────────────────────────────

def load_config(path: str) -> dict:
    with open(path) as f:
        cfg = json.load(f)
    base = Path(path).parent

    def expand(p):
        if not p:
            return p
        p = Path(p)
        if not p.is_absolute():
            p = base / p
        return str(p.expanduser().resolve())

    def expand_audio(v):
        # A side may be a single path (str) or a list of track paths (vinyl).
        if isinstance(v, list):
            return [expand(a) for a in v]
        return expand(v)

    if "audio" in cfg:
        if isinstance(cfg["audio"], list):
            cfg["audio"] = [expand(a) for a in cfg["audio"]]
        elif isinstance(cfg["audio"], dict):
            cfg["audio"] = {k: expand_audio(v) for k, v in cfg["audio"].items()}
    if "artwork" in cfg:
        cfg["artwork"] = {k: expand(v) for k, v in cfg["artwork"].items()}
    return cfg


def validate_config(cfg: dict) -> list:
    errors = []
    for r in ["product_type", "title"]:
        if not cfg.get(r):
            errors.append(f"Missing required field: {r}")
    pt = cfg.get("product_type", "")
    if pt not in PRODUCT_URLS:
        errors.append(f"Unknown product_type '{pt}'. Valid: {list(PRODUCT_URLS.keys())}")
    audio = cfg.get("audio", [])
    if isinstance(audio, list):
        for a in audio:
            if not Path(a).exists():
                errors.append(f"Audio file not found: {a}")
    elif isinstance(audio, dict):
        for side, a in audio.items():
            paths = a if isinstance(a, list) else ([a] if a else [])
            for p in paths:
                if not Path(p).exists():
                    errors.append(f"Audio file not found ({side}): {p}")
        # Vinyl side limits: ≤ 9 tracks/side (TA1..TA9 / TB1..TB9 slots on the form).
        if cfg.get("product_type") == "vinyl":
            for side in ("side_a", "side_b"):
                n = len(audio.get(side, []) or [])
                if n > 9:
                    errors.append(f"{side} has {n} tracks; Kunaki vinyl allows max 9 per side")
    for key, path in cfg.get("artwork", {}).items():
        if path and not Path(path).exists():
            errors.append(f"Artwork file not found ({key}): {path}")
    return errors


# ─── nodriver helpers ──────────────────────────────────────────────────────────

async def _select_first(tab, *selectors, timeout=3):
    """Try CSS selectors in order; return first matching element or None."""
    for sel in selectors:
        try:
            elem = await tab.select(sel, timeout=timeout)
            if elem:
                return elem
        except Exception:
            pass
    return None


def _attr(element, name: str, default: str = "") -> str:
    """Read an attribute from a nodriver Element. .attrs is a plain sync dict."""
    return element.attrs.get(name, default)


async def _set_file_input(element, file_paths) -> bool:
    """
    Upload files to a <input type=file> element using nodriver's built-in
    send_file() method, which wraps CDP DOM.setFileInputFiles internally.
    """
    if isinstance(file_paths, str):
        file_paths = [file_paths]
    paths = [str(Path(p).resolve()) for p in file_paths if p and Path(p).exists()]
    if not paths:
        print("    [WARN] No valid file paths to upload")
        return False
    try:
        await element.send_file(*paths)
        return True
    except Exception as e:
        print(f"    [WARN] File upload error: {e}")
        return False


# ─── Browser automation ────────────────────────────────────────────────────────

async def login(tab, user_id: str, password: str) -> bool:
    """Log in to Kunaki.

    IMPORTANT: Kunaki's IIS server gates login2024.asp behind a Referer check
    (anti-hotlinking). A direct address-bar navigation (tab.get) sends NO
    Referer header and is rejected with "403 - Forbidden: Access is denied".
    A real user reaches the page by *clicking* the login link on the homepage,
    which attaches Referer: https://kunaki.com/. So we must do the same:
    load the homepage, then click the login link (JS navigation as fallback)
    so the browser sets the Referer for us.
    """
    debug_dir = Path(__file__).parent

    # Load the homepage so we have a same-origin document to navigate FROM.
    print("  → Loading kunaki.com homepage...")
    await tab.get("https://kunaki.com")
    await asyncio.sleep(2.5)

    # Reach the login page WITH a Referer by clicking the link, not tab.get().
    print("  → Clicking login link (sets Referer to satisfy IIS 403 gate)...")
    login_link = await _select_first(tab,
        'a[href*="login2024" i]',
        'a[href*="login" i]',
        timeout=3,
    )
    if login_link:
        await login_link.click()
    else:
        # Fallback: JS navigation still sends a Referer (unlike address-bar nav).
        print("  → No login link found; using JS navigation (still sets Referer)...")
        await tab.evaluate(f'window.location.href = "{LOGIN_URL}"')
    await asyncio.sleep(2)

    # Guard: if we still landed on a 403, surface it clearly.
    try:
        body_text = await tab.evaluate("document.body ? document.body.innerText : ''")
        if body_text and "403" in body_text and "Forbidden" in body_text:
            await tab.save_screenshot(str(debug_dir / "kunaki_debug_login.png"))
            print("  [FAIL] Login page returned 403 (Referer gate not satisfied).")
            print(f"  [INFO] Landed at: {tab.url}")
            return False
    except Exception:
        pass

    # Wait up to 15s for any input to appear
    print("  → Waiting for login form inputs...")
    email_input = None
    for attempt in range(15):
        email_input = await _select_first(tab,
            'input[name="UserID"]',
            'input[name="userid"]',
            'input[name="Email"]',
            'input[type="email"]',
            'input[name*="user" i]',
            'input[name*="email" i]',
            # Last resort: any non-password, non-hidden, non-submit input
            'input:not([type="password"]):not([type="hidden"]):not([type="submit"]):not([type="checkbox"]):not([type="radio"])',
            timeout=1,
        )
        if email_input:
            break
        await asyncio.sleep(1)

    if not email_input:
        all_inputs = await tab.select_all('input')
        info = [f"{_attr(i, 'name', '(no name)')}:{_attr(i, 'type', 'text')}" for i in all_inputs]
        print(f"  [WARN] Could not find email input. Inputs on page: {info}")
        await tab.save_screenshot(str(debug_dir / "kunaki_debug_login.png"))
        print(f"  [INFO] Debug screenshot: {debug_dir / 'kunaki_debug_login.png'}")
        return False

    print(f"  [DEBUG] Found email input after {attempt + 1}s")

    # Fill email
    await email_input.clear_input()
    await email_input.send_keys(user_id)

    # Fill password
    pw_input = await _select_first(tab,
        'input[name="Password"]',
        'input[name="password"]',
        'input[type="password"]',
        'input[name*="pass" i]',
    )
    if not pw_input:
        print("  [WARN] Could not find password input")
        await tab.save_screenshot(str(debug_dir / "kunaki_debug_login.png"))
        return False

    await pw_input.clear_input()
    await pw_input.send_keys(password)

    # Submit. Kunaki's login button is <input type="button" onClick=MySubmit()>
    # — NOT a submit input — and the <form> has onSubmit="...; return false",
    # so pressing Enter or looking for type=submit does nothing. The login is
    # driven by the page's own MySubmit() JS handler, which POSTs to
    # accounting/CheckLogin2024.asp. Call it directly; fall back to clicking
    # the value="login" button.
    submitted = False
    try:
        await tab.evaluate("MySubmit()")
        submitted = True
    except Exception:
        pass
    if not submitted:
        btn = await _select_first(tab,
            'input[type="button"][value*="login" i]',
            'input.login3',
            'input[onclick*="MySubmit" i]',
        )
        if btn:
            await btn.click()
            submitted = True
        else:
            await pw_input.send_keys('\n')

    # Wait for the login POST to resolve and any redirect to settle.
    await asyncio.sleep(4)

    # Success check: the login FORM (email + password fields) should be gone.
    # Don't test for "login" in the URL — the POST target CheckLogin2024.asp
    # legitimately contains "login", which would false-negative a real success.
    still_on_form = await _select_first(tab,
        'input[name="Email"]', 'input[name="Password"]', timeout=2)
    if still_on_form:
        await tab.save_screenshot(str(debug_dir / "kunaki_debug_login_fail.png"))
        print("  [FAIL] Login form still present — login did not go through.")
        print(f"  [INFO] At: {tab.url} — screenshot: {debug_dir / 'kunaki_debug_login_fail.png'}")
        return False

    print(f"  ✓ Logged in (now at: {tab.url})")
    return True


async def navigate_to_create_form(tab, cfg: dict) -> bool:
    """From the logged-in products list, open the audio+artwork submission form.

    Verified flow (CD): products list → 'Make new CD' button → the CD-audio
    jewelcase config form's 'upload audio files and artwork' submit →
    canvas3/ProductSubmission2024.asp (the real upload page, JS-rendered).
    """
    pt = cfg["product_type"]
    nav = FORMAT_NAV.get(pt)
    if not nav:
        print(f"  [FAIL] Format '{pt}' is not yet mapped for automated creation.")
        return False

    if "ProductsList" not in tab.url:
        await tab.get(ACCOUNT_URL)
        await asyncio.sleep(2)

    print(f"  → Clicking '{nav['make_button']}'…")
    make = await _select_first(tab, f'input[value*="{nav["make_button"]}" i]', timeout=8)
    if not make:
        await tab.save_screenshot(str(Path(__file__).parent / "kunaki_debug_form_nav.png"))
        print("  [FAIL] Could not find the 'Make new …' button.")
        return False
    await make.click()
    await asyncio.sleep(3)

    # Vinyl: the config page has one <form> per variant, all with the same submit
    # label, so click the submit inside the form whose action matches this vinyl_type.
    if pt == "vinyl":
        vtype = (cfg.get("vinyl_type", "12_black") or "12_black")
        action = VINYL_SUBMIT_ACTION.get(vtype)
        if not action:
            print(f"  [FAIL] vinyl_type '{vtype}' not mapped. Known: {list(VINYL_SUBMIT_ACTION)}")
            return False
        print(f"  → Selecting the '{vtype}' vinyl form (action ~ {action})…")
        clicked = await tab.evaluate(
            "(function(act){var fs=document.querySelectorAll('form');"
            "for(var i=0;i<fs.length;i++){if((fs[i].action||'').indexOf(act)>-1){"
            "var s=fs[i].querySelector('input[type=submit],button[type=submit]');"
            "if(s){s.click();return fs[i].action;}}}return '';})(%s)" % json.dumps(action))
        if not clicked:
            await tab.save_screenshot(str(Path(__file__).parent / "kunaki_debug_form_nav.png"))
            print(f"  [FAIL] No vinyl form matched action '{action}'.")
            return False
    else:
        print("  → Selecting the audio+artwork upload option…")
        sub = await _select_first(tab, f'input[type="submit"][value*="{nav["upload_submit"]}" i]', timeout=8)
        if not sub:
            await tab.save_screenshot(str(Path(__file__).parent / "kunaki_debug_form_nav.png"))
            print("  [FAIL] Could not find the upload-audio submit button.")
            return False
        await sub.click()

    # The submission form is JS-built; wait for the first artwork input to exist.
    widgets = ARTWORK_WIDGETS.get(spec_key(cfg), {})
    probe_id = next(iter(widgets.values()))[0] if widgets else None
    for _ in range(20):
        await asyncio.sleep(1)
        if probe_id and await tab.evaluate(f"!!document.getElementById('{probe_id}')"):
            print(f"  → Submission form ready: {tab.url}")
            await asyncio.sleep(1.5)
            return True
    await tab.save_screenshot(str(Path(__file__).parent / "kunaki_debug_form_nav.png"))
    print("  [FAIL] Submission form did not render.")
    return False


def _track_title(path: str, index: int, artist: str = "") -> str:
    """Derive a clean track title from a filename like '1. Artist - Song.wav'."""
    title = Path(path).stem
    for pre in (f"{index}. ", f"{index}.", f"{index} "):
        if title.startswith(pre):
            title = title[len(pre):]
            break
    if artist and title.lower().startswith(f"{artist.lower()} - "):
        title = title[len(artist) + 3:]
    return title.strip()


async def _start_upload_and_wait(tab, file_id, btn_id, prog_id, form_id,
                                 path, label, timeout=150) -> bool:
    """Select a file, trigger Kunaki's StartFileUpload, wait for 'files uploaded'.

    The page uploads each file via XHR to ArtworkSubmission.dll and flips the
    button's value to 'files uploaded' on HTTP 200 — that is the done signal.
    """
    path = str(path)
    if not path or not Path(path).exists():
        print(f"    [SKIP] {label}: missing file {path}")
        return False
    el = await tab.select(f'#{file_id}', timeout=10)
    if not el:
        print(f"    [FAIL] {label}: file input #{file_id} not found")
        return False
    await el.send_file(path)
    await asyncio.sleep(0.8)
    await tab.evaluate(f"StartFileUpload('{file_id}','{btn_id}','{prog_id}','{form_id}')")
    for sec in range(timeout):
        await asyncio.sleep(1)
        val = await tab.evaluate(f"(document.getElementById('{btn_id}')||{{}}).value || ''")
        if val == "files uploaded":
            print(f"    ✓ {label} uploaded ({sec + 1}s)")
            return True
    print(f"    [FAIL] {label}: upload did not confirm within {timeout}s")
    return False


async def fill_upload_form(tab, cfg: dict, user_id: str, password: str) -> dict:
    """Drive the canvas3 submission form: artwork + audio + product info → submit.

    Returns {submitted, submission_id, product_id}. Kunaki assigns the PX…
    Product ID only after production transmission (hours later, by email), so a
    successful submission normally returns a submission_id with product_id=None —
    that is still success. The PID is collected later by kunaki_sync_products.py.
    """
    debug_dir = Path(__file__).parent
    key = spec_key(cfg)
    widgets = ARTWORK_WIDGETS.get(key)
    if not widgets:
        print(f"  [FAIL] No artwork-widget map for spec '{key}'. Map it against the live page first.")
        return {"submitted": False, "submission_id": None, "product_id": None}

    artwork = cfg.get("artwork", {})
    audio = cfg.get("audio", [])
    tracks = audio if isinstance(audio, list) else list(audio.values())
    artist = cfg.get("artist", "")

    # ── Artwork ─────────────────────────────────────────────────────────────────
    print(f"  → Uploading artwork ({len(widgets)} slots)…")
    for art_key, (fid, bid, pid_, form) in widgets.items():
        path = artwork.get(art_key)
        if not path:
            print(f"    [WARN] No artwork provided for slot '{art_key}'")
            continue
        await _start_upload_and_wait(tab, fid, bid, pid_, form, path, f"art:{art_key}")

    # ── Audio tracks ──────────────────────────────────────────────────────────────
    if cfg.get("product_type") == "vinyl":
        # Vinyl audio is uploaded per-track, split across Side A and Side B:
        # inputs TA1..TA9 / TB1..TB9, titles TrackTitleA{i} / TrackTitleB{i}.
        sides = audio if isinstance(audio, dict) else {}
        for side, prefix in (("side_a", "A"), ("side_b", "B")):
            side_tracks = sides.get(side, []) or []
            print(f"  → Uploading {len(side_tracks)} track(s) to Side {prefix}…")
            for i, track in enumerate(side_tracks, start=1):
                ok = await _start_upload_and_wait(
                    tab, f"T{prefix}{i}", f"idT{prefix}{i}Upload",
                    f"T{prefix}{i}ProgressBar", f"MyT{prefix}{i}Form", track, f"side{prefix}:{i}")
                if ok:
                    t = _track_title(track, i, artist)
                    await tab.evaluate(
                        f"var e=document.getElementById('TrackTitle{prefix}{i}'); "
                        f"if(e) e.value={json.dumps(t)};")
    else:
        print(f"  → Uploading {len(tracks)} audio track(s)…")
        for i, track in enumerate(tracks, start=1):
            ok = await _start_upload_and_wait(
                tab, f"T{i}", f"idT{i}Upload", f"T{i}ProgressBar", f"MyT{i}Form", track, f"track{i}")
            if ok:
                t = _track_title(track, i, artist)
                await tab.evaluate(f"var e=document.getElementById('Track{i}'); if(e) e.value={json.dumps(t)};")

    # ── Step 3: product info ─────────────────────────────────────────────────────
    # Vinyl uses id 'VolumeLabel'; CD uses 'TVolumeLabel'. Set whichever is present.
    title = cfg["title"]
    publisher = cfg.get("publisher") or artist or "The Lab"
    volume = (cfg.get("volume_label") or title)[:16]
    print(f"  → Product info: title={title!r} publisher={publisher!r}")
    await tab.evaluate(
        "(function(){"
        f"var t=document.getElementById('Title'); if(t) t.value={json.dumps(title)};"
        f"var p=document.getElementById('Publisher'); if(p) p.value={json.dumps(publisher)};"
        "document.querySelectorAll('#VolumeLabel,[name=VolumeLabel],#TVolumeLabel,[name=TVolumeLabel]')"
        ".forEach(function(e){e.value=%s;});"
        "})()" % json.dumps(volume))

    await tab.save_screenshot(str(debug_dir / "kunaki_before_submit.png"))

    # ── Submit ───────────────────────────────────────────────────────────────────
    print("  → Submitting product…")
    await tab.evaluate("(function(){var b=document.getElementById('FinalSubmitButton'); if(b) b.click();})()")

    submission_id = None
    product_id = None
    for sec in range(240):
        await asyncio.sleep(1)
        url = tab.url
        product_id = await extract_product_id(tab)
        if product_id:
            break
        if MARKER_STATUS_URL in url:
            m = re.search(r'SubmissionId=([\w-]+)', url)
            if m:
                submission_id = m.group(1)
            body = await tab.evaluate("document.body ? document.body.innerText.toLowerCase() : ''")
            if any(mk in body for mk in SUBMIT_SUCCESS_MARKERS):
                print("  ✓ Submission accepted — product is transmitting to production.")
                break
        if sec and sec % 20 == 0:
            print(f"    … waiting for submit result (url={url[:70]})")

    await tab.save_screenshot(str(debug_dir / "kunaki_after_submit.png"))
    return {
        "submitted": bool(product_id or submission_id),
        "submission_id": submission_id,
        "product_id": product_id,
    }


async def extract_product_id(tab) -> Optional[str]:
    """Extract Kunaki Product ID from URL or page content."""
    url = tab.url

    # Kunaki Product IDs are always 'PX' + 8 alphanumerics (e.g. PX00LRNY2H).
    # Match ONLY that form — a looser pattern grabs page words like "TECHNOLOGY".
    pid_in_url = re.search(r'PID=(PX[0-9A-Z]{8})', url, re.IGNORECASE)
    if pid_in_url:
        return pid_in_url.group(1).upper()

    try:
        content = await tab.evaluate("document.documentElement.innerHTML")
    except Exception:
        return None

    # Prefer an explicit "Product ID: PX…" label, then any PX… in a PID= link.
    pid_text = re.search(r'Product\s*(?:ID|Id)\s*[:\s]+\b(PX[0-9A-Z]{8})\b', content, re.IGNORECASE)
    if pid_text:
        return pid_text.group(1).upper()

    pid_link = re.search(r'PID=(PX[0-9A-Z]{8})', content, re.IGNORECASE)
    if pid_link:
        return pid_link.group(1).upper()

    pid_any = re.search(r'\b(PX[0-9A-Z]{8})\b', content)
    if pid_any:
        return pid_any.group(1).upper()

    return None


# ─── Main async flow ───────────────────────────────────────────────────────────

async def _create_product_async(cfg: dict, user_id: str, password: str,
                                 headed: bool = True) -> dict:
    """Full product creation flow using nodriver.

    Returns {submitted, submission_id, product_id}. product_id is usually None
    on a fresh submission (Kunaki emails it hours later); submission_id present
    means the product was accepted into the production pipeline.
    """
    fail = {"submitted": False, "submission_id": None, "product_id": None}
    print("[nodriver] Starting Chrome...", flush=True)
    browser = await uc.start(
        headless=not headed,
        sandbox=False,  # required where Chrome's own sandbox can't init (CI/headless/root)
        browser_args=[
            "--no-sandbox",
            "--no-first-run",
            "--no-default-browser-check",
        ],
    )
    print("[nodriver] Browser ready.", flush=True)

    tab = browser.main_tab

    try:
        print("\n[1/4] Logging in...", flush=True)
        if not await login(tab, user_id, password):
            print("FAILED: Could not log in. Check credentials.", flush=True)
            return fail

        print("\n[2/4] Navigating to product creation form...", flush=True)
        if not await navigate_to_create_form(tab, cfg):
            print("FAILED: Could not navigate to upload form.", flush=True)
            print("       Check kunaki_debug_form_nav.png", flush=True)
            return fail

        print("\n[3/4] Uploading files and submitting...", flush=True)
        result = await fill_upload_form(tab, cfg, user_id, password)

        print("\n[4/4] Checking result...", flush=True)
        if result.get("product_id"):
            pid = result["product_id"]
            print(f"\n✓ SUCCESS! Product ID: {pid}")
            print(f"  Buy page:    https://kunaki.com/accounting/sales.asp?PID={pid}")
            print(f"  Front image: https://kunaki.com/ProductImage.ASP?T=I&ST=FO&PID={pid}")
        elif result.get("submission_id"):
            print(f"\n✓ SUBMITTED — SubmissionId: {result['submission_id']}")
            print("  Kunaki is transmitting to production. The PX… Product ID arrives")
            print(f"  by email ({user_id}) in a few hours, or run kunaki_sync_products.py to collect it.")
        else:
            print("\n[WARN] Submission not confirmed — check kunaki_after_submit.png.")

        return result

    except Exception as e:
        print(f"\nERROR: {e}")
        try:
            await tab.save_screenshot(str(Path(__file__).parent / "kunaki_error.png"))
        except Exception:
            pass
        raise
    finally:
        browser.stop()


def create_product(cfg: dict, user_id: str, password: str,
                   headed: bool = True) -> dict:
    """Synchronous entry point (called by app.py). Wraps the async flow."""
    return asyncio.run(_create_product_async(cfg, user_id, password, headed))


# ─── CLI entry point ───────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Automate Kunaki product creation via nodriver",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python kunaki_create_product.py --config ~/music/yhtbt/cd_jewel.json
  python kunaki_create_product.py --config ~/music/coasts/vinyl_12.json --headless

Credentials: set KUNAKI_USER_ID and KUNAKI_PASSWORD env vars,
             or pass --user-id / --password flags.
        """
    )
    parser.add_argument("--config",    required=True, help="Path to product config JSON")
    parser.add_argument("--user-id",   help="Kunaki email (overrides KUNAKI_USER_ID env)")
    parser.add_argument("--password",  help="Kunaki password (overrides KUNAKI_PASSWORD env)")
    parser.add_argument("--headless",  action="store_true", help="Run browser without window")
    parser.add_argument("--dry-run",   action="store_true", help="Validate config only")

    args = parser.parse_args()

    user_id  = args.user_id  or os.environ.get("KUNAKI_USER_ID",  "")
    password = args.password or os.environ.get("KUNAKI_PASSWORD", "")

    if not user_id or not password:
        print("ERROR: Kunaki credentials required.")
        print("  Set KUNAKI_USER_ID + KUNAKI_PASSWORD env vars, or use --user-id / --password")
        sys.exit(1)

    print(f"Loading config: {args.config}")
    try:
        cfg = load_config(args.config)
    except FileNotFoundError:
        print(f"ERROR: Config file not found: {args.config}")
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"ERROR: Invalid JSON in config: {e}")
        sys.exit(1)

    errors = validate_config(cfg)
    if errors:
        print("Config validation errors:")
        for e in errors:
            print(f"  ✗ {e}")
        sys.exit(1)

    print("Config valid:")
    print(f"  Title:        {cfg['title']}")
    print(f"  Product type: {cfg['product_type']}")
    print(f"  Case type:    {cfg.get('case_type', 'jewel')}")
    if isinstance(cfg.get("audio"), list):
        print(f"  Audio files:  {len(cfg['audio'])} track(s)")
    print(f"  Artwork:      {list(cfg.get('artwork', {}).keys())}")

    if args.dry_run:
        print("\n✓ Dry run complete — config is valid.")
        sys.exit(0)

    outcome = create_product(
        cfg=cfg,
        user_id=user_id,
        password=password,
        headed=not args.headless,
    )

    if outcome.get("submitted"):
        result = {
            "product_id":   outcome.get("product_id"),   # usually None until Kunaki finishes
            "submission_id": outcome.get("submission_id"),
            "status":       "live" if outcome.get("product_id") else "transmitting",
            "title":        cfg["title"],
            "artist":       cfg.get("artist", ""),
            "product_type": cfg["product_type"],
            "case_type":    cfg.get("case_type", ""),
        }
        result_path = Path(args.config).with_suffix(".result.json")
        with open(result_path, "w") as f:
            json.dump(result, f, indent=2)
        print(f"\nResult saved to: {result_path}")
        if outcome.get("product_id"):
            print(f"Product ID: {outcome['product_id']}")
        else:
            print(f"SubmissionId: {outcome.get('submission_id')} — PID pending (collected by kunaki_sync_products.py)")
        sys.exit(0)
    else:
        print("\nProduct submission did not complete — see the log and screenshots.")
        sys.exit(1)


if __name__ == "__main__":
    main()
