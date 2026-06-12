#!/usr/bin/env python3
"""
Kunaki Product Creator — Local Web UI
pip install flask && python app.py
Opens automatically at http://localhost:5000
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import uuid
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, render_template_string, request

app = Flask(__name__)
SCRIPT_DIR = Path(__file__).parent

# Load .env if present (avoids requiring python-dotenv)
_env_file = SCRIPT_DIR / ".env"
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

# Registry: default next to this file; override with KUNAKI_REGISTRY_PATH env var
REGISTRY_PATH = Path(os.environ.get("KUNAKI_REGISTRY_PATH", SCRIPT_DIR / "kunaki-products.json"))

JOBS: dict = {}  # job_id → {log, done, result, error}

PRODUCT_META = {
    "cd_jewel": {
        "label": "CD — Jewel Case",
        "cost": 2.00,   # Kunaki manufacturing cost (excl. shipping)
        "artwork": ["disc", "front", "back", "tray"],
        "hints": {
            "disc":  "1394 × 1394 px",
            "front": "1423 × 1411 px",
            "back":  "1423 × 1411 px",
            "tray":  "1772 × 1385 px",
        },
        "audio_mode": "tracks",
        "audio_hint": "Up to 25 tracks · max 80 min · WAV / MP3 / AAC",
    },
    "cd_jacket": {
        "label": "CD — Jacket Case",
        "cost": 1.50,
        "artwork": ["disc", "cover"],
        "hints": {"disc": "1394 × 1394 px", "cover": "3000 × 1500 px"},
        "audio_mode": "tracks",
        "audio_hint": "Up to 25 tracks · max 80 min · WAV / MP3 / AAC",
    },
    "vinyl_12_black": {
        "label": 'Vinyl 12" — Black',
        "cost": 36.00,
        "artwork": ["cover", "label_a", "label_b"],
        "hints": {
            "cover":   "3675 × 3675 px",
            "label_a": "992 × 992 px",
            "label_b": "992 × 992 px",
        },
        "audio_mode": "sides",
        "audio_hint": "Max 20 min/side · WAV / MP3",
    },
    "vinyl_12_picture": {
        "label": 'Vinyl 12" — Picture Disc',
        "cost": 42.00,
        "artwork": ["cover", "picture_a", "picture_b"],
        "hints": {
            "cover":     "3675 × 3675 px",
            "picture_a": "3540 × 3540 px",
            "picture_b": "3540 × 3540 px",
        },
        "audio_mode": "sides",
        "audio_hint": "≤ 18 min/side recommended · WAV / MP3",
    },
    "vinyl_7": {
        "label": 'Vinyl 7"',
        "cost": 15.00,
        "artwork": ["cover", "label_a", "label_b"],
        "hints": {
            "cover":   "2185 × 2185 px",
            "label_a": "992 × 992 px",
            "label_b": "992 × 992 px",
        },
        "audio_mode": "sides",
        "audio_hint": "Max 6–7 min/side · WAV / MP3",
    },
    "cassette": {
        "label": "Cassette",
        "cost": 5.00,
        "artwork": ["label", "j_card"],
        "hints": {"label": "1050 × 496 px", "j_card": "1200 × 1110 px"},
        "audio_mode": "sides",
        "audio_hint": "38 min/side · 90-min cassette · WAV / MP3 / AAC",
    },
}

PT_CFG = {
    "cd_jewel":         {"product_type": "cd",       "case_type":  "jewel"},
    "cd_jacket":        {"product_type": "cd",       "case_type":  "jacket"},
    "vinyl_12_black":   {"product_type": "vinyl",    "vinyl_type": "12_black"},
    "vinyl_12_picture": {"product_type": "vinyl",    "vinyl_type": "12_picture"},
    "vinyl_7":          {"product_type": "vinyl",    "vinyl_type": "7"},
    "cassette":         {"product_type": "cassette"},
}

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kunaki Creator</title>
<style>
*,*::before,*::after{box-sizing:border-box;margin:0;padding:0}
:root{
  --bg:#0c0c0c;--surf:#161616;--surf2:#1e1e1e;--border:#2a2a2a;
  --accent:#d4c5a9;--text:#e8e8e8;--muted:#666;
  --ok:#6bcb8b;--err:#e87070;--r:8px;
}
body{background:var(--bg);color:var(--text);font:14px/1.6 system-ui,-apple-system,sans-serif;min-height:100vh;padding:48px 20px 80px}
.wrap{max-width:640px;margin:0 auto}
h1{font-size:18px;font-weight:600;letter-spacing:-.01em;margin-bottom:3px}
.sub{color:var(--muted);font-size:13px;margin-bottom:36px}

/* ─── Sections ─── */
.sec{background:var(--surf);border:1px solid var(--border);border-radius:var(--r);padding:20px;margin-bottom:10px}
.sec-title{font-size:10.5px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin-bottom:16px}

/* ─── Inputs ─── */
label.lbl{display:block;font-size:12px;color:#999;margin-bottom:5px}
input[type=text],input[type=email],input[type=password],select{
  width:100%;background:var(--surf2);border:1px solid var(--border);
  border-radius:6px;color:var(--text);font-size:14px;padding:9px 12px;
  outline:none;transition:border-color .15s;margin-bottom:14px}
input:focus,select:focus{border-color:var(--accent)}
select option{background:var(--surf2)}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.row2>div{display:flex;flex-direction:column}

/* ─── Dropzones ─── */
.dz-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:8px;margin-bottom:4px}
.dz{background:var(--surf2);border:1.5px dashed var(--border);border-radius:var(--r);
    padding:16px 12px 14px;text-align:center;cursor:pointer;
    transition:border-color .15s,background .15s;position:relative;min-height:96px;
    display:flex;flex-direction:column;align-items:center;justify-content:center}
.dz:hover,.dz.over{border-color:var(--accent);background:#1e1d1a}
.dz.filled{border-color:var(--ok);border-style:solid}
.dz input[type=file]{position:absolute;inset:0;opacity:0;cursor:pointer;width:100%;height:100%}
.dz-key{font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;
        color:var(--accent);margin-bottom:3px}
.dz-hint{font-size:10.5px;color:var(--muted);margin-bottom:8px;line-height:1.4}
.dz-st{font-size:11.5px;color:var(--muted);word-break:break-all;max-width:140px}
.dz-st.ok{color:var(--ok)}

/* ─── Tracks zone ─── */
.tz{background:var(--surf2);border:1.5px dashed var(--border);border-radius:var(--r);
    padding:16px;cursor:pointer;transition:border-color .15s,background .15s;position:relative}
.tz:hover,.tz.over{border-color:var(--accent);background:#1e1d1a}
.tz.filled{border-color:var(--ok);border-style:solid}
.tz input[type=file]{position:absolute;inset:0;opacity:0;cursor:pointer;width:100%;height:100%}
.tz-head{font-size:13px;font-weight:500;color:var(--text);margin-bottom:3px}
.tz-hint{font-size:12px;color:var(--muted)}
.tlist{margin-top:12px;display:flex;flex-direction:column;gap:4px}
.titem{font-size:12px;color:var(--ok);background:#0d1f12;border-radius:4px;padding:4px 9px}

/* ─── Options ─── */
.opt{display:flex;align-items:center;gap:8px;font-size:13px;cursor:pointer;user-select:none;margin-bottom:8px;color:#bbb}
.opt:last-child{margin-bottom:0}
.opt input{width:14px;height:14px;accent-color:var(--accent);cursor:pointer;flex-shrink:0}

/* ─── Submit ─── */
.sbtn{width:100%;background:var(--accent);color:#0c0c0c;border:none;border-radius:var(--r);
      font-size:14px;font-weight:700;padding:12px;cursor:pointer;transition:opacity .15s;margin-top:4px}
.sbtn:hover{opacity:.88}
.sbtn:disabled{opacity:.35;cursor:not-allowed}

/* ─── Progress ─── */
.pstat{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--muted);margin-bottom:4px}
.spin{width:14px;height:14px;border:2px solid var(--border);border-top-color:var(--accent);
      border-radius:50%;animation:rot .7s linear infinite;flex-shrink:0}
@keyframes rot{to{transform:rotate(360deg)}}
.logbox{background:#080808;border:1px solid var(--border);border-radius:var(--r);padding:14px;
        font:12px/1.8 'SF Mono','Fira Code',monospace;color:#888;max-height:280px;overflow-y:auto;margin-top:12px}
.ll{display:block}
.ll.ok{color:var(--ok)}
.ll.er{color:var(--err)}
.ll.warn{color:#f0a500;font-weight:600}

/* ─── Result ─── */
.rcard{background:#0a1f10;border:1px solid #2a5c35;border-radius:var(--r);padding:22px;margin-top:12px}
.rlabel{font-size:10.5px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:#4a9a5a;margin-bottom:10px}
.rpid{font:'SF Mono','Fira Code',monospace;font-size:26px;font-weight:700;
      color:var(--ok);letter-spacing:.05em;cursor:pointer;user-select:all;display:inline-block}
.rcopy{font-size:11px;color:#4a9a5a;margin-top:5px}
.ractions{display:flex;gap:8px;margin-top:16px}
.rlink{display:inline-block;background:transparent;border:1px solid #2a5c35;
       color:#4a9a5a;border-radius:6px;font-size:12px;padding:7px 14px;text-decoration:none;
       cursor:pointer;transition:background .15s}
.rlink:hover{background:#0d2515}

.errcard{background:#1a0a0a;border:1px solid #5c2a2a;border-radius:var(--r);
         padding:16px;margin-top:12px;font-size:13px;color:var(--err);line-height:1.5}

.rsbtn{width:100%;background:transparent;color:var(--muted);border:1px solid var(--border);
       border-radius:var(--r);font-size:13px;padding:10px;cursor:pointer;margin-top:8px;
       transition:color .15s,border-color .15s}
.rsbtn:hover{color:var(--text);border-color:#555}
.note{font-size:11px;color:var(--muted);margin-top:3px;line-height:1.5}
code{font:11px 'SF Mono',monospace;background:#222;padding:1px 4px;border-radius:3px;color:#bbb}
</style>
</head>
<body>
<div class="wrap">
  <h1>Kunaki Product Creator</h1>
  <p class="sub">Upload assets, hit submit, get a Product ID back.</p>

  <form id="frm" autocomplete="off">

    <div class="sec">
      <div class="sec-title">Product</div>
      <label class="lbl">Format</label>
      <select id="pt" name="product_type">
        <option value="cd_jewel">CD — Jewel Case</option>
        <option value="cd_jacket">CD — Jacket Case</option>
        <option value="vinyl_12_black">Vinyl 12" — Black</option>
        <option value="vinyl_12_picture">Vinyl 12" — Picture Disc</option>
        <option value="vinyl_7">Vinyl 7"</option>
        <option value="cassette">Cassette</option>
      </select>
      <div id="costBadge" style="margin:6px 0 10px;font-size:12px;color:var(--muted)"></div>
      <label class="lbl">Title</label>
      <input type="text" id="title" placeholder='e.g. You Had to Be There — Cam Murdoch' required>
      <div class="row2" style="margin-top:10px">
        <div>
          <label class="lbl">Your Price (USD)</label>
          <input type="number" id="price" name="price" min="0" step="0.01" placeholder="e.g. 25.00"
                 style="margin-bottom:0">
        </div>
        <div>
          <label class="lbl" style="visibility:hidden">.</label>
          <div id="marginBadge" style="background:#0d1f12;border:1px solid #1e4a28;border-radius:6px;
               padding:10px 14px;font-size:12px;color:var(--muted);line-height:1.6;margin-bottom:0"></div>
        </div>
      </div>
    </div>

    <div class="sec">
      <div class="sec-title">Artwork &nbsp;<span style="font-size:10px;color:var(--muted);text-transform:none;letter-spacing:0">JPG · 300 DPI · RGB · auto-resized if needed</span></div>
      <div class="dz-grid" id="artGrid"></div>
    </div>

    <div class="sec">
      <div class="sec-title">Audio &nbsp;<span id="aHint" style="font-size:10px;color:var(--muted);text-transform:none;letter-spacing:0"></span></div>
      <div id="aZone"></div>
    </div>

    <div class="sec">
      <div class="sec-title">Kunaki Account</div>
      <div class="row2">
        <div>
          <label class="lbl">Email</label>
          <input type="email" id="uid" placeholder="your@email.com" value="{{ user }}" required>
        </div>
        <div>
          <label class="lbl">Password</label>
          <input type="password" id="pw" placeholder="••••••••" value="{{ pw }}" required>
        </div>
      </div>
      <p class="note">Set <code>KUNAKI_USER_ID</code> / <code>KUNAKI_PASSWORD</code> env vars to pre-fill permanently.</p>
    </div>

    <div class="sec">
      <div class="sec-title">Options</div>
      <label class="opt"><input type="checkbox" id="chkPrep" checked> Auto-resize artwork to exact Kunaki specs before uploading</label>
      <label class="opt"><input type="checkbox" id="chkHead" checked> Show browser window — lets you supervise and intervene if needed</label>
    </div>

    <button type="submit" class="sbtn" id="sbtn">Create Product →</button>
  </form>

  <!-- Progress (hidden until submit) -->
  <div id="pSec" style="display:none">
    <div class="sec">
      <div class="pstat"><span class="spin" id="spin"></span><span id="stTxt">Starting…</span></div>
      <div class="logbox" id="log"></div>
    </div>
    <div class="rcard" id="rCard" style="display:none">
      <div class="rlabel">✓ Product Created</div>
      <div class="rpid" id="rpid" title="Click to copy"></div>
      <div class="rcopy" id="rcopy">Click to copy</div>

      <!-- Registry save form -->
      <div id="regForm" style="margin-top:18px;border-top:1px solid #2a5c35;padding-top:16px">
        <div style="font-size:11px;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:#4a9a5a;margin-bottom:12px">Save to registry</div>
        <div class="row2" style="margin-bottom:10px">
          <div>
            <label class="lbl" style="color:#4a9a5a">Artist</label>
            <input type="text" id="regArtist" placeholder="Cam Murdoch" style="margin-bottom:0;background:#0d2515;border-color:#2a5c35;color:#e8e8e8">
          </div>
          <div>
            <label class="lbl" style="color:#4a9a5a">Registry key</label>
            <input type="text" id="regSlug" placeholder="YHTBT" style="margin-bottom:0;background:#0d2515;border-color:#2a5c35;color:#e8e8e8">
          </div>
        </div>
        <button type="button" class="sbtn" id="regBtn" onclick="saveRegistry()" style="background:#2a5c35;color:#e8e8e8;font-size:13px;padding:9px">Save to kunaki-products.json →</button>
        <div id="regResult" style="display:none;margin-top:12px;font-size:12px;color:#4a9a5a;line-height:1.7"></div>
      </div>
    </div>
    <div class="errcard" id="eCard" style="display:none"></div>
    <button class="rsbtn" id="rsbtn" style="display:none" onclick="reset()">← Start Over</button>
  </div>
</div>

<script>
const META = {{ meta | safe }};
const artGrid    = document.getElementById('artGrid');
const aZone      = document.getElementById('aZone');
const aHint      = document.getElementById('aHint');
const ptSel      = document.getElementById('pt');
const priceInput = document.getElementById('price');
const costBadge  = document.getElementById('costBadge');
const marginBadge= document.getElementById('marginBadge');

let awFiles = {};   // key → File
let tracks  = [];   // tracks mode
let sideA   = null; // sides mode
let sideB   = null;

// ─── Cost / margin display ───────────────────────────────────────────────────

function updateCost() {
  const m    = META[ptSel.value];
  const cost = m.cost || 0;
  costBadge.textContent = `Kunaki manufacturing cost: $${cost.toFixed(2)} per unit (excl. shipping)`;
  updateMargin();
}

function updateMargin() {
  const m      = META[ptSel.value];
  const cost   = m.cost || 0;
  const price  = parseFloat(priceInput.value) || 0;
  if (price <= 0) {
    marginBadge.innerHTML = '<span style="color:var(--muted)">Enter a price to see margin</span>';
    return;
  }
  const margin = price - cost;
  const pct    = price > 0 ? ((margin / price) * 100).toFixed(0) : 0;
  const color  = margin < 0 ? 'var(--err)' : margin < cost ? '#f0a500' : 'var(--ok)';
  marginBadge.innerHTML =
    `<span style="color:${color};font-size:14px;font-weight:600">$${margin.toFixed(2)} margin</span>` +
    `<br><span style="color:var(--muted)">${pct}% after $${cost.toFixed(2)} cost</span>`;
}

ptSel.addEventListener('change', updateCost);
priceInput.addEventListener('input', updateMargin);

// ─── Build dynamic upload UI ────────────────────────────────────────────────

function build() {
  const m = META[ptSel.value];
  artGrid.innerHTML = '';
  aZone.innerHTML   = '';
  awFiles = {}; tracks = []; sideA = null; sideB = null;

  aHint.textContent = m.audio_hint;
  updateCost();

  m.artwork.forEach(k => artGrid.appendChild(makeDZ(k, m.hints[k], 'aw')));

  if (m.audio_mode === 'tracks') {
    aZone.appendChild(makeTracksZone());
  } else {
    const g = document.createElement('div');
    g.className = 'dz-grid';
    g.appendChild(makeDZ('side_a', 'Side A audio', 'au'));
    g.appendChild(makeDZ('side_b', 'Side B audio', 'au'));
    aZone.appendChild(g);
  }
}

function makeDZ(key, hint, cat) {
  const isAu = cat === 'au';
  const accept = isAu
    ? 'audio/*,.wav,.mp3,.aac,.m4a,.wma,.flac'
    : 'image/jpeg,image/png,image/tiff,.jpg,.jpeg,.png,.tif,.tiff';
  const el = document.createElement('div');
  el.className = 'dz';
  el.innerHTML = `<input type="file" accept="${accept}">
    <div class="dz-key">${key.replace(/_/g, ' ')}</div>
    <div class="dz-hint">${hint}</div>
    <div class="dz-st" id="st_${key}">Drop or click</div>`;

  const inp = el.querySelector('input');
  const st  = el.querySelector('.dz-st');

  inp.addEventListener('change', () => setFile(inp.files[0], key, cat, el, st));
  el.addEventListener('dragenter', e => { e.preventDefault(); el.classList.add('over'); });
  el.addEventListener('dragover',  e => e.preventDefault());
  el.addEventListener('dragleave', () => el.classList.remove('over'));
  el.addEventListener('drop', e => {
    e.preventDefault();
    el.classList.remove('over');
    const f = e.dataTransfer.files[0];
    if (!f) return;
    const dt = new DataTransfer(); dt.items.add(f); inp.files = dt.files;
    setFile(f, key, cat, el, st);
  });
  return el;
}

function setFile(f, key, cat, el, st) {
  if (!f) return;
  const name = f.name.length > 22 ? f.name.slice(0,20)+'…' : f.name;
  st.textContent = name; st.className = 'dz-st ok';
  el.classList.add('filled');
  if (cat === 'aw')           awFiles[key] = f;
  else if (key === 'side_a')  sideA = f;
  else if (key === 'side_b')  sideB = f;
}

function makeTracksZone() {
  const wrap = document.createElement('div');
  wrap.className = 'tz';
  wrap.innerHTML = `<input type="file" accept="audio/*,.wav,.mp3,.aac,.m4a,.wma,.flac" multiple>
    <div class="tz-head">Audio Tracks</div>
    <div class="tz-hint">Drop all tracks at once — ordered by filename</div>
    <div class="tlist" id="tlist"></div>`;
  const inp   = wrap.querySelector('input');
  const tlist = wrap.querySelector('#tlist');

  function setTracks(files) {
    tracks = Array.from(files).sort((a,b) => a.name.localeCompare(b.name));
    tlist.innerHTML = tracks.map((f,i) => `<div class="titem">${i+1}. ${f.name}</div>`).join('');
    wrap.classList.add('filled');
  }

  inp.addEventListener('change', () => setTracks(inp.files));
  wrap.addEventListener('dragenter', e => { e.preventDefault(); wrap.classList.add('over'); });
  wrap.addEventListener('dragover',  e => e.preventDefault());
  wrap.addEventListener('dragleave', () => wrap.classList.remove('over'));
  wrap.addEventListener('drop', e => {
    e.preventDefault(); wrap.classList.remove('over');
    const files = Array.from(e.dataTransfer.files).filter(
      f => f.type.startsWith('audio/') || /\.(wav|mp3|aac|m4a|wma|flac)$/i.test(f.name));
    if (!files.length) return;
    const dt = new DataTransfer(); files.forEach(f => dt.items.add(f)); inp.files = dt.files;
    setTracks(inp.files);
  });
  return wrap;
}

ptSel.addEventListener('change', build);
build();

// ─── Submit ──────────────────────────────────────────────────────────────────

document.getElementById('frm').addEventListener('submit', async e => {
  e.preventDefault();
  const pt     = ptSel.value;
  const m      = META[pt];
  const title  = document.getElementById('title').value.trim();
  const uid    = document.getElementById('uid').value.trim();
  const pw     = document.getElementById('pw').value;
  const prep   = document.getElementById('chkPrep').checked;
  const headed = document.getElementById('chkHead').checked;

  if (!title || !uid || !pw) { alert('Fill in title, email, and password.'); return; }
  for (const k of m.artwork) {
    if (!awFiles[k]) { alert(`Missing artwork: ${k.replace(/_/g,' ')}`); return; }
  }
  if (m.audio_mode === 'tracks') {
    if (!tracks.length) { alert('Add at least one audio track.'); return; }
  } else {
    if (!sideA) { alert('Missing Side A audio.'); return; }
    if (!sideB) { alert('Missing Side B audio.'); return; }
  }

  const fd = new FormData();
  const price = document.getElementById('price').value.trim();
  fd.append('product_type', pt);
  fd.append('title', title);
  fd.append('user_id', uid);
  fd.append('password', pw);
  fd.append('prep', prep ? '1' : '0');
  fd.append('headed', headed ? '1' : '0');
  if (price) fd.append('price', price);
  Object.entries(awFiles).forEach(([k,f]) => fd.append(`aw_${k}`, f));
  if (m.audio_mode === 'tracks') {
    tracks.forEach((f,i) => fd.append(`tr_${i}`, f));
    fd.append('tr_count', tracks.length);
  } else {
    fd.append('au_a', sideA);
    fd.append('au_b', sideB);
  }

  // Switch to progress view
  document.getElementById('frm').style.display = 'none';
  const pSec = document.getElementById('pSec');
  pSec.style.display = 'block';
  document.getElementById('log').innerHTML = '';
  document.getElementById('stTxt').textContent = 'Uploading files…';
  document.getElementById('stTxt').style.color = '';
  document.getElementById('rCard').style.display = 'none';
  document.getElementById('eCard').style.display = 'none';
  document.getElementById('rsbtn').style.display = 'none';
  document.getElementById('spin').style.display  = 'inline-block';

  let jobId;
  try {
    const r = await fetch('/create', {method:'POST', body:fd});
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || 'Server error');
    jobId = d.job_id;
  } catch(err) { showErr(err.message); return; }

  document.getElementById('stTxt').textContent = 'Running Playwright…';

  let idx = 0;
  const timer = setInterval(async () => {
    try {
      const r = await fetch(`/status/${jobId}?s=${idx}`);
      const d = await r.json();
      const logEl = document.getElementById('log');
      d.lines.forEach(ln => {
        const s = document.createElement('span');
        s.className = 'll' + (/^✓|^\[OK\]/.test(ln) ? ' ok' : /^ERROR|\[ERROR\]/.test(ln) ? ' er' : /^══|ACTION REQUIRED/.test(ln) ? ' warn' : '');
        s.textContent = ln;
        logEl.appendChild(s);
        logEl.appendChild(document.createTextNode('\n'));
        // Update status bar when manual login is needed
        if (/ACTION REQUIRED/.test(ln)) {
          const st = document.getElementById('stTxt');
          st.textContent = '⚠ Log in to Kunaki in the browser window';
          st.style.color = '#f0a500';
        }
        if (/✓ Logged in/.test(ln)) {
          const st = document.getElementById('stTxt');
          st.textContent = 'Logged in — uploading…';
          st.style.color = 'var(--ok)';
        }
      });
      idx += d.lines.length;
      logEl.scrollTop = logEl.scrollHeight;

      if (d.done) {
        clearInterval(timer);
        document.getElementById('spin').style.display = 'none';
        document.getElementById('rsbtn').style.display = 'block';
        if (d.result) {
          const st = document.getElementById('stTxt');
          st.textContent = '✓ Done'; st.style.color = 'var(--ok)';
          document.getElementById('rpid').textContent = d.result;
          document.getElementById('rCard').style.display = 'block';
          _lastPid = d.result;
          _lastPt  = ptSel.value;
          // Pre-fill slug from title
          const titleVal = document.getElementById('title').value.trim();
          document.getElementById('regSlug').value = titleVal.split(/[\s—–-]/)[0].toUpperCase();
          // Copy on click
          document.getElementById('rpid').onclick = () => {
            navigator.clipboard.writeText(d.result);
            document.getElementById('rcopy').textContent = '✓ Copied!';
            setTimeout(() => document.getElementById('rcopy').textContent = 'Click to copy', 1800);
          };
        } else {
          showErr(d.error || 'Product creation failed — see log above.');
        }
      }
    } catch(err) { clearInterval(timer); showErr('Lost connection to local server.'); }
  }, 2000);
});

function showErr(msg) {
  document.getElementById('spin').style.display = 'none';
  document.getElementById('stTxt').textContent = 'Error';
  document.getElementById('stTxt').style.color = 'var(--err)';
  const e = document.getElementById('eCard');
  e.textContent = '✗ ' + msg; e.style.display = 'block';
  document.getElementById('rsbtn').style.display = 'block';
}

function reset() {
  document.getElementById('frm').style.display = 'block';
  document.getElementById('pSec').style.display = 'none';
  document.getElementById('spin').style.display = 'inline-block';
  // Reset result card state
  document.getElementById('regForm').style.display = 'block';
  document.getElementById('regBtn').style.display  = 'block';
  document.getElementById('regResult').style.display = 'none';
  build();
}

let _lastPid = '';
let _lastPt  = '';

async function saveRegistry() {
  const pid    = _lastPid;
  const pt     = _lastPt;
  const title  = document.getElementById('title').value.trim();
  const artist = document.getElementById('regArtist').value.trim();
  const slug   = document.getElementById('regSlug').value.trim() || title.toUpperCase();

  if (!pid) { alert('No Product ID — create a product first.'); return; }

  const btn = document.getElementById('regBtn');
  btn.disabled = true; btn.textContent = 'Saving…';

  try {
    const r = await fetch('/save-registry', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({pid, title: slug, artist, product_type: pt,
                            price_usd: parseFloat(document.getElementById('price').value) || null}),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error);

    document.getElementById('regBtn').style.display = 'none';
    const resEl = document.getElementById('regResult');
    resEl.innerHTML = `
      ✓ Saved to <code style="background:#0a2010;padding:1px 5px;border-radius:3px">${d.registry_path.replace(/.*\/([^/]+)$/,'$1')}</code><br>
      <a href="${d.buy_url}" target="_blank" style="color:#6bcb8b">Open buy page ↗</a>
      &nbsp;·&nbsp;
      <span style="color:#888">$${d.price_usd}/unit · ${d.format_label}</span><br><br>
      <span style="color:#666;font-size:11px">To list in any of your Base44 apps, say <em>"push kunaki products to [app name]"</em> in Cowork.</span>
    `;
    resEl.style.display = 'block';
  } catch(err) {
    btn.disabled = false; btn.textContent = 'Save to kunaki-products.json →';
    alert('Save failed: ' + err.message);
  }
}
</script>
</body>
</html>"""


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template_string(
        HTML,
        meta=json.dumps(PRODUCT_META),
        user=os.environ.get("KUNAKI_USER_ID", ""),
        pw=os.environ.get("KUNAKI_PASSWORD", ""),
    )


