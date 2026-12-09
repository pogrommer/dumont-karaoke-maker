"""Build a page for marking the stretches the aligner should pass over.

Audacity can do this, but it knows nothing about the song: you would be hunting for
short shouts across four minutes of waveform with no idea which gaps between sung
lines are the ones that matter. This page starts from what we already know - the
aligned lines, and the occurrences template matching already found - so the work is
confirming and nudging rather than searching.

Marking is done in and out against a moving playhead rather than by dragging a box:
you are listening for where a shout begins and ends, and the ear knows that before
the eye finds it on a waveform. Dragging pans the view instead, so a stray gesture
cannot leave a region behind.

The waveform is measured here and embedded as peaks; the browser only draws. Audio
playback needs the folder served over HTTP.
"""
import argparse
import json
import os
import subprocess

import numpy as np

SR = 16000
PEAKS_PER_SECOND = 120


def load_mono(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    return np.frombuffer(raw, dtype=np.float32)


def peaks(y, per_second=PEAKS_PER_SECOND):
    step = max(1, SR // per_second)
    n = len(y) // step
    block = y[: n * step].reshape(n, step)
    amp = np.maximum(np.abs(block.min(axis=1)), np.abs(block.max(axis=1)))
    amp = amp / (amp.max() + 1e-9)
    return [round(float(v), 3) for v in amp]


TEMPLATE = r"""<!doctype html>
<meta charset="utf-8">
<title>__TITLE__ — ignore regions</title>
<style>
 :root { color-scheme: dark; }
 body { margin:0; background:#101012; color:#e8e8ea; font:13px/1.5 ui-sans-serif,system-ui,sans-serif; }
 header { padding:10px 16px; background:#18181a; border-bottom:1px solid #2a2a2e; position:sticky; top:0; z-index:3; }
 h1 { margin:0 0 8px; font-size:14px; font-weight:600; }
 .row { display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
 button { background:#202024; color:#ddd; border:1px solid #35353c; border-radius:6px;
          padding:5px 11px; cursor:pointer; font:inherit; }
 button:hover { background:#2a2a30; }
 button.mark { background:#2b3f56; border-color:#3d5b7a; color:#dbe8f5; font-weight:600; }
 button.go   { background:#2d5c3a; border-color:#3f8a55; color:#dff0e4; font-weight:600; }
 button.warn { background:#4a2626; border-color:#743a3a; color:#f0d6d6; }
 canvas { display:block; width:100%; height:280px; cursor:pointer; }
 #status { color:#8a8a92; }
 kbd { background:#232329; border:1px solid #3a3a42; border-radius:4px; padding:0 5px; font-size:12px; }
 table { border-collapse:collapse; margin:10px 16px 40px; font-variant-numeric:tabular-nums; }
 td, th { padding:3px 14px 3px 0; text-align:left; font-weight:400; }
 th { color:#7a7a80; font-size:12px; }
 tr { cursor:pointer; }
 tr.sel td { color:#8fd1a0; }
 .auto { color:#8fa9c8; } .manual { color:#d3b06a; }
</style>
<header>
  <h1>__TITLE__ — stretches the aligner should skip</h1>
  <div class="row">
    <button id="playstop">play</button>
    <button id="markin"  class="mark">start here <kbd>I</kbd></button>
    <button id="markout" class="mark">end here <kbd>O</kbd></button>
    <button id="audition">hear region</button>
    <button id="ctx">hear with 1s around</button>
    <button id="del" class="warn">delete selected</button>
    <button id="export" class="go">copy spans</button>
  </div>
  <div class="row" style="margin-top:7px">
    <span id="status"></span>
  </div>
  <div class="row" style="margin-top:5px; color:#8a8a92">
    <kbd>space</kbd> play / stop · click the wave to move the playhead · drag to pan · scroll to zoom ·
    <kbd>←→</kbd> nudge start 20ms · <kbd>shift ←→</kbd> nudge end · <kbd>del</kbd> remove
  </div>
</header>
<canvas id="c"></canvas>
<table id="tbl"><thead><tr><th>#</th><th>from</th><th>to</th><th>length</th><th>source</th></tr></thead><tbody></tbody></table>
<script>
const D = __DATA__;
const cv = document.getElementById('c'), g2 = cv.getContext('2d');
const statusEl = document.getElementById('status');
let view = { t0: 0, t1: D.duration };
let regions = D.regions.slice();
let sel = regions.length ? 0 : -1;
let cursor = 0;              // playhead, in seconds
let pendingIn = null;        // set by "start here", cleared by "end here"
let drag = null;
let audio = { ctx: null, buf: null, src: null, startedAt: 0, offset: 0, playing: false };

function fit() {
  const r = cv.getBoundingClientRect();
  cv.width = Math.floor(r.width * devicePixelRatio);
  cv.height = Math.floor(280 * devicePixelRatio);
  draw();
}
addEventListener('resize', fit);

const x2t = x => view.t0 + (x / cv.width) * (view.t1 - view.t0);
const t2x = t => ((t - view.t0) / (view.t1 - view.t0)) * cv.width;
const now = () => audio.playing
  ? audio.offset + (audio.ctx.currentTime - audio.startedAt)
  : cursor;

function draw() {
  const W = cv.width, H = cv.height, mid = H * 0.40;
  g2.fillStyle = '#101012'; g2.fillRect(0, 0, W, H);

  g2.fillStyle = '#1b2a38';
  D.lines.forEach(l => {
    const a = t2x(l.s), b = t2x(l.e);
    if (b >= 0 && a <= W) g2.fillRect(a, H * 0.84, Math.max(1, b - a), H * 0.09);
  });

  g2.strokeStyle = '#5a6b7d'; g2.lineWidth = 1; g2.beginPath();
  const step = (view.t1 - view.t0) / W;
  for (let x = 0; x < W; x++) {
    const v = D.peaks[Math.floor((view.t0 + x * step) * D.pps)] || 0;
    g2.moveTo(x, mid - v * mid * 0.95);
    g2.lineTo(x, mid + v * mid * 0.95);
  }
  g2.stroke();

  regions.forEach((r, i) => {
    const a = t2x(r.s), b = t2x(r.e);
    g2.fillStyle = i === sel ? 'rgba(120,200,140,0.28)' : 'rgba(200,120,90,0.20)';
    g2.fillRect(a, 0, Math.max(2, b - a), H * 0.78);
    g2.strokeStyle = i === sel ? '#8fd1a0' : '#c8785a';
    g2.lineWidth = 2 * devicePixelRatio;
    g2.beginPath();
    g2.moveTo(a, 0); g2.lineTo(a, H * 0.78);
    g2.moveTo(b, 0); g2.lineTo(b, H * 0.78);
    g2.stroke();
  });

  if (pendingIn !== null) {
    const x = t2x(pendingIn);
    g2.strokeStyle = '#e0c060'; g2.lineWidth = 2 * devicePixelRatio;
    g2.setLineDash([6, 4]); g2.beginPath();
    g2.moveTo(x, 0); g2.lineTo(x, H * 0.78); g2.stroke(); g2.setLineDash([]);
  }

  const px = t2x(now());
  g2.strokeStyle = '#f2f2f5'; g2.lineWidth = 1.5 * devicePixelRatio;
  g2.beginPath(); g2.moveTo(px, 0); g2.lineTo(px, H * 0.84); g2.stroke();

  g2.fillStyle = '#6a6a72'; g2.font = `${11 * devicePixelRatio}px ui-sans-serif`;
  const span = view.t1 - view.t0;
  const grid = span > 120 ? 20 : span > 40 ? 10 : span > 12 ? 2 : 0.5;
  for (let t = Math.ceil(view.t0 / grid) * grid; t < view.t1; t += grid) {
    const x = t2x(t);
    g2.fillRect(x, H * 0.78, 1, 6 * devicePixelRatio);
    g2.fillText(t.toFixed(grid < 1 ? 1 : 0) + 's', x + 3, H * 0.78 + 14 * devicePixelRatio);
  }
  table();
}

function table() {
  const body = document.querySelector('#tbl tbody');
  body.innerHTML = '';
  regions.map((r, i) => [r, i]).sort((a, b) => a[0].s - b[0].s).forEach(([r, i], n) => {
    const tr = document.createElement('tr');
    if (i === sel) tr.className = 'sel';
    tr.innerHTML = `<td>${n + 1}</td><td>${r.s.toFixed(2)}</td><td>${r.e.toFixed(2)}</td>`
                 + `<td>${(r.e - r.s).toFixed(2)}s</td><td class="${r.src}">${r.src}</td>`;
    tr.onclick = () => { sel = i; cursor = r.s; draw(); audition(0); };
    body.appendChild(tr);
  });
  statusEl.innerHTML = `${regions.length} regions · sheet expects ${D.expected}`
    + (pendingIn !== null
        ? ` · <b style="color:#e0c060">start set at ${pendingIn.toFixed(2)}s — press O to close</b>`
        : '');
}

/* ---- audio ---- */
async function ensureAudio() {
  if (audio.buf) return true;
  if (location.protocol === 'file:') {
    statusEl.textContent = 'serve this folder over HTTP to hear anything';
    return false;
  }
  audio.ctx = new AudioContext();
  for (const src of [D.audio, D.fallback]) {
    if (!src) continue;
    try {
      statusEl.textContent = 'loading ' + src + ' …';
      const res = await fetch(encodeURI(src));
      if (!res.ok) throw new Error('HTTP ' + res.status);
      audio.buf = await audio.ctx.decodeAudioData(await res.arrayBuffer());
      statusEl.textContent = 'audio ready (' + src + ')';
      draw();
      return true;
    } catch (err) {
      statusEl.textContent = 'could not load ' + src + ': ' + err.message;
    }
  }
  return false;
}
function stopAudio() {
  if (audio.src) { try { audio.src.stop(); } catch (e) {} audio.src = null; }
  if (audio.playing) cursor = Math.min(D.duration, now());
  audio.playing = false;
  document.getElementById('playstop').textContent = 'play';
}
async function playFrom(t) {
  if (!(await ensureAudio())) return;
  stopAudio();
  audio.src = audio.ctx.createBufferSource();
  audio.src.buffer = audio.buf;
  audio.src.connect(audio.ctx.destination);
  audio.offset = Math.max(0, Math.min(t, D.duration - 0.05));
  audio.startedAt = audio.ctx.currentTime + 0.02;
  audio.playing = true;
  audio.src.onended = () => { if (audio.playing) stopAudio(); draw(); };
  audio.src.start(audio.startedAt, audio.offset);
  document.getElementById('playstop').textContent = 'stop';
  tickDraw();
}
function tickDraw() {
  if (!audio.playing) { draw(); return; }
  draw();
  requestAnimationFrame(tickDraw);
}
async function audition(pad) {
  if (sel < 0 || !(await ensureAudio())) return;
  stopAudio();
  const r = regions[sel];
  const a = Math.max(0, r.s - pad), d = Math.max(0.05, (r.e + pad) - a);
  const gain = audio.ctx.createGain(), t0 = audio.ctx.currentTime + 0.02;
  gain.gain.setValueAtTime(0, t0); gain.gain.linearRampToValueAtTime(1, t0 + 0.006);
  gain.gain.setValueAtTime(1, t0 + d - 0.006); gain.gain.linearRampToValueAtTime(0, t0 + d);
  audio.src = audio.ctx.createBufferSource();
  audio.src.buffer = audio.buf;
  audio.src.connect(gain).connect(audio.ctx.destination);
  audio.src.start(t0, a, d);
}

/* ---- marking ---- */
function markIn()  { pendingIn = now(); draw(); }
function markOut() {
  const t = now();
  if (pendingIn === null) { statusEl.textContent = 'press "start here" first'; return; }
  const s = Math.min(pendingIn, t), e = Math.max(pendingIn, t);
  if (e - s < 0.05) { pendingIn = null; draw(); return; }
  regions.push({ s, e, src: 'manual' });
  sel = regions.length - 1;
  pendingIn = null;
  draw();
}
document.getElementById('markin').onclick = markIn;
document.getElementById('markout').onclick = markOut;
document.getElementById('playstop').onclick = () => audio.playing ? (stopAudio(), draw()) : playFrom(cursor);
document.getElementById('audition').onclick = () => audition(0);
document.getElementById('ctx').onclick = () => audition(1);
document.getElementById('del').onclick = () => {
  if (sel < 0) return;
  regions.splice(sel, 1);
  sel = Math.min(sel, regions.length - 1);
  draw();
};
document.getElementById('export').onclick = () => {
  const sorted = regions.slice().sort((a, b) => a.s - b.s);
  const spans = sorted.map(r => `${r.s.toFixed(2)}-${r.e.toFixed(2)}`).join(',');
  navigator.clipboard && navigator.clipboard.writeText(spans);
  const blob = new Blob([JSON.stringify({ track: D.track, spans, regions: sorted }, null, 2)],
                        { type: 'application/json' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob); link.download = 'ignore regions.json'; link.click();
  statusEl.textContent = 'copied and saved — ' + spans;
};

/* ---- pointer: click moves the playhead, drag pans, edges resize ---- */
cv.addEventListener('mousedown', e => {
  const x = e.offsetX * devicePixelRatio;
  const hit = regions.findIndex(r =>
    Math.abs(t2x(r.s) - x) < 7 * devicePixelRatio || Math.abs(t2x(r.e) - x) < 7 * devicePixelRatio);
  if (hit >= 0) {
    sel = hit;
    const edge = Math.abs(t2x(regions[hit].s) - x) < Math.abs(t2x(regions[hit].e) - x) ? 's' : 'e';
    drag = { mode: 'edge', i: hit, edge, moved: false };
  } else {
    drag = { mode: 'pan', x0: x, t0: view.t0, t1: view.t1, moved: false };
  }
});
addEventListener('mousemove', e => {
  if (!drag) return;
  const x = e.offsetX * devicePixelRatio;
  drag.moved = true;
  if (drag.mode === 'edge') {
    const r = regions[drag.i], t = x2t(x);
    if (drag.edge === 's') r.s = Math.min(t, r.e - 0.02); else r.e = Math.max(t, r.s + 0.02);
  } else {
    const span = drag.t1 - drag.t0;
    const shift = ((drag.x0 - x) / cv.width) * span;
    view.t0 = Math.max(0, Math.min(D.duration - span, drag.t0 + shift));
    view.t1 = view.t0 + span;
  }
  draw();
});
addEventListener('mouseup', e => {
  if (!drag) return;
  const wasEdge = drag.mode === 'edge', moved = drag.moved;
  drag = null;
  if (wasEdge && moved) { audition(0); return; }
  if (!moved) {                       // a plain click: move the playhead there
    const inside = regions.findIndex(r => {
      const t = x2t(e.offsetX * devicePixelRatio);
      return t >= r.s && t <= r.e;
    });
    if (inside >= 0) sel = inside;
    cursor = x2t(e.offsetX * devicePixelRatio);
    if (audio.playing) playFrom(cursor); else draw();
  }
});
cv.addEventListener('wheel', e => {
  e.preventDefault();
  const t = x2t(e.offsetX * devicePixelRatio);
  const span = Math.min(D.duration, Math.max(1.0, (view.t1 - view.t0) * (e.deltaY > 0 ? 1.25 : 0.8)));
  const frac = (t - view.t0) / (view.t1 - view.t0);
  view.t0 = Math.max(0, Math.min(D.duration - span, t - span * frac));
  view.t1 = view.t0 + span;
  draw();
}, { passive: false });

addEventListener('keydown', e => {
  if (e.code === 'Space') { e.preventDefault(); audio.playing ? (stopAudio(), draw()) : playFrom(cursor); return; }
  if (e.code === 'KeyI')  { e.preventDefault(); markIn();  return; }
  if (e.code === 'KeyO')  { e.preventDefault(); markOut(); return; }
  if (sel < 0) return;
  const r = regions[sel], key = e.shiftKey ? 'e' : 's';
  if (e.code === 'ArrowLeft')  { r[key] -= 0.02; e.preventDefault(); draw(); audition(0); }
  if (e.code === 'ArrowRight') { r[key] += 0.02; e.preventDefault(); draw(); audition(0); }
  if (e.code === 'Delete')     { document.getElementById('del').click(); }
});
fit();
</script>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--corrections")
    ap.add_argument("--regions", default="")
    ap.add_argument("--expected", type=int, default=0)
    ap.add_argument("--out")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    stems = os.path.join(track, "stems")
    vocals = os.path.join(stems, next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n))
    corrections = os.path.expanduser(
        args.corrections or os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json"))

    y = load_mono(vocals)
    p = peaks(y)
    segs = json.load(open(corrections, encoding="utf-8"))["corrected_segments"]
    lines = [{"s": round(s["start_time"], 2), "e": round(s["end_time"], 2)} for s in segs]

    regions = []
    for part in args.regions.split(","):
        part = part.strip()
        if part:
            a, b = (float(v) for v in part.split("-"))
            regions.append({"s": a, "e": b, "src": "auto"})

    rel = os.path.relpath(vocals, track)
    payload = {"track": args.base, "audio": rel.replace(os.sep, "/"),
               "fallback": f"{args.base} (Original).wav",
               "duration": round(len(y) / SR, 2), "pps": PEAKS_PER_SECOND, "peaks": p,
               "lines": lines, "regions": regions, "expected": args.expected}
    html = (TEMPLATE.replace("__TITLE__", args.base)
                    .replace("__DATA__", json.dumps(payload, ensure_ascii=False)))
    out = os.path.expanduser(args.out or os.path.join(track, "ignore regions.html"))
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"waveform {payload['duration']}s, {len(p)} peaks, {len(lines)} sung lines drawn")
    print(f"seeded with {len(regions)} regions, sheet expects {args.expected}")
    print("written:", out)


if __name__ == "__main__":
    main()