@app.route("/create", methods=["POST"])
def create():
    pt       = request.form.get("product_type", "cd_jewel")
    title    = request.form.get("title", "").strip()
    user_id  = request.form.get("user_id", "").strip()
    password = request.form.get("password", "")
    prep     = request.form.get("prep", "1") == "1"
    headed   = request.form.get("headed", "1") == "1"
    price_str= request.form.get("price", "").strip()
    try:
        price_usd = float(price_str) if price_str else None
    except ValueError:
        price_usd = None
    m        = PRODUCT_META.get(pt)

    if not m:
        return jsonify(error="Unknown product type"), 400
    if not title or not user_id or not password:
        return jsonify(error="Missing title, email, or password"), 400

    tmpdir = Path(tempfile.mkdtemp(prefix="kunaki_"))

    # Save artwork
    artwork_paths = {}
    for key in m["artwork"]:
        f = request.files.get(f"aw_{key}")
        if not f:
            return jsonify(error=f"Missing artwork: {key}"), 400
        suffix = Path(f.filename).suffix or ".jpg"
        dest = tmpdir / f"art_{key}{suffix}"
        f.save(dest)
        artwork_paths[key] = str(dest)

    # Save audio
    if m["audio_mode"] == "tracks":
        count = int(request.form.get("tr_count", 0))
        track_paths = []
        for i in range(count):
            f = request.files.get(f"tr_{i}")
            if f:
                suffix = Path(f.filename).suffix or ".wav"
                dest = tmpdir / f"track_{i:02d}{suffix}"
                f.save(dest)
                track_paths.append(str(dest))
        if not track_paths:
            return jsonify(error="No audio tracks provided"), 400
        audio_cfg = track_paths
    else:
        fa = request.files.get("au_a")
        fb = request.files.get("au_b")
        if not fa or not fb:
            return jsonify(error="Missing side A or B audio"), 400
        pa = tmpdir / f"side_a{Path(fa.filename).suffix or '.wav'}"
        pb = tmpdir / f"side_b{Path(fb.filename).suffix or '.wav'}"
        fa.save(pa); fb.save(pb)
        audio_cfg = {"side_a": str(pa), "side_b": str(pb)}

    # Build product config
    cfg = {"title": title, "artwork": artwork_paths, "audio": audio_cfg}
    cfg.update(PT_CFG.get(pt, {"product_type": "cd"}))
    if price_usd is not None:
        cfg["price_usd"] = price_usd
    cfg_path = tmpdir / "product.json"
    cfg_path.write_text(json.dumps(cfg, indent=2))

    job_id = str(uuid.uuid4())[:8]
    JOBS[job_id] = {"log": [], "done": False, "result": None, "error": None}

    threading.Thread(
        target=_run_job,
        args=(job_id, tmpdir, cfg_path, user_id, password, prep, headed),
        daemon=True,
    ).start()

    return jsonify(job_id=job_id)


@app.route("/status/<job_id>")
def status(job_id):
    job = JOBS.get(job_id)
    if not job:
        return jsonify(error="Unknown job"), 404
    since = int(request.args.get("s", 0))
    return jsonify(lines=job["log"][since:], done=job["done"],
                   result=job["result"], error=job["error"])


# ─── Registry save ────────────────────────────────────────────────────────────

PRICES = {
    "cd_jewel": 2.00, "cd_jacket": 1.50,
    "vinyl_12_black": 36.00, "vinyl_12_picture": 36.00,
    "vinyl_7": 15.00, "cassette": 5.00,
}

FORMAT_LABELS = {
    "cd_jewel": "CD Jewel", "cd_jacket": "CD Jacket",
    "vinyl_12_black": 'Vinyl 12" Black', "vinyl_12_picture": 'Vinyl 12" Picture',
    "vinyl_7": 'Vinyl 7"', "cassette": "Cassette",
}

@app.route("/save-registry", methods=["POST"])
def save_registry():
    data = request.get_json()
    pid       = data.get("pid", "").strip()
    title     = data.get("title", "").strip()
    artist    = data.get("artist", "").strip()
    pt        = data.get("product_type", "")
    price_usd = data.get("price_usd")  # user's selling price (optional)

    if not pid or not title or not pt:
        return jsonify(error="Missing pid, title, or product_type"), 400

    # Load or create registry
    registry = {}
    if REGISTRY_PATH.exists():
        try:
            registry = json.loads(REGISTRY_PATH.read_text())
        except Exception:
            registry = {}

    # Strip _readme key before processing
    readme = registry.pop("_readme", None)

    # Build slug from title (first non-artist word run, or full title)
    slug = title.upper()

    if slug not in registry:
        registry[slug] = {}

    format_key = pt.replace("vinyl_12_black", "vinyl_12").replace("vinyl_12_picture", "vinyl_12_picture")
    registry[slug][format_key] = pid
    registry[slug]["_artist"] = artist or registry[slug].get("_artist", "")
    registry[slug]["_title"]  = title
    if price_usd is not None:
        registry[slug][f"_price_{format_key}"] = round(float(price_usd), 2)

    if readme:
        out = {"_readme": readme}
        out.update(registry)
    else:
        out = registry

    REGISTRY_PATH.write_text(json.dumps(out, indent=2))

    # Return enriched product info for the UI
    buy_url   = f"https://kunaki.com/accounting/sales.asp?PID={pid}"
    image_url = f"https://kunaki.com/ProductImage.ASP?T=I&ST=FO&PID={pid}"

    return jsonify(
        ok=True,
        registry_path=str(REGISTRY_PATH),
        buy_url=buy_url,
        image_url=image_url,
        price_usd=PRICES.get(pt, 0),
        format_label=FORMAT_LABELS.get(pt, pt),
    )


# ─── Background job ───────────────────────────────────────────────────────────

def _run_job(job_id, tmpdir, cfg_path, user_id, password, do_prep, headed):
    job = JOBS[job_id]

    def log(msg):
        job["log"].append(msg)

    env = os.environ.copy()
    env["KUNAKI_USER_ID"] = user_id
    env["KUNAKI_PASSWORD"] = password
    env["PYTHONUNBUFFERED"] = "1"  # force line-buffered output from subprocess

    try:
        # Step 1 — optional artwork prep
        if do_prep:
            log("→ Resizing artwork to Kunaki specs…")
            prep_out = tmpdir / "prepped"
            r = subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "kunaki_prep_artwork.py"),
                 "--config", str(cfg_path), "--output", str(prep_out)],
                capture_output=True, text=True, env=env,
            )
            for line in (r.stdout + r.stderr).strip().splitlines():
                if line.strip():
                    log(line)

            # Update cfg artwork paths with prepped files
            if prep_out.exists():
                cfg = json.loads(cfg_path.read_text())
                updated = {}
                for key in cfg["artwork"]:
                    matches = sorted(prep_out.glob(f"{key}_*.jpg"))
                    if matches:
                        updated[key] = str(matches[0])
                if updated:
                    cfg["artwork"].update(updated)
                    cfg_path.write_text(json.dumps(cfg, indent=2))
                    log(f"✓ Prepped {len(updated)} artwork file(s)")
            log("")

        # Step 2 — create product via nodriver (stealth Chrome automation)
        log("→ Launching browser automation…")
        flags = ["--config", str(cfg_path)]
        if not headed:
            flags.append("--headless")

        proc = subprocess.Popen(
            [sys.executable, str(SCRIPT_DIR / "kunaki_create_product.py")] + flags,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, env=env, bufsize=1,
        )

        pid_found = None
        submission_id = None
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                log(line)
            m = re.search(r'PX[0-9A-Z]{8}', line)
            if m:
                pid_found = m.group(0)
            ms = re.search(r'SubmissionId[:=]\s*([\w-]+)', line)
            if ms:
                submission_id = ms.group(1)

        proc.wait()

        # The create script writes <config>.result.json (PID may be null until
        # Kunaki finishes transmitting — submission_id confirms acceptance).
        result_json = cfg_path.with_suffix(".result.json")
        status = None
        if result_json.exists():
            try:
                data = json.loads(result_json.read_text())
                pid_found = data.get("product_id") or pid_found
                submission_id = data.get("submission_id") or submission_id
                status = data.get("status")
            except Exception:
                pass

        if pid_found:
            log(f"\n✓ Product ID: {pid_found}")
            job["result"] = pid_found
        elif submission_id:
            # Accepted into production; PID arrives later by email / sync job.
            log(f"\n✓ Submitted to production (SubmissionId {submission_id}).")
            log("  The Product ID will be emailed in a few hours and auto-registered by the sync job.")
            job["result"] = f"submitted:{submission_id}"
            job["submission_id"] = submission_id
        elif proc.returncode != 0:
            job["error"] = f"Process exited with code {proc.returncode} — see log above."
        else:
            job["error"] = "Submission was not confirmed — check the log and screenshots."

    except Exception as ex:
        import traceback
        log(f"[ERROR] {ex}")
        log(traceback.format_exc())
        job["error"] = str(ex)
    finally:
        job["done"] = True


# ─── Start ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"\n  Kunaki Creator  →  http://localhost:{port}\n")
    threading.Timer(1.2, lambda: webbrowser.open(f"http://localhost:{port}")).start()
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
