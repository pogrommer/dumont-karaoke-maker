"""Generate a standalone page for auditioning and marking every line and word.

The bundled review UI has no source to extend, and a browser opened on a local file
cannot fetch a sibling JSON, so the timings are baked into the page at generation
time and the audio is referenced beside it.

Clicking plays; then a verdict goes in from the keyboard, which is the only way this
is fast enough to do for a few hundred atoms:

    G  green   the highlight sits on the right sound
    N  yellow  it catches extra, or only part of the word
    B  red     it misses
    0  clears the verdict
    1/2/3  vocal 1/2/3; 4 backing (press again to clear)

Marks live in the browser's local storage, so a reload does not lose them, and every
change is also written to `timing marks.json` in the track folder. The Save button
downloads the same thing.
"""
import argparse
import json
import os
import subprocess

import numpy as np

from stems import list_stems

SR = 16000
ENVELOPE_STEP = 0.02          # seconds per envelope sample
SILENCE_DB = -45.0
SECONDS_PER_LETTER = 0.045    # a rough speaking pace, used only for plausibility

SPEC_FFT = 512                # 32 ms window, as Aegisub uses: sharp enough in time for an onset
SPEC_HOP = 80                 # 5 ms per column
SPEC_TILE = 2000              # columns per image file, 10 s
SPEC_RANGE_DB = 60.0          # below the loudest by more than this is drawn black
SPEC_ROWS = 256
SPEC_LOW_HZ = 60.0
SPEC_CURVE = 1.6              # 1 = straight frequency axis; higher gives the low end more room
# Aegisub's "icy blue": black through deep blue to white as the energy rises.
SPEC_STOPS = [(0.00, (0, 0, 0)), (0.30, (12, 30, 80)), (0.55, (30, 100, 200)),
              (0.78, (130, 200, 255)), (1.00, (255, 255, 255))]


def vocal_envelope(track_dir):
    """Loudness of the isolated vocal, sampled finely enough to judge a single word."""
    stems = os.path.join(track_dir, "stems")
    name = next((n for n in sorted(os.listdir(stems)) if "(Vocals" in n), None)
    if not name:
        return None
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", os.path.join(stems, name),
         "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    x = np.frombuffer(raw, dtype=np.float32)
    step = int(ENVELOPE_STEP * SR)
    n = len(x) // step
    rms = np.sqrt((x[: n * step].reshape(n, step).astype(np.float64) ** 2).mean(axis=1) + 1e-12)
    return 20 * np.log10(rms) > SILENCE_DB


def amplitude_peaks(track_dir, per_second=400):
    """Loudness envelope for drawing.

    Fine enough to place a word boundary against: at 400 values a second each one covers
    2.5 ms, so on a zoomed-in view the drawing is limited by the screen rather than by
    the data behind it.
    """
    stems = os.path.join(track_dir, "stems")
    name = next((n for n in sorted(os.listdir(stems)) if "(Vocals" in n), None)
    if not name:
        return [], per_second
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", os.path.join(stems, name),
         "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    x = np.frombuffer(raw, dtype=np.float32)
    step = max(1, SR // per_second)
    n = len(x) // step
    block = x[: n * step].reshape(n, step)
    amp = np.maximum(np.abs(block.min(axis=1)), np.abs(block.max(axis=1)))
    amp = amp / (amp.max() + 1e-9)
    return [round(float(v), 3) for v in amp], per_second


def spectrogram_tiles(track_dir, out_dir):
    """Spectrogram of the vocal, written as image strips beside the page.

    The envelope shows how loud, not what: a consonant and the vowel after it are one
    hump, while in the spectrum the hiss of an "s" and the bands of a vowel are visibly
    different things - the same reason Aegisub offers it. Embedded in the page a few
    minutes of this would be megabytes of base64, so it is cut into 10-second images the
    browser fetches as the view reaches them. Computed on the GPU when there is one.
    """
    stems = os.path.join(track_dir, "stems")
    name = next((n for n in sorted(os.listdir(stems)) if "(Vocals" in n), None)
    if not name:
        return None
    src = os.path.join(stems, name)
    stamp = (f"{os.path.getsize(src)}:{int(os.path.getmtime(src))}:{SPEC_FFT}:{SPEC_HOP}:"
             f"{SPEC_TILE}:{SPEC_RANGE_DB}:{SPEC_LOW_HZ}:{SPEC_CURVE}")
    meta_path = os.path.join(out_dir, "meta.json")
    try:
        meta = json.load(open(meta_path, encoding="utf-8"))
        if meta.get("stamp") == stamp and all(
                os.path.exists(os.path.join(out_dir, f"{k:03d}.png")) for k in range(meta["n"])):
            return meta
    except (OSError, ValueError, KeyError):
        pass

    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", src, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    x = np.frombuffer(raw, dtype=np.float32).copy()
    try:
        import torch
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        with torch.inference_mode():
            s = torch.stft(torch.from_numpy(x).to(dev), SPEC_FFT, SPEC_HOP,
                           window=torch.hann_window(SPEC_FFT, device=dev),
                           center=True, return_complex=True).abs()
            db = (20 * torch.log10(s + 1e-9)).cpu().numpy()
    except ImportError:
        pad = np.pad(x, SPEC_FFT // 2, mode="reflect")
        n = 1 + (len(pad) - SPEC_FFT) // SPEC_HOP
        frames = np.lib.stride_tricks.as_strided(
            pad, (n, SPEC_FFT), (pad.strides[0] * SPEC_HOP, pad.strides[0]))
        db = 20 * np.log10(np.abs(np.fft.rfft(frames * np.hanning(SPEC_FFT), axis=1)).T + 1e-9)

    # On a straight frequency scale the voice - fundamentals and the formants that tell one
    # sound from the next, nearly all under 3 kHz - sits in the bottom third and the rest
    # is hiss. Bend the axis, as Aegisub's frequency curve does: half the height now covers
    # up to about 2.6 kHz. The bins under 60 Hz are only rumble and are left out.
    u = np.linspace(0, 1, SPEC_ROWS)
    hz = SPEC_LOW_HZ + (SR / 2 - SPEC_LOW_HZ) * u ** SPEC_CURVE
    pos_bin = hz / (SR / SPEC_FFT)
    lo = np.clip(np.floor(pos_bin).astype(int), 0, db.shape[0] - 2)
    frac = (pos_bin - lo)[:, None]
    db = (db[lo] * (1 - frac) + db[lo + 1] * frac)[::-1]     # low pitch at the bottom
    top = float(np.percentile(db, 99.9))
    v = np.clip((db - (top - SPEC_RANGE_DB)) / SPEC_RANGE_DB, 0, 1)
    pos = [p for p, _ in SPEC_STOPS]
    lut = np.stack([np.interp(np.linspace(0, 1, 256), pos, [c[i] for _, c in SPEC_STOPS])
                    for i in range(3)], axis=1).astype(np.uint8)
    # The ramp has exactly 256 colours, so a palette image holds it losslessly at a
    # third of the size of full colour.
    idx = (v * 255).astype(np.uint8)

    from PIL import Image
    os.makedirs(out_dir, exist_ok=True)
    cols = idx.shape[1]
    n = (cols + SPEC_TILE - 1) // SPEC_TILE
    for k in range(n):
        img = Image.fromarray(np.ascontiguousarray(idx[:, k * SPEC_TILE:(k + 1) * SPEC_TILE]), "P")
        img.putpalette(lut.flatten().tolist())
        img.save(os.path.join(out_dir, f"{k:03d}.png"))
    meta = {"stamp": stamp, "n": n, "tile": SPEC_TILE, "cps": SR / SPEC_HOP,
            "rows": idx.shape[0], "hz": SR / 2, "cols": cols}
    with open(meta_path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh)
    return meta


def score_words(segs, voiced):
    """Rank every word by how likely its timing is wrong.

    Three independent signals, because each misses cases the others catch. The
    aligner's own confidence is meaningful only relative to the rest of this track -
    sung vocals score low everywhere - so it is used as a rank, not a value. Voiced
    fraction catches a word parked where nobody is singing. Pace catches a word given
    a slot no one could articulate in, or held far past its length.
    """
    words = [w for s in segs for w in s["words"]]
    confs = np.array([float(w.get("confidence") or 0.0) for w in words])
    order = confs.argsort().argsort()
    rank = order / max(1, len(words) - 1)          # 0 = least confident here

    for i, w in enumerate(words):
        dur = max(1e-6, w["end_time"] - w["start_time"])
        letters = max(1, sum(1 for c in w["text"] if c.isalpha()))

        if voiced is None:
            voiced_frac = 1.0
        else:
            a = int(w["start_time"] / ENVELOPE_STEP)
            b = max(a + 1, int(w["end_time"] / ENVELOPE_STEP))
            window = voiced[a:b]
            voiced_frac = float(window.mean()) if len(window) else 0.0

        expected = letters * SECONDS_PER_LETTER
        ratio = dur / expected
        pace_penalty = 0.0
        if ratio < 0.45:
            pace_penalty = min(1.0, (0.45 - ratio) / 0.45)
        elif ratio > 3.0:
            pace_penalty = min(1.0, (ratio - 3.0) / 6.0)

        suspicion = 0.45 * (1 - rank[i]) + 0.35 * (1 - voiced_frac) + 0.20 * pace_penalty
        w["_score"] = {
            "sus": round(float(suspicion), 3),
            "conf": round(float(confs[i]), 3),
            "voiced": round(voiced_frac, 2),
            "pace": round(float(ratio), 2),
        }
    return words

TEMPLATE = r"""<!doctype html>
<meta charset="utf-8">
<title>__TITLE__ — timing check</title>
<style>
 #top { position:sticky; top:0; z-index:9; background:#181819;
        box-shadow:0 6px 14px rgba(0,0,0,.45); }
 :root { color-scheme: dark; --hit:#3f9d54; --part:#c8952a; --miss:#c0392b; }
 body { margin:0; background:#111; color:#e8e8ea; font:14px/1.5 ui-sans-serif,system-ui,sans-serif; }
 header {  background:#181819; border-bottom:1px solid #2a2a2c; padding:10px 18px; }
 h1 { margin:0 0 8px; font-size:15px; font-weight:600; }
 .row { display:flex; gap:14px; align-items:center; flex-wrap:wrap; font-size:13px; }
 audio { width:380px; }
 button, .chip { background:#202024; color:#ddd; border:1px solid #35353c; border-radius:6px;
                 padding:3px 9px; cursor:pointer; font:inherit; font-size:12.5px; }
 button:hover, .chip:hover { background:#2a2a30; }
 main { padding:12px 18px 80px; }
 .line { border:1px solid #2a2a2c; border-left-width:4px; border-radius:7px; margin-bottom:6px; overflow:hidden; }
 .line.selected-line { outline:1px solid #54738f; outline-offset:1px; }
 .line.at-cursor { background:rgba(255,255,255,0.04); }
 .line.at-cursor > .head { background:rgba(255,255,255,0.09); }
 .w.at-cursor, .sylbar .s.at-cursor {
   background-image:linear-gradient(rgba(255,255,255,0.12),rgba(255,255,255,0.12));
 }
 .head { display:flex; gap:12px; align-items:baseline; padding:7px 10px; cursor:pointer; }
 .head:hover { background:#1d1d1f; }
 .idx { color:#7a7a80; width:34px; font-variant-numeric:tabular-nums; }
 .t   { color:#8fa9c8; width:158px; font-variant-numeric:tabular-nums; font-size:12.5px; }
 .txt { flex:1; }
 .words { display:none; gap:6px; flex-wrap:wrap; padding:2px 10px 10px 58px; }
 .line.open .words { display:flex; }
 .w { border:1px solid #33333a; border-left-width:4px; border-radius:5px; padding:2px 7px;
      cursor:pointer; background:#151517; }
 .w:hover { background:#26262b; }
 .w small { color:#7a7a80; margin-left:6px; font-variant-numeric:tabular-nums; }
 .sylbar { display:none; padding:6px 10px 10px; border-top:1px dashed #2f2f36; background:#121216; }
 .line.open .sylbar.on { display:block; }
 .sylbar .row { display:inline-flex; gap:6px; align-items:center; white-space:nowrap; position:relative; }
 .sylbar .s { border:1px solid #4a4436; border-left-width:4px; border-left-color:#c9a227; border-radius:5px;
              padding:2px 7px; background:#1c1a14; cursor:pointer; }
 .sylbar .stt { outline:none; }
 .sylbar .stt[contenteditable="true"] { color:#fff; border-bottom:1px dashed #7aa2d0; }
 .sylbar .s:hover { background:#2a261a; }
 .sylbar .s small { color:#7a7a80; margin-left:6px; font-variant-numeric:tabular-nums; }
 .sylbar .sdel { border:1px solid #4a4436; background:#1b1a16; color:#8a8a92; cursor:pointer;
                 border-radius:4px; padding:0 5px; font:inherit; font-size:11px; line-height:1.4;
                 margin-left:6px; opacity:0.45; }
 .sylbar .s:hover .sdel { opacity:1; }
 .sylbar .sdel:hover { background:#33201f; color:#e6bfbf; }
 .w.sylopen { outline:1px dashed #c9a227; outline-offset:1px; }
 .playing { outline:2px solid #7aa2d0; outline-offset:1px; }
 .hit  { border-left-color:var(--hit)  !important; }
 .part { border-left-color:var(--part) !important; }
 .miss { border-left-color:var(--miss) !important; }
 .hit .txt  { color:#bfe6c8; } .part .txt { color:#eed9a6; } .miss .txt { color:#f0b4ad; }
 .w.hit { background:#16231a; } .w.part { background:#241f13; } .w.miss { background:#241413; }
 .line, .w, .sylbar .s { position:relative; }
 .head, .w, .sylbar .s { padding-right:12px; }
 .vocal-tail { position:absolute; right:0; top:0; bottom:0; width:5px;
               border-radius:0 4px 4px 0; cursor:help; }
 .flag { color:#d98; }
 .tally b { font-variant-numeric:tabular-nums; }
 .dot { display:inline-block; width:11px; height:11px; border-radius:3px; margin-right:5px; vertical-align:-1px; }
 .hidden { display:none !important; }
 #panel { background:#141416; border-top:1px solid #26262a;
          padding:8px 18px 10px; display:none; }
 #panel.on { display:block; }
 #range { display:inline-flex; gap:4px; align-items:center; color:#8a8a92; }
 #range input { width:64px; background:#1b1b1f; color:#dfe8f2; border:1px solid #33333a;
                border-radius:4px; padding:2px 5px; font:inherit; font-variant-numeric:tabular-nums; }
 #pl-wave { display:block; width:100%; height:125px; margin-top:6px; cursor:ew-resize; }
 .viewbtn { opacity:0.55; }
 .viewbtn.on { opacity:1; border-color:#5c7a99; color:#dfe8f2; }
 #pl-scroll { width:100%; margin:4px 0 2px; accent-color:#5c7a99; }
 #pl-status { color:#8a8a92; }
 #pl-cursor { cursor:pointer; }
 #pl-cursor { color:#c9c9ce; font-variant-numeric:tabular-nums;
              display:inline-block; min-width:74px; }
 /* The editing controls sit on the word chips in the list; the caret and its menu are
    hidden until asked for, so a line of a dozen words still reads as words. */
 .w .tt { outline:none; min-width:12px; }
 .w .tt:focus { color:#fff; }
 /* An empty token would otherwise be an invisible target: say so and keep it clickable. */
 .w .tt:empty::before { content:'пусто'; color:#6a6a70; }
 .w button { border:1px solid #33333a; background:#1b1b1f; color:#8a8a92; cursor:pointer;
             border-radius:4px; padding:0 5px; font:inherit; font-size:11px; line-height:1.4;
             margin-left:4px; }
 .w .tmore { opacity:0.45; }
 .w:hover .tmore { opacity:1; }
 .w .tadd:hover { background:#20321f; color:#bfe6c8; }
 .w .ticon { display:inline-block; vertical-align:-2px; }
 .w .tdel:hover { background:#33201f; color:#e6bfbf; }
 .w .tedit:hover { background:#1f2a33; color:#bfd8e6; }
 .w .tjoin:hover { background:#2a2a1f; color:#e6e0bf; }
 .w .tnl:hover { background:#2a1f33; color:#dcc8ec; }
 .w .tmenu { display:none; }
 .w.open .tmenu { display:inline; }
 .w.open { border-color:#4a4a55; }
 .w.open .tmore { opacity:1; color:#d8d8de; }
 .w.editing { border-color:#5c7a99; background:#1b2029; }
 /* While a token is open for typing it has to look open, or it is impossible to tell
    which of a dozen chips the keyboard is aimed at. */
 .line.tokens-differ { border-left-color:#c0392b !important; }
 .line.tokens-differ .txt::after { content:' ⚠ токены не совпали'; color:#c0392b;
                                   font-size:11px; }
 .txt:empty::before { content:'впиши текст'; color:#6a5a3a; font-style:italic; }
 .line:has(.txt:empty) { border-left-color:#8a6a2a !important; }
 .txt[contenteditable] { outline:none; border-bottom:1px dashed transparent; }
 .txt[contenteditable]:hover { border-bottom-color:#3a3a42; }
 .txt[contenteditable]:focus { border-bottom-color:#7aa2d0; background:#1b1b1f; }
 .splitwords { display:inline-flex; align-items:center; padding:2px 6px; color:#a6a6af; }
 .splitwords svg { display:block; }
 .addln { margin-left:6px; padding:0 8px; line-height:1.4; color:#7a9a7a;
          background:#172218; border-color:#2c4a2f; }
 .addln:hover { background:#20321f; color:#bfe6c8; }
 .del { margin-left:8px; padding:0 8px; line-height:1.4; color:#a06a6a;
        background:#221718; border-color:#4a2c2c; }
 .del:hover { background:#3a2020; color:#f0b4ad; }
 .line.gone { opacity:0.35; }
 .line.gone .txt { text-decoration:line-through; }
 .cf { display:inline-flex; align-items:center; gap:5px; color:#8fa9c8;
       font-size:11.5px; font-variant-numeric:tabular-nums; }
 .cfbar { display:inline-block; width:30px; height:4px; background:#2a2a30;
          border-radius:2px; overflow:hidden; }
 .cfbar i { display:block; height:100%; background:#5c7a99; }
 .head .cf { width:74px; flex:none; }
 .toprow { display:flex; gap:18px; align-items:flex-start; justify-content:space-between; }
 #mapwrap { width:min(52vw,660px); flex:none; }
 #map { display:block; width:100%; height:52px; cursor:crosshair; background:#141416;
        border:1px solid #2a2a2c; border-radius:6px; }
 #maprow { font-size:12px; color:#8a8a92; margin-top:4px; }
 #map-label b { color:#d8b06a; font-variant-numeric:tabular-nums; }
 .w.sus { border-color:#7a4a2a; box-shadow: inset 3px 0 0 #c8752e; }
 .w.sus small { color:#c08a4a; }
</style>
<div id="top">
<header>
  <div class="toprow">
  <h1>__TITLE__</h1>
  <div id="mapwrap">
    <canvas id="map" title="the whole track: vocal above, recognised lines below, amber where the vocal is loud and no line covers it, orange in the bar where two lines overlap. Drag to pick a working region."></canvas>
    <div class="row" id="maprow">
      <!-- The label is kept for the code that writes into it, but not shown: what it
           said is already visible on the map itself. -->
      <span id="map-label" style="display:none">whole track</span>
      <button id="map-clear" title="снять ограничение вида на область">весь трек</button>
      <!-- Typed bounds of the audition selection, so a stretch named by time (a list of
           spots to check) can be found without dragging for it (29.10.2026). -->
      <span id="range" title="выделение по времени: впиши начало и конец в секундах, Enter — показать; пробел играет">
        от <input id="rg0" inputmode="decimal" placeholder="95.17">
        до <input id="rg1" inputmode="decimal" placeholder="96.03"></span>
    </div>
  </div>
  </div>
  <div class="row">
    <audio id="a" src="__AUDIO__"></audio>
    <!-- Kept out of sight: banner() writes the playback-accuracy notice here, and the
         notice only matters when something is wrong. -->
    <span id="mode" style="display:none"></span>
  </div>
  <!-- The tally and the filters are hidden, not deleted: marking by keyboard still works
       and the counters behind these ids are still updated, so nothing that reads them
       breaks. Only the row itself is gone from view. -->
  <div class="row" style="margin-top:7px; display:none">
    <span class="tally">
      <span class="dot" style="background:var(--hit)"></span><b id="n-hit">0</b>
      <span class="dot" style="background:var(--part);margin-left:12px"></span><b id="n-part">0</b>
      <span class="dot" style="background:var(--miss);margin-left:12px"></span><b id="n-miss">0</b>
      <span style="color:#7a7a80;margin-left:12px"><b id="n-none">0</b></span>
      <span style="color:#c8952a;margin-left:12px"><b id="n-empty">0</b></span>
    </span>
    <button id="f-all">все</button>
    <button id="f-unmarked">неотмеченные</button>
    <button id="f-bad">проблемные</button>
    <button id="f-sus">сомнительные</button>
    <button id="clear">сбросить пометки</button>
  </div>
  <div class="row" style="margin-top:6px">
    <span style="color:#8a8a92;font-size:12px" title="Пометки относятся к выбранной строке или прослушанному слову/слогу. Повтор цифры снимает вокал; 0 снимает оценку. Работает и в русской раскладке.">G — зелёный · B — красный · N — жёлтый &nbsp; | &nbsp; 1–3 — вокал · 4 — бэк</span>
  </div>
  <div class="row" style="margin-top:6px">
    <button id="pl-complete" title="Сохранить текущие правки и отметить проверку таймингов завершённой"
            style="background:#2d5c3a;border-color:#3f8a55;color:#dff0e4;font-weight:600">Проверка завершена</button>
    <span id="pl-complete-status"></span> __MARKS__</div>
</header>
<section id="panel">
  <div class="row">
    <b id="pl-title">строка не выбрана</b>
    <span id="pl-cursor" title="положение курсора на осциллограмме">0.000s</span>
    <label title="на замедленном воспроизведении границу между двумя звуками ставить заметно легче">скорость
      <select id="rate">
        <option value="1">1x</option>
        <option value="0.75">0.75x</option>
        <option value="0.5">0.5x</option>
        <option value="0.35">0.35x</option>
      </select></label>
    <label title="что звучит: оригинал, вокал, минус или другая дорожка из папки трека. Место в треке сохраняется; осциллограмма и спектрограмма всегда от вокала">дорожка
      <select id="stem"></select></label>
    <button id="pl-v-spec" class="viewbtn on" title="показать/скрыть спектрограмму вокала, как в Aegisub">спектрограмма</button>
    <button id="pl-v-wave" class="viewbtn on" title="показать/скрыть осциллограмму вокала">осциллограмма</button>
    <span class="gran" title="что двигают ручки: границы слогов, слов или только начало и конец строки">
      <button data-gran="syllable" class="viewbtn">слог</button><button data-gran="word" class="viewbtn">слово</button><button data-gran="line" class="viewbtn">строка</button></span>
    <button id="pl-undo" title="отменить последнюю правку (Ctrl+Z)" disabled>↶</button>
    <button id="pl-redo" title="вернуть отменённое (Ctrl+Shift+Z)" disabled>↷</button>
    <button id="pl-realign" title="выровнять заново только эту строку, в её границах" class="go">re-align this line</button>
    <button id="pl-snap" title="подтянуть каждую границу к ближайшей тишине в вокале">snap edges to audio</button>
    <button id="save" title="скачать цветные пометки файлом">save marks</button>
    <button id="pl-save" title="записать эти тайминги в проект, сохранив предыдущий файл"
            style="background:#2d5c3a;border-color:#3f8a55;color:#dff0e4;font-weight:600">save to project</button>
    <span id="pl-status"></span>
  </div>
  <canvas id="pl-wave"></canvas>
  <input id="pl-scroll" type="range" min="0" max="1000" value="0"
         title="move along the track once you have zoomed in">
</section>
</div>
<main id="list"></main>
<script>
const DATA = __DATA__;
/* A silence inside a line is the operator's call, never the aligner's: the aligner leaves
   holes between words where everything is in fact being sung, and they showed up as pairs
   of handles and as the highlight stalling mid-line. So every hole is closed - the earlier
   word or syllable is held up to the next one's start, since onsets are what the aligner
   gets right - unless the unit after it carries gap, which only a double-click sets.
   Closed here, in the page; the file follows on the next edit of the line or on save. */
function closeGaps(ln) {
  const w = ln.words;
  if (!w.length) return;
  const sylOk = x => !!(x.syl && x.syl.length > 1 && x.syl.map(s => s.text).join('') === x.text);
  w.forEach((x, i) => {
    if (sylOk(x)) for (let j = 1; j < x.syl.length; j++) {
      const p = x.syl[j - 1], q = x.syl[j];
      if (!q.gap && q.start > p.end) p.end = q.start;
    }
    const n = w[i + 1];
    if (n && !(n.gap || (sylOk(n) && n.syl[0].gap)) && n.start > x.end) {
      x.end = n.start;
      if (sylOk(x)) x.syl[x.syl.length - 1].end = n.start;
    }
  });
  ln.start = w[0].start; ln.end = w[w.length - 1].end;
}
DATA.lines.forEach(closeGaps);
const KEY = "timingmarks:" + DATA.track;
const AUDIO_SRC = "__AUDIO__";
const a = document.getElementById("a"), list = document.getElementById('list');
/* No run-up and no tail. A padded slice starts before the boundary and stops after it,
   and the cursor then parks past the mark - so what is heard no longer lines up with
   where the boundary is drawn, which reads as the whole markup having shifted. Setting a
   boundary needs playback that begins exactly on it. */
const PAD = 0;
let marks = {};
try { marks = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { marks = {}; }
let stopAt = null, current = null, ticker = null;

/* Times on screen are seconds by default, because that is what every tool and every
   report speaks. But five minutes into a track "301.83" says nothing to the ear, and
   the operator wanted to read 5:01.83 instead. The one switch is the playhead readout
   above the waveform - clicking it flips every time on the page; the line and word
   times themselves are not clickable. Remembered across reloads; durations stay in seconds either way, a length
   is not a position. */
let clockMode = 's';
try { clockMode = localStorage.getItem('timing-clock') || 's'; } catch (e) {}
function ft(v, digits = 2) {
  if (clockMode !== 'ms') return v.toFixed(digits);
  const m = Math.floor(v / 60), sec = v - m * 60;
  return m + ':' + sec.toFixed(digits).padStart(3 + digits, '0');
}
function toggleClock() {
  clockMode = clockMode === 'ms' ? 's' : 'ms';
  try { localStorage.setItem('timing-clock', clockMode); } catch (e) {}
  DATA.lines.forEach((_, i) => rebuildLine(i));
  if (typeof drawPanel === 'function') drawPanel();
}

/* Precise mode.
   An <audio> element cannot stop on a mark: pause() only stops feeding the output,
   and whatever already sits in the sound card's buffer still plays - tens of
   milliseconds, which is exactly the "it stops late" feeling when auditioning single
   words. Web Audio schedules a slice by sample instead, so the end lands where it was
   asked to. It needs the file's bytes, and a page opened from disk is not allowed to
   read its neighbours, so this switches on only when the folder is served over HTTP.  */
let ctx = null, buffer = null, source = null, precise = false;

/* Playback state lives here rather than being inferred from the audio element.
   Without it there was nothing for the spacebar to stop, and no position to draw a
   cursor at - which is why neither appeared to work. */
let playing = false, playAnchor = 0, playOffset = 0, cursor = 0, raf = null;
let rate = 1;
document.getElementById('rate').onchange = e => {
  rate = parseFloat(e.target.value);
  if (playing) { const at = positionNow(); stopAll(); playFromPoint(at); }
};

function positionNow() {
  if (!playing) return cursor;
  return precise ? playOffset + (ctx.currentTime - playAnchor) * rate : a.currentTime;
}
function stopAll() {
  cursor = positionNow();
  if (source) { try { source.stop(); } catch (e) {} source = null; }
  if (!a.paused) a.pause();
  playing = false;
  stopAt = null;
  if (raf) { cancelAnimationFrame(raf); raf = null; }
  document.querySelectorAll('.playing').forEach(el => el.classList.remove('playing'));
  drawPanel();
}
function followCursor() {
  drawPanel();
  raf = playing ? requestAnimationFrame(followCursor) : null;
}

async function tryPrecise() {
  if (location.protocol === 'file:') {
    banner('reading from disk — stop lands a few tens of ms late. '
         + 'For sample-accurate playback serve this folder: '
         + '<code>python3 -m http.server 8080</code> then open '
         + '<code>http://localhost:8080/</code>');
    return;
  }
  try {
    banner('decoding audio…');
    const bytes = await (await fetch(AUDIO_SRC)).arrayBuffer();
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    buffer = await ctx.decodeAudioData(bytes);
    precise = true;
    a.style.display = 'none';
    banner('sample-accurate playback', true);
  } catch (e) {
    banner('could not decode (' + e.message + ') — falling back to the plain player');
  }
}

function banner(html, ok) {
  const el = document.getElementById('mode');
  el.innerHTML = html;
  el.style.color = ok ? '#7fb98a' : '#c79a4a';
}

function playPrecise(from, to) {
  if (source) { try { source.stop(); } catch (e) {} source.disconnect(); source = null; }
  if (ctx.state === 'suspended') ctx.resume();
  const pad = PAD;
  const start = Math.max(0, from - pad);
  const dur = Math.max(0.02, (to + pad) - start);
  const gain = ctx.createGain();
  const t0 = ctx.currentTime + 0.02;
  const real = dur / rate;              // how long the slice lasts on the wall clock
  // Short ramps: a slice cut dead at a zero crossing still clicks.
  gain.gain.setValueAtTime(0, t0);
  gain.gain.linearRampToValueAtTime(1, t0 + 0.006);
  gain.gain.setValueAtTime(1, t0 + real - 0.006);
  gain.gain.linearRampToValueAtTime(0, t0 + real);
  source = ctx.createBufferSource();
  const fragment=source;
  source.buffer = buffer;
  source.playbackRate.value = rate;
  source.connect(gain).connect(ctx.destination);
  source.onended = () => {
    if(source!==fragment) return;
    source=null;
    // The fragment is over: say so, and park the cursor on its last moment - which is
    // where the next nudge of that boundary wants to start from.
    playing = false;
    cursor = start + dur;
    if (raf) { cancelAnimationFrame(raf); raf = null; }
    if (current) current.classList.remove('playing');
    drawPanel();
  };
  playing = true; playAnchor = t0; playOffset = start;
  source.start(t0, start, dur);
  if (!raf) followCursor();
}

// The timeupdate event fires roughly four times a second, so stopping on it overshoots
// the end of a word by up to a quarter of a second - long enough to hear the next one
// and misjudge the boundary. Poll on animation frames instead, which lands within a
// frame of the mark.
function tick() {
  if (stopAt === null) { ticker = null; return; }
  if (a.currentTime >= stopAt) {
    a.pause();
    a.currentTime = stopAt;      // land on the mark, so a replay starts identically
    cursor = stopAt;
    stopAt = null;
    playing = false;
    if (raf) { cancelAnimationFrame(raf); raf = null; }
    if (current) current.classList.remove('playing');
    ticker = null;
    drawPanel();
    return;
  }
  ticker = requestAnimationFrame(tick);
}

function play(from, to, el) {
  if (current) current.classList.remove('playing');
  current = el; el.classList.add('playing');
  if (precise) { playPrecise(from, to); return; }
  const pad = PAD;
  if (ticker) { cancelAnimationFrame(ticker); ticker = null; }
  a.currentTime = Math.max(0, from - pad);
  a.playbackRate = rate;
  stopAt = to + pad;
  a.play();
  playing = true; playOffset = Math.max(0, from - pad);
  ticker = requestAnimationFrame(tick);
  if (!raf) followCursor();
}

// Dragging the transport bar or hitting the audio element's own play button means the
// listener wants to roam, so drop the pending stop rather than yanking them back.
a.addEventListener('seeking', () => {
  if (stopAt !== null && (a.currentTime > stopAt + 0.5 || a.currentTime < stopAt - 60)) {
    stopAt = null;
    if (current) current.classList.remove('playing');
  }
});

const VOCAL_KEY = 'timingvocals:' + DATA.track;
const VOCAL_AT = VOCAL_KEY + ':at';
const VOCAL_COLORS = { 1: '#79a7da', 2: '#ab91ce', 3: '#ca96b1', 4: '#9aa5b5' };
let vocals = {};
try { vocals = JSON.parse(localStorage.getItem(VOCAL_KEY) || '{}'); } catch (e) {}
let vocalTimer = null;
function paintVocal(el) {
  el.querySelectorAll(':scope > .vocal-tail').forEach(t => t.remove());
  const value = vocals[el.dataset.id];
  if (!VOCAL_COLORS[value]) return;
  const tail = document.createElement('span');
  tail.className = 'vocal-tail';
  tail.style.backgroundColor = VOCAL_COLORS[value];
  tail.title = value === 4 ? 'вокал 4 (бэк)' : `вокал ${value}`;
  tail.setAttribute('aria-label', tail.title);
  el.appendChild(tail);
}
function sendVocals() {
  return fetch('/api/vocals', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, keepalive: true,
    body: JSON.stringify({ track: DATA.track, at: +(localStorage.getItem(VOCAL_AT) || 0), vocals }),
  }).catch(() => {});
}
function setVocal(el, value) {
  const id = el.dataset.id;
  if (!id) return;
  if (vocals[id] === value) delete vocals[id]; else vocals[id] = value;
  localStorage.setItem(VOCAL_KEY, JSON.stringify(vocals));
  localStorage.setItem(VOCAL_AT, Date.now());
  paintVocal(el);
  clearTimeout(vocalTimer);
  vocalTimer = setTimeout(sendVocals, 300);
}
(async () => {
  try {
    const res = await fetch('timing%20vocals.json', { cache: 'no-store' });
    const disk = res.ok ? await res.json() : null;
    if (disk && disk.track !== DATA.track) return;
    const at = +(localStorage.getItem(VOCAL_AT) || 0);
    if (disk && (!at || (disk.at || 0) > at)) {
      vocals = disk.vocals || {};
      localStorage.setItem(VOCAL_KEY, JSON.stringify(vocals));
      localStorage.setItem(VOCAL_AT, disk.at || Date.now());
      document.querySelectorAll('.head,.w,.sylbar .s').forEach(paintVocal);
    } else if (at && JSON.stringify((disk && disk.vocals) || {}) !== JSON.stringify(vocals)) {
      sendVocals();
    }
  } catch (e) {}
})();
addEventListener('pagehide', () => {
  if (vocalTimer) { clearTimeout(vocalTimer); sendVocals(); }
});

const CLASSES = { hit: 'hit', part: 'part', miss: 'miss' };
function paint(el) {
  const id = el.dataset.id;
  Object.values(CLASSES).forEach(c => el.classList.remove(c));
  const m = marks[id];
  paintVocal(el);
  if (m) el.classList.add(CLASSES[m]);
  const box = el.closest('.line');
  if (box && el.classList.contains('head')) {
    Object.values(CLASSES).forEach(c => box.classList.remove(c));
    if (m) box.classList.add(CLASSES[m]);
  }
}
function setMark(el, value) {
  const id = el.dataset.id;
  if (!value) delete marks[id]; else marks[id] = value;
  localStorage.setItem(KEY, JSON.stringify(marks));
  marksChanged();
  paint(el);
  tally();
  applyFilter();
}
function tally() {
  const c = { hit: 0, part: 0, miss: 0 };
  Object.values(marks).forEach(v => c[v] !== undefined && c[v]++);
  document.getElementById('n-hit').textContent = c.hit;
  document.getElementById('n-part').textContent = c.part;
  document.getElementById('n-miss').textContent = c.miss;
  document.getElementById('n-none').textContent = DATA.total - (c.hit + c.part + c.miss);
  reportProgress();
}
/* Progress is the share of words the operator has clicked to hear, not marked - marks
   are not used in practice (03.11.2026). Only a click on the word itself counts: playing
   a line, a fragment or the transport bar does not, because hearing a word go past is
   not checking its boundaries. Clicked words are kept in localStorage by word id, so a
   word whose text or times are edited stays counted. The share goes to the timing
   server, which leaves it in the track folder for the web UI's percent; a static copy
   of the page without the server just fails quietly. */
const HEARD_KEY = "timingheard:" + DATA.track;
let heard = new Set();
try { heard = new Set(JSON.parse(localStorage.getItem(HEARD_KEY) || "[]")); } catch (e) { heard = new Set(); }
const heardKey = (w, i, j) => w.id || `${i}.${j}`;
function heardWord(i, j) {
  const w = DATA.lines[i] && DATA.lines[i].words[j];
  if (!w || heard.has(heardKey(w, i, j))) return;
  heard.add(heardKey(w, i, j));
  try { localStorage.setItem(HEARD_KEY, JSON.stringify([...heard])); } catch (e) {}
  reportProgress();
}
let progressTimer = null;
function reportProgress() {
  clearTimeout(progressTimer);
  progressTimer = setTimeout(() => {
    let done = 0, total = 0;
    DATA.lines.forEach((ln, i) => ln.words.forEach((w, j) => {
      total++;
      if (heard.has(heardKey(w, i, j))) done++;
    }));
    fetch('/api/progress', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ done, total }) }).catch(() => {});
  }, 500);
}

/* While the caret is in a field, the keyboard belongs to the text and not to the
   shortcuts. Without this the space bar started and stopped playback instead of typing a
   space, and ")" could not be typed at all: it is Shift+0, whose code is Digit0, and
   Digit0 is the shortcut for clearing a mark - so the shortcut swallowed the character
   before the field ever saw it. */
function isTyping(target) {
  if (!target || !target.closest) return false;
  return !!target.closest('.txt, .tt, input, textarea, [contenteditable="true"]');
}

document.addEventListener('keydown', e => {
  /* Undo works even while typing in a field: it is the one command whose whole purpose
     is to rescue an edit that has just gone wrong. */
  if ((e.ctrlKey || e.metaKey) && e.code === 'KeyZ') {
    e.preventDefault();
    if (e.shiftKey) redo(); else undo();
    return;
  }
  if ((e.ctrlKey || e.metaKey) && e.code === 'KeyY') { e.preventDefault(); redo(); return; }

  if (isTyping(e.target)) return;
  if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
  if (e.code === 'Space') {
    e.preventDefault();
    if (playing) { stopAll(); return; }
    if (playSelection()) return;
    /* Bounded by the selected line: playing past its end brings the next line's singing
       in while the eye is still on this one. */
    if (selLine >= 0 && bounds && cursor < bounds[1] - 0.02) {
      play(cursor, bounds[1], document.querySelector(`[data-lid="${selectedLid}"]`));
    } else {
      playFromPoint(cursor);
    }
    return;
  }
  if (e.code === 'KeyI' && selLine >= 0) { e.preventDefault(); setBound(0); return; }
  if (e.code === 'KeyO' && selLine >= 0) { e.preventDefault(); setBound(1); return; }
  /* Whatever is playing, or else whatever is selected: both are things just pointed
     at, so neither can be marked by surprise. */
  const markTarget = current
    || (selectedLid ? document.querySelector(`[data-lid="${selectedLid}"]`) : null);
  if (!markTarget) return;
  const vocalKey = /^(?:Digit|Numpad)([1-4])$/.exec(e.code);
  if (vocalKey) { e.preventDefault(); setVocal(markTarget, +vocalKey[1]); return; }
  const map = { KeyG: 'hit', KeyB: 'miss', KeyN: 'part', Digit0: '', Numpad0: '' };
  if (e.code in map) { e.preventDefault(); setMark(markTarget, map[e.code]); return; }

});

let filter = 'all';
let workRegion = null;
function applyFilter() {
  document.querySelectorAll('.line').forEach(box => {
    const head = box.querySelector('.head');
    const ids = [head, ...box.querySelectorAll('.w')].map(el => el.dataset.id);
    const states = ids.map(i => marks[i]);
    let show = true;
    if (filter === 'unmarked') show = states.some(s => !s);
    if (filter === 'bad') show = states.some(s => s === 'part' || s === 'miss');
    if (filter === 'sus') show = !!box.querySelector('.w.sus');
    if (workRegion) {
      const ln = DATA.lines[+head.dataset.id.slice(1)];
      show = show && ln.end > workRegion.t0 && ln.start < workRegion.t1;
    }
    box.classList.toggle('hidden', !show);
  });
}
document.getElementById('f-all').onclick = () => { filter = 'all'; applyFilter(); };
document.getElementById('f-unmarked').onclick = () => { filter = 'unmarked'; applyFilter(); };
document.getElementById('f-bad').onclick = () => { filter = 'bad'; applyFilter(); };
document.getElementById('f-sus').onclick = () => {
  filter = 'sus';
  document.querySelectorAll('.line').forEach(b => b.classList.add('open'));
  applyFilter();
};
document.getElementById('clear').onclick = () => {
  if (!confirm('Clear every mark?')) return;
  marks = {}; localStorage.removeItem(KEY);
  marksChanged();
  document.querySelectorAll('.head,.w,.sylbar .s').forEach(paint); tally(); applyFilter();
};

/* Marks also live in `timing marks.json` beside the track, written after every change,
   because browser storage reaches nobody else and dies with the browser profile. The
   newer side wins on load: a browser with no marks takes the file, and marks made before
   this existed, which carry no time, go to the file. The track name is checked both ways
   because one server serves one track, and an old tab may belong to another. */
const MARKS_AT = KEY + ':at';
let marksTimer = null;
function sendMarks() {
  fetch('/api/marks', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, keepalive: true,
    body: JSON.stringify({ track: DATA.track, at: +(localStorage.getItem(MARKS_AT) || 0), marks }),
  }).catch(() => {});
}
function marksChanged() {
  localStorage.setItem(MARKS_AT, Date.now());
  clearTimeout(marksTimer);
  marksTimer = setTimeout(sendMarks, 300);
}
(async () => {
  let disk = null;
  try {
    const res = await fetch('timing%20marks.json', { cache: 'no-store' });
    if (res.ok) disk = await res.json();
  } catch (e) { return; }
  if (disk && disk.track !== DATA.track) return;
  const saved = (disk && disk.marks) || {};
  const at = +(localStorage.getItem(MARKS_AT) || 0);
  const local = Object.keys(marks).length;
  if (Object.keys(saved).length && (!local || (at && (disk.at || 0) > at))) {
    marks = saved;
    localStorage.setItem(KEY, JSON.stringify(marks));
    localStorage.setItem(MARKS_AT, disk.at || Date.now());
    document.querySelectorAll('.head,.w,.sylbar .s').forEach(paint); tally(); applyFilter();
  } else if (local && JSON.stringify(saved) !== JSON.stringify(marks)) {
    sendMarks();
  }
})();
document.getElementById('save').onclick = () => {
  const out = { track: DATA.track, saved: new Date().toISOString(), marks, vocals };
  const blob = new Blob([JSON.stringify(out, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url; link.download = 'timing marks.json'; link.click();
  URL.revokeObjectURL(url);
};

const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');
/* The aligner's confidence is no longer shown. It is only comparable within one track,
   and on dense or distorted singing it reads low even where the timings are right - so
   as a number on screen it misled more than it helped. What a line actually sits on is
   checked against the vocal stem instead. */
function confHtml() { return ''; }
var annotationLayout;
function reindexAnnotations() {
  const layout={};
  DATA.lines.forEach((ln,i) => {
    const lid=ln.id || ln._tmp || (ln._tmp='line-'+Math.random().toString(36).slice(2));
    layout['L'+i]='line:'+lid;
    ln.words.forEach((w,j) => {
      const wid=w.id || w._editKey || (w._editKey='word-'+Math.random().toString(36).slice(2));
      layout[`W${i}.${j}`]='word:'+wid;
      (w.syl || []).forEach((_,k) => { layout[`S${i}.${j}.${k}`]=`syllable:${wid}:${k}`; });
    });
  });
  if (annotationLayout) {
    const paths=Object.fromEntries(Object.entries(layout).map(([path,id])=>[id,path]));
    const move=values => {
      const next={};
      Object.entries(values).forEach(([path,value]) => {
        const id=annotationLayout[path];
        if (!id) next[path]=value;
        else if (paths[id]) next[paths[id]]=value;
      });
      return next;
    };
    const nextMarks=move(marks), nextVocals=move(vocals);
    if (JSON.stringify(nextMarks)!==JSON.stringify(marks)) {
      marks=nextMarks; localStorage.setItem(KEY,JSON.stringify(marks)); marksChanged();
    }
    if (JSON.stringify(nextVocals)!==JSON.stringify(vocals)) {
      vocals=nextVocals; localStorage.setItem(VOCAL_KEY,JSON.stringify(vocals));
      localStorage.setItem(VOCAL_AT,Date.now());
      clearTimeout(vocalTimer); vocalTimer=setTimeout(sendVocals,300);
    }
  }
  annotationLayout=layout;
}
function renderWordChips(box, ln, i) {
  reindexAnnotations();
  const words = document.createElement('div');
  words.className = 'words';
  ln.words.forEach((w, j) => {
    const b = document.createElement('span');
    b.className = 'w';
    b.dataset.from = w.start; b.dataset.to = w.end; b.dataset.id = `W${i}.${j}`;
    b.dataset.line = i; b.dataset.j = j;
    const sc = w.s || { sus: 0, conf: 0, voiced: 1, pace: 1 };
    if (sc.sus >= DATA.cutoff) b.classList.add('sus');
    b.title = `suspicion ${sc.sus} · voiced ${sc.voiced} · pace ${sc.pace}`;
    /* The editing controls live on the word itself. They were briefly in a separate
       strip under the waveform, which meant every token appeared twice on screen - once
       to read and once to edit - and the two lists had to be kept in step for no gain. */
    b.innerHTML = `<span class="tt" contenteditable="false" spellcheck="false">${esc(w.text)}</span>`
      + `<small>${ft(w.start)} (${(w.end - w.start).toFixed(2)})</small>`
      + `<button class="tmore" title="править этот токен">▾</button>`
      + `<span class="tmenu">`
      +   `<button class="tedit" title="править текст токена">✎</button>`
      +   `<button class="tadd" title="разделить токен по дефисам; без дефиса — разделить время пополам"><svg class="ticon" viewBox="0 0 16 12" width="16" height="12" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="3.2" cy="6" r="2.4"/><path d="M8 .5v11"/><circle cx="12.8" cy="6" r="2.4"/></svg></button>`
      +   (j > 0
            ? `<button class="tnl" title="новая строка с этого слова: оно и все следующие уходят на новую строку">↵</button>` : '')
      +   (j < ln.words.length - 1
            ? `<button class="tjoin" title="соединить со следующим токеном">⇥</button>` : '')
      +   `<button class="tdel" title="удалить токен, время уйдёт соседу">&times;</button>`
      + `</span>`;
    b.onclick = e => {
      e.stopPropagation();
      if (e.target.closest('button')) { tokenAction(e, i, j, b); return; }
      if (e.target.closest('.tt') && e.target.getAttribute('contenteditable') === 'true') return;
      play(w.start, w.end, b);
      heardWord(i, j);
      if (gran === 'syllable') openSyl(i, j);
    };
    words.appendChild(b);
  });
  const old = box.querySelector(':scope > .words');
  if (old) old.remove();
  box.insertBefore(words, box.querySelector('.sylbar'));
  words.querySelectorAll('.w').forEach(paint);
}
function renderList() {
DATA.lines.forEach(ln => { ln.words = ln.words.flatMap(cutToken); restoreApostrophes(ln); updateLineBounds(ln); });
reindexAnnotations();
list.innerHTML = '';
DATA.lines.forEach((ln, i) => {
  const box = document.createElement('div');
  box.className = 'line';
  const head = document.createElement('div');
  head.className = 'head';
  head.dataset.from = ln.start; head.dataset.to = ln.end; head.dataset.id = 'L' + i;
  head.dataset.lid = ln.id || ln._tmp || ('L' + i);
  head.innerHTML = `<span class="idx">${i}</span>`
    + `<span class="t">${ft(ln.start)} – ${ft(ln.end)} <span class="flag">${ln.flag || ''}</span></span>`
    + confHtml(ln.conf)
    + `<span class="txt" contenteditable="true" spellcheck="false">${esc(ln.text)}</span>`
    + `<button class="splitwords" title="разбить строку на токены по пробелам"><svg viewBox="0 0 26 12" width="26" height="12" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="3.2" cy="6" r="2.4"/><path d="M8.1 .5v11"/><circle cx="13" cy="6" r="2.4"/><path d="M17.9 .5v11"/><circle cx="22.8" cy="6" r="2.4"/></svg></button>`
    + `<button class="addln" title="добавить пустую строку следом">+</button>`
    + `<button class="del" title="удалить строку из разметки">&times;</button>`;
  head.onclick = ev => {
    /* The buttons and the text field carry their own meaning; a handler on the row
       itself runs before any delegated one, so they have to be excluded here
       rather than stopped later. */
    if (ev.target.closest('.del, .addln, .splitwords, .txt')) return;
    box.classList.toggle('open');
    /* Selecting a line puts the cursor at its start and stops any sound: reading down
       a list should not set forty seconds of audio going. */
    stopAll();
    selectLine(i);
    cursor = ln.start;
    drawPanel();
  };
  box.appendChild(head);

  renderWordChips(box, ln, i);
  const sb = document.createElement('div');
  sb.className = 'sylbar';
  box.appendChild(sb);
  list.appendChild(box);
});
renderSylbar();
document.querySelectorAll('.head,.w,.sylbar .s').forEach(paint);
tally();
applyFilter();
refreshDeleted();
restoreSelection();
updateCursorHighlights();
}
renderList();
tryPrecise().then(restoreStem);

/* Stem switch. Every audio file of the track is offered; switching keeps the place and,
   if it was playing, carries on from there on the new stem. Decoded stems are kept, so
   flipping back and forth is instant after the first time. */
const stemSel = document.getElementById('stem'), buffers = {};
const stemUrl = path => path.split('/').map(encodeURIComponent).join('/');
let stemNow = AUDIO_SRC;
(DATA.stems || []).forEach(s => stemSel.add(new Option(s.label, s.path, false, s.path === AUDIO_SRC)));
if (stemSel.options.length < 2) stemSel.parentElement.style.display = 'none';
async function switchStem(path) {
  if (path === stemNow) return;
  const was = playing, at = positionNow();
  if (playing) stopAll();
  if (buffer && !buffers[stemNow]) buffers[stemNow] = buffer;
  stemNow = path;
  stemSel.value = path;
  try { localStorage.setItem('timing-stem:' + DATA.track, path); } catch (e) {}
  a.src = stemUrl(path);
  if (precise) {
    if (!buffers[path]) {
      banner('decoding audio…');
      stemSel.disabled = true;
      try {
        buffers[path] = await ctx.decodeAudioData(await (await fetch(stemUrl(path))).arrayBuffer());
      } finally { stemSel.disabled = false; }
      banner('sample-accurate playback', true);
    }
    if (stemNow !== path) return;           // switched again while this one decoded
    buffer = buffers[path];
  }
  cursor = at;
  if (was) playFromPoint(at);
  drawPanel();
}
stemSel.onchange = e => { e.target.blur(); switchStem(e.target.value); };
function restoreStem() {
  let saved = null;
  try { saved = localStorage.getItem('timing-stem:' + DATA.track); } catch (e) {}
  if (saved && (DATA.stems || []).some(s => s.path === saved)) switchStem(saved);
}

/* ---- the selected line, drawn against the vocal, with movable bounds ---- */
const panel = document.getElementById('panel');
const wave = document.getElementById('pl-wave');
const wctx = wave.getContext('2d');
const plStatus = document.getElementById('pl-status');
let selLine = -1, bounds = null, grab = null, grabTimes = null;
const EDIT_ZONE = 0.5;           // below this fraction of the height, edges are draggable
let view = null;                 // what the panel currently shows, in seconds
let sel0 = null, sel1 = null;    // an audition selection, independent of bounds
let dragSel = null;

/* Spectrogram above, envelope below, either one can be hidden; never both, or there
   would be nothing left to click on. The boundary handles live in the lower half of the
   envelope and the cursor everywhere above it - the upper half of the envelope as well,
   as it was before the spectrogram came, since that is where the hand is used to placing
   it (26.10.2026). The spectrogram takes the handles only when it is shown alone. */
const SPEC_H = 140, WAVE_H = 125;
let views = { spec: true, wave: true };
try { Object.assign(views, JSON.parse(localStorage.getItem('timing-views') || '{}')); } catch (e) {}
if (!DATA.spec) views.spec = false;
if (!views.spec && !views.wave) views.wave = true;
function panelHeight() { return (views.spec ? SPEC_H : 0) + (views.wave ? WAVE_H : 0); }
function editZone() {
  if (!views.wave) return EDIT_ZONE;
  return ((views.spec ? SPEC_H : 0) + WAVE_H * EDIT_ZONE) / panelHeight();
}
function syncViewButtons() {
  document.getElementById('pl-v-spec').classList.toggle('on', views.spec);
  document.getElementById('pl-v-wave').classList.toggle('on', views.wave);
  document.getElementById('pl-v-spec').disabled = !DATA.spec;
}
['spec', 'wave'].forEach(k => {
  document.getElementById('pl-v-' + k).onclick = () => {
    views[k] = !views[k];
    if (!views.spec && !views.wave) views[k === 'spec' ? 'wave' : 'spec'] = true;
    try { localStorage.setItem('timing-views', JSON.stringify(views)); } catch (e) {}
    syncViewButtons();
    panelFit();
  };
});
syncViewButtons();

const specTiles = [];
function specTile(k) {
  if (!specTiles[k]) {
    const img = new Image();
    img.onload = () => { img.ready = true; drawPanel(); };
    img.src = DATA.spec.dir.split('/').map(encodeURIComponent).join('/') + '/'
      + String(k).padStart(3, '0') + '.png';
    specTiles[k] = img;
  }
  return specTiles[k];
}
function drawSpec(t0, t1, W, top, h) {
  const S = DATA.spec, c0 = t0 * S.cps, c1 = t1 * S.cps;
  wctx.imageSmoothingEnabled = (c1 - c0) > W;   // squeeze smoothly, stretch as blocks
  for (let k = Math.max(0, Math.floor(c0 / S.tile)); k < S.n && k * S.tile < c1; k++) {
    const img = specTile(k);
    if (!img.ready) continue;
    const s0 = Math.max(0, c0 - k * S.tile), s1 = Math.min(img.width, c1 - k * S.tile);
    if (s1 <= s0) continue;
    const d0 = (k * S.tile + s0 - c0) / (c1 - c0) * W;
    const d1 = (k * S.tile + s1 - c0) / (c1 - c0) * W;
    wctx.drawImage(img, s0, 0, s1 - s0, img.height, d0, top, d1 - d0, h);
  }
}

function panelFit() {
  const r = wave.getBoundingClientRect();
  wave.style.height = panelHeight() + 'px';
  wave.width = Math.floor(r.width * devicePixelRatio);
  wave.height = Math.floor(panelHeight() * devicePixelRatio);
  drawPanel();
}
addEventListener('resize', panelFit);

function panelSpan() {
  return view ? [view.t0, view.t1] : [0, 1];
}
function resetView() {
  const ln = DATA.lines[selLine];
  const pad = 1.5;
  view = { t0: Math.max(0, ln.start - pad), t1: ln.end + pad };
}
function timeAt(px) {
  const [t0, t1] = panelSpan();
  return t0 + (px / wave.clientWidth) * (t1 - t0);
}
function syncScroll() {
  const bar = document.getElementById('pl-scroll');
  const span = view.t1 - view.t0;
  const room = Math.max(0.001, (DATA.duration || span) - span);
  bar.value = Math.round(Math.min(1, Math.max(0, view.t0 / room)) * 1000);
  bar.style.opacity = room > 0.05 ? 1 : 0.35;
}
document.getElementById('pl-scroll').addEventListener('input', e => {
  if (selLine < 0 || !view) return;
  const span = view.t1 - view.t0;
  const room = Math.max(0, (DATA.duration || span) - span);
  view.t0 = (e.target.value / 1000) * room;
  view.t1 = view.t0 + span;
  drawPanel();
});

/* Where two lines' timings overlap. Backing lines sung over the lead are timed on top
   of each other on purpose, but an overlap that was not meant - a boundary dragged past
   the neighbour - looks exactly the same in the numbers, so the stretch is tinted and
   the eye decides. The selected line is taken at its live bounds, so the tint follows
   the handle while it is being dragged. */
function overlapSpans(t0, t1) {
  const iv = DATA.lines.map((l, i) => (i === selLine && bounds)
    ? [bounds[0], bounds[1]] : [l.start, l.end]);
  const out = [];
  for (let i = 0; i < iv.length; i++) {
    if (iv[i][1] < t0 || iv[i][0] > t1) continue;
    for (let j = i + 1; j < iv.length; j++) {
      const a = Math.max(iv[i][0], iv[j][0]), b = Math.min(iv[i][1], iv[j][1]);
      if (b - a > 0.02) out.push([a, b]);
    }
  }
  return out;
}

let mapViewKey = '';
function containsCursor(item, at) { return at>=item.start && at<item.end; }
function updateCursorHighlights() {
  const at=positionNow();
  Array.from(list.children).forEach((box,i)=>{
    const line=DATA.lines[i], alive=!!line && !box.classList.contains('gone');
    const set=(el,name,on)=>{ if(el.classList.contains(name)!==on) el.classList.toggle(name,on); };
    set(box,'at-cursor',alive && containsCursor(line,at));
    const lid=line && (line.id || line._tmp);
    set(box,'selected-line',!!lid && lid===selectedLid);
    box.querySelectorAll('.w').forEach(el=>{
      const word=line && line.words[+el.dataset.j];
      set(el,'at-cursor',alive && !!word && containsCursor(word,at));
    });
    box.querySelectorAll('.sylbar .s').forEach(el=>{
      set(el,'at-cursor',alive && containsCursor({start:+el.dataset.from,end:+el.dataset.to},at));
    });
  });
}
function drawCursorBands(x,H,t0,t1) {
  const at=positionNow(), y=H*editZone();
  DATA.lines.forEach(line=>{
    if (line.end<=t0 || line.start>=t1 || (removed && removed.has(line.id || line._tmp))) return;
    const fill=(item,top,height,alpha)=>{
      if(!containsCursor(item,at)) return;
      const left=x(Math.max(t0,item.start)),right=x(Math.min(t1,item.end));
      if(right<=left) return;
      wctx.fillStyle=`rgba(255,255,255,${alpha})`;
      wctx.fillRect(left,top,right-left,height);
    };
    fill(line,0,H,gran==='line' ? 0.12 : 0.055);
    if(gran==='line') return;
    line.words.forEach(word=>{
      const parts=gran==='syllable' && validSyl(word) ? word.syl : [word];
      parts.forEach(part=>fill(part,y,H-y,0.14));
    });
  });
}
function drawPanel() {
  updateCursorHighlights();
  if (mapReady) drawMap();
  if (selLine < 0 || !bounds) return;
  syncScroll();
  const [t0, t1] = panelSpan(), W = wave.width, H = wave.height;
  /* The map frames what the panel shows, so it follows every zoom and scroll. Only
     redrawn when the span actually changed - drawPanel runs on every mouse move of a
     drag, and the map walks the whole track's peaks. */
  const vk = t0.toFixed(3) + ':' + t1.toFixed(3);
  if (vk !== mapViewKey) mapViewKey = vk;
  const specH = views.spec ? SPEC_H * devicePixelRatio : 0;
  const mid = specH + (H - specH) * 0.5, amp = (H - specH) * 0.5 * 0.9;
  wctx.fillStyle = '#141416'; wctx.fillRect(0, 0, W, H);
  const x = t => ((t - t0) / (t1 - t0)) * W;
  if (views.spec) drawSpec(t0, t1, W, 0, specH);

  /* One column of the drawing usually covers several values of the envelope. Taking
     whichever one happens to land under the pixel throws the rest away, and a transient
     between two samples simply vanishes - which is exactly the attack a boundary is
     placed against. Take the loudest value in the column instead: nothing is missed, and
     zooming in never invents detail that is not there. */
  const pps = DATA.pps || 1;
  // Fit the visible envelope into the existing waveform area. Use the same column
  // maxima for scaling and drawing so zoomed-in transients remain intact.
  const columns = new Float32Array(views.wave ? W : 0);
  let visiblePeak = 0;
  for (let px = 0; px < columns.length; px++) {
    const a = Math.floor((t0 + (px / W) * (t1 - t0)) * pps);
    const b = Math.max(a + 1, Math.floor((t0 + ((px + 1) / W) * (t1 - t0)) * pps));
    let v = 0;
    for (let i = a; i < b && i < DATA.peaks.length; i++) {
      if (i >= 0 && DATA.peaks[i] > v) v = DATA.peaks[i];
    }
    columns[px] = v;
    visiblePeak = Math.max(visiblePeak, v);
  }
  // Cap visual gain at 100x: near-silent residue should not fill the panel.
  const waveScale = amp / Math.max(visiblePeak, 0.01);
  wctx.strokeStyle = '#4d5c6b'; wctx.beginPath();
  for (let px = 0; px < columns.length; px++) {
    const height = columns[px] * waveScale;
    wctx.moveTo(px, mid - height);
    wctx.lineTo(px, mid + height);
  }
  wctx.stroke();

  /* Every line that falls in view, not just the one being worked on. A boundary is
     always set against its neighbours - whether a word belongs to this line or the next
     one is the usual question - and with only the selected line drawn there was nothing
     to judge it against. The others are dim and inert: they mark territory, they are not
     handles. */
  const band = H * 0.10;
  wctx.font = `${10 * devicePixelRatio}px ui-sans-serif`;
  DATA.lines.forEach((other, i) => {
    if (i === selLine || other.end < t0 || other.start > t1) return;
    const a = x(other.start), b = x(other.end);
    wctx.fillStyle = 'rgba(150,150,165,0.07)';
    wctx.fillRect(a, 0, Math.max(1, b - a), H);
    wctx.strokeStyle = 'rgba(150,160,180,0.40)'; wctx.lineWidth = devicePixelRatio;
    wctx.beginPath();
    wctx.moveTo(a, 0); wctx.lineTo(a, H);
    wctx.moveTo(b, 0); wctx.lineTo(b, H);
    wctx.stroke();
    // The number, and the words if the line is wide enough on screen to hold them.
    wctx.fillStyle = 'rgba(180,185,195,0.75)';
    wctx.fillText(String(i), a + 3, band);
    if (b - a > 90 * devicePixelRatio) {
      wctx.fillStyle = 'rgba(150,155,165,0.55)';
      wctx.fillText(other.text.slice(0, 44), a + 3 + 14 * devicePixelRatio, band);
    }
  });

  wctx.fillStyle = 'rgba(232,160,88,0.16)';
  for (const [o0, o1] of overlapSpans(t0, t1)) {
    wctx.fillRect(x(o0), 0, Math.max(1, x(o1) - x(o0)), H);
  }

  const ln = DATA.lines[selLine];
  drawCursorBands(x,H,t0,t1);
  // Selection is a muted blue outline; playback occupancy is independent white lighting.
  wctx.strokeStyle='#54738f'; wctx.lineWidth=devicePixelRatio;
  wctx.strokeRect(x(bounds[0]),devicePixelRatio,x(bounds[1])-x(bounds[0]),H-2*devicePixelRatio);

  wctx.fillStyle = '#9aa0a8'; wctx.font = `${11 * devicePixelRatio}px ui-sans-serif`;
  (gran === 'syllable' ? units() : ln.words).forEach(w => wctx.fillText(w.text, x(w.start) + 4, H * 0.97));

  if (gran !== 'line') {
    const sl = edgeSlots();
    wctx.fillStyle = 'rgba(0,0,0,0.35)';
    sl.forEach((a, k) => {
      if (a.prev && !a.next && sl[k + 1]) {
        const g0 = slotTime(a), g1 = slotTime(sl[k + 1]);
        wctx.fillRect(x(g0), H * editZone(), Math.max(1, x(g1) - x(g0)), H * (1 - editZone()));
      }
    });
  }
  wctx.strokeStyle = '#c9a227'; wctx.lineWidth = 2 * devicePixelRatio;
  edgeTimes().forEach(t => {
    wctx.beginPath(); wctx.moveTo(x(t), H * editZone()); wctx.lineTo(x(t), H); wctx.stroke();
  });

  if (sel0 !== null && sel1 !== null) {
    wctx.fillStyle = 'rgba(122,162,208,0.22)';
    wctx.fillRect(x(sel0), 0, Math.max(2, x(sel1) - x(sel0)), H);
  }

  const c = positionNow();
  if (c >= t0 && c <= t1) {
    wctx.strokeStyle = '#f4f4f6'; wctx.lineWidth = 1.5 * devicePixelRatio;
    wctx.beginPath(); wctx.moveTo(x(c), 0); wctx.lineTo(x(c), H); wctx.stroke();
  }
  // Same call drawPanel already made to place the playhead - reusing it here keeps
  // the readout and the line perfectly in sync instead of drifting a frame apart.
  document.getElementById('pl-cursor').textContent = ft(c, 3) + (clockMode === 'ms' ? '' : 's');
}
// Boundaries are shared: the end of one unit is the start of the next, so dragging
// one edge moves both and units stay butted together the way they are sung.
/* Granularity - what the handles are:
     syllable  every syllable boundary inside the words as well (a word without measured
               syllables stays whole); moving one makes that word's syllables "hand"
     word      word boundaries; a word's syllables stretch along with it
     line      only the line's two ends; everything inside stretches in proportion
   The syllable is the smallest unit the highlight knows; the coarser modes are for when
   that much detail is not worth the time. Remembered per browser. */
let gran = 'word';
try { gran = localStorage.getItem('timing-gran') || 'word'; } catch (e) {}
const validSyl = w => !!(w.syl && w.syl.length > 1 && w.syl.map(s => s.text).join('') === w.text);
function stretchSyl(w, a, b) {
  if (!validSyl(w)) return;
  const a0 = w.syl[0].start, b0 = w.syl[w.syl.length - 1].end;
  const k = b0 > a0 ? (b - a) / (b0 - a0) : 0;
  w.syl.forEach(s => { s.start = a + (s.start - a0) * k; s.end = a + (s.end - a0) * k; });
  w.syl[0].start = a; w.syl[w.syl.length - 1].end = b;
}
function units() {
  const out = [];
  DATA.lines[selLine].words.forEach(w => {
    if (gran === 'syllable' && validSyl(w)) w.syl.forEach(s => out.push(s));
    else out.push(w);
  });
  return out;
}
/* A boundary is a slot: the unit edges it moves. Butted units share one slot; a pause
   between them (longer than PAUSE_MIN) is two slots, the end of one and the start of the
   next, so the silence keeps its own edges instead of being closed by the next drag.
   Double-click on a shared boundary buds a pause off it; double-click on either edge
   of a pause closes it there. The layout is frozen while a handle is held, so a pause
   squeezed shut mid-drag does not renumber the handle under the pointer. */
const PAUSE_MIN = 0.05;
let heldSlots = null;
function edgeSlots() {
  if (heldSlots) return heldSlots;
  const u = units();
  if (!u.length) return [];
  const out = [{ prev: null, next: u[0] }];
  u.forEach((x, i) => {
    const n = u[i + 1];
    if (n && n.start - x.end > PAUSE_MIN) out.push({ prev: x, next: null }, { prev: null, next: n });
    else out.push({ prev: x, next: n || null });
  });
  return out;
}
const slotTime = sl => sl.prev ? sl.prev.end : sl.next.start;
function edgeTimes() {
  const w = DATA.lines[selLine].words;
  if (!w.length) return [];
  if (gran === 'line') return [w[0].start, w[w.length - 1].end];
  return edgeSlots().map(slotTime);
}
function applyEdges(times) {
  const ln = DATA.lines[selLine], w = ln.words;
  if (!w.length) return;
  if (gran === 'line') {
    const a0 = w[0].start, b0 = w[w.length - 1].end, a = times[0], b = times[times.length - 1];
    const k = b0 > a0 ? (b - a) / (b0 - a0) : 0, at = t => a + (t - a0) * k;
    w.forEach(x => { const s = at(x.start), e = at(x.end); stretchSyl(x, s, e); x.start = s; x.end = e; });
  } else if (gran === 'syllable') {
    const inner = x => validSyl(x) ? x.syl.slice(1).map(s => s.start.toFixed(3)).join() : '';
    const before = w.map(inner);
    edgeSlots().forEach((sl, k) => { if (sl.prev) sl.prev.end = times[k]; if (sl.next) sl.next.start = times[k]; });
    w.forEach((x, j) => {
      if (!validSyl(x)) return;
      x.start = x.syl[0].start; x.end = x.syl[x.syl.length - 1].end;
      if (inner(x) !== before[j]) x.sf = 'hand';
    });
  } else {
    const was = w.map(x => [x.start, x.end]);
    edgeSlots().forEach((sl, k) => { if (sl.prev) sl.prev.end = times[k]; if (sl.next) sl.next.start = times[k]; });
    w.forEach((x, i) => {
      const [a, b] = [x.start, x.end];
      [x.start, x.end] = was[i];
      stretchSyl(x, a, b);
      x.start = a; x.end = b;
    });
  }
  ln.start = w[0].start; ln.end = w[w.length - 1].end;
  bounds = [ln.start, ln.end];
}
function syncGran() {
  document.querySelectorAll('[data-gran]').forEach(b => b.classList.toggle('on', b.dataset.gran === gran));
}
document.querySelectorAll('[data-gran]').forEach(b => b.onclick = () => {
  gran = b.dataset.gran;
  try { localStorage.setItem('timing-gran', gran); } catch (e) {}
  if (gran !== 'syllable') { sylOpen = null; renderSylbar(); }
  syncGran(); drawPanel();
});
syncGran();
function nearestEdge(t) {
  const times = edgeTimes();
  let best = 0;
  times.forEach((v, i) => { if (Math.abs(v - t) < Math.abs(times[best] - t)) best = i; });
  return best;
}

/* ---- undo / redo ---------------------------------------------------------- */
/* Every edit here is destructive to timings that took a while to get right, and there
   was no way back short of reloading and losing everything since the last save. The
   whole line list is snapshotted before each change: it is a few tens of kilobytes of
   JSON, far cheaper than reconstructing a boundary by ear a second time. */
const history = { past: [], future: [] };
const HISTORY_MAX = 80;

function snapshot() {
  history.past.push(JSON.stringify(DATA.lines));
  if (history.past.length > HISTORY_MAX) history.past.shift();
  history.future.length = 0;   // a fresh edit invalidates anything redone past here
  refreshHistoryButtons();
}

function refreshHistoryButtons() {
  const u = document.getElementById('pl-undo');
  const r = document.getElementById('pl-redo');
  if (u) u.disabled = !history.past.length;
  if (r) r.disabled = !history.future.length;
}

function restoreState(json) {
  DATA.lines = JSON.parse(json);
  const keep = selectedLid;
  renderList();
  selectedLid = keep;
  restoreSelection();
  if (selLine >= 0) bounds = [DATA.lines[selLine].start, DATA.lines[selLine].end];
  drawPanel();
  drawMap();
  refreshHistoryButtons();
}

function undo() {
  if (!history.past.length) return;
  history.future.push(JSON.stringify(DATA.lines));
  restoreState(history.past.pop());
  plStatus.textContent = 'отменено';
}

function redo() {
  if (!history.future.length) return;
  history.past.push(JSON.stringify(DATA.lines));
  restoreState(history.future.pop());
  plStatus.textContent = 'возвращено';
}

/* ---- the tokens of the selected line, editable in place ------------------- */
/* A line's text and its tokens are separate records of the same words, and only the
   tokens carry timing - so a word that is spelled wrong, missing or surplus can only be
   fixed here. Splitting hands half the span to the new token; deleting gives the span
   to a neighbour rather than leaving a hole, since a gap in the middle of a line reads
   as a stall in the highlight. */
async function afterTokenChange() {
  DATA.lines.forEach(updateLineBounds);
  const keep = selectedLid;
  renderList();
  selectedLid = keep;
  restoreSelection();
  if (selLine>=0) bounds=[DATA.lines[selLine].start,DATA.lines[selLine].end];
  drawPanel();
  await pushWords();
}

/* Bound on the chip itself rather than delegated from the list: the chip stops the
   click from bubbling - so that clicking a word does not also act on its row - and a
   delegated listener would therefore never see it. */
async function tokenAction(ev, i, j, chip) {
  const words = DATA.lines[i].words;

  /* The caret opens this word's controls and closes any other, so only one menu is out. */
  if (ev.target.closest('.tmore')) {
    const wasOpen = chip.classList.contains('open');
    document.querySelectorAll('.w.open').forEach(el => el.classList.remove('open'));
    if (!wasOpen) chip.classList.add('open');
    return;
  }

  if (ev.target.closest('.tedit')) {
    const field = chip.querySelector('.tt');
    snapshot();          // taken before typing starts, so undo returns the original word
    chip.classList.add('editing');
    field.setAttribute('contenteditable', 'true');
    field.focus();
    // Select the whole word: the usual reason to open a token is to replace it, not to
    // append to it.
    const range = document.createRange();
    range.selectNodeContents(field);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    return;
  }

  if (ev.target.closest('.tadd')) {
    snapshot();
    const w = words[j];
    const pieces = cutToken(w);
    if (pieces.length > 1) {
      words.splice(j, 1, ...pieces);
    } else {
      const mid = (w.start + w.end) / 2;
      words.splice(j + 1, 0, {
        text: '', start: mid, end: w.end,
        s: { sus: 0, conf: 0, voiced: 1, pace: 1 },
      });
      w.end = mid;
    }
    await afterTokenChange();
  } else if (ev.target.closest('.tjoin')) {
    const next = words[j + 1];
    if (!next) return;
    snapshot();
    const line=DATA.lines[i],left=words[j];
    const parts=[...(left.syl || [{text:left.text,start:left.start,end:left.end}]).map(x=>({...x})),
                 ...(next.syl || [{text:next.text,start:next.start,end:next.end}]).map(x=>({...x}))];
    const boundary=(left.syl || [left]).length-1;
    parts[boundary].text+=' ';
    left.text=left.text+' '+next.text;
    left.end=next.end;
    left.syl=parts;
    left.sf=[left.sf,next.sf].some(v=>v==='hand' || v==='usdb') ? 'hand' : (left.sf || next.sf || 'auto');
    words.splice(j+1,1);
    line._tokensChanged=true;
    await afterTokenChange();
  } else if (ev.target.closest('.tnl')) {
    if (j < 1) return;
    snapshot();
    /* The line breaks before this word: the head keeps its id - and with it what the
       server knows about it - and the tail becomes a new line, keeping every word's
       timing as it was. The text is cut at the same word when it still matches the
       tokens word for word; otherwise each half is spelled from its own tokens. */
    const line = DATA.lines[i];
    const spans=lineTokenSpans(line);
    const tail = words.splice(j);
    let headText, tailText;
    if (spans.length === words.length+tail.length) {
      const cut=spans[j].from;
      headText=line.text.slice(0,cut).trim();
      tailText=line.text.slice(cut).trim();
    } else { headText=joinWords(words); tailText=joinWords(tail); }
    // The new line opens with a capital, like every other line.
    const up = t => (t || '').replace(/\p{L}/u, c => c.toUpperCase());
    tailText = up(tailText);
    tail[0].text = up(tail[0].text);
    if (tail[0].syl && tail[0].syl.length) tail[0].syl[0].text = up(tail[0].syl[0].text);
    line.text = headText;
    line.end = words[words.length - 1].end;
    delete line._autoSig;
    const fresh = {
      _tmp: 'new-' + Math.random().toString(36).slice(2, 9),
      text: tailText, start: tail[0].start, end: tail[tail.length - 1].end,
      words: tail, conf: line.conf, sus: 0, flag: '',
    };
    DATA.lines.splice(i + 1, 0, fresh);
    // Line numbers shift from here on, so the server's per-line copy is not touched:
    // the authoritative save sends the whole list anyway.
    const keep = selectedLid;
    renderList();
    selectedLid = keep;
    restoreSelection();
    if (selLine >= 0) bounds = [DATA.lines[selLine].start, DATA.lines[selLine].end];
    drawPanel();
    drawMap();
    plStatus.textContent = `строка ${i} разорвана: «${tailText}» теперь строка ${i + 1} — не забудь save to project`;
  } else if (ev.target.closest('.tdel')) {
    snapshot();
    const line=DATA.lines[i], spans=lineTokenSpans(line);
    const span=spans[j];
    if (span) {
      const from=j+1<spans.length ? span.from : (j ? spans[j-1].to : span.from);
      const to=j+1<spans.length ? spans[j+1].from : span.to;
      line.text=(line.text.slice(0,from)+line.text.slice(to)).trim();
    }
    words.splice(j,1);
    line._tokensChanged=true;
    sylOpen=null;
    await afterTokenChange();
  }
}

/* Typing inside a word: these three do bubble, so one listener on the list serves every
   chip and survives the list being re-rendered. */
list.addEventListener('input', ev => {
  const chip=ev.target.closest && ev.target.closest('.w');
  if (!chip || !ev.target.classList.contains('tt')) return;
  const line=DATA.lines[+chip.dataset.line], j=+chip.dataset.j;
  const raw=ev.target.textContent.replace(/\s/gu,' ').trim();
  const base=wordEditSessions.get(ev.target) || {text:line.text,words:cloneWords(line.words)};
  wordEditSessions.set(ev.target,base);
  const source={text:base.text,words:base.words};
  replaceLineToken(source,j,raw);
  line.text=source.text;
  const field=chip.closest('.line').querySelector('.head .txt');
  if (field) field.textContent=line.text;
  // Keep the editable chip intact until blur; then split/remove it atomically.
  line.words[j].text=raw;
});
list.addEventListener('blur', async ev => {
  if (!ev.target.classList || !ev.target.classList.contains('tt')) return;
  ev.target.setAttribute('contenteditable','false');
  const chip=ev.target.closest('.w');
  if (!chip) return;
  const line=DATA.lines[+chip.dataset.line];
  line.words=line.words.flatMap(cutToken);
  line._tokensChanged=true;
  wordEditSessions.delete(ev.target);
  chip.classList.remove('editing');
  await fillNewSyllables(line);
  await afterTokenChange();
},true);

/* Enter commits rather than inserting a line break: a token is one word, and a newline
   inside it reaches the subtitle file as a broken line. */
list.addEventListener('keydown', ev => {
  if (!ev.target.classList || !ev.target.classList.contains('tt')) return;
  if (ev.key === 'Enter') { ev.preventDefault(); ev.target.blur(); }
  if (ev.key === 'Escape') { ev.preventDefault(); renderList(); restoreSelection(); }
});
wave.addEventListener('wheel', e => {
  if (selLine < 0) return;
  e.preventDefault();
  const t = timeAt(e.offsetX);
  const span = view.t1 - view.t0;
  const next = Math.max(0.25, Math.min(DATA.duration || 600, span * (e.deltaY > 0 ? 1.3 : 0.77)));
  const frac = (t - view.t0) / span;
  view.t0 = Math.max(0, t - next * frac);
  view.t1 = view.t0 + next;
  drawPanel();
}, { passive: false });

wave.addEventListener('mousedown', e => {
  if (selLine < 0) return;
  const [t0, t1] = panelSpan();
  const t = t0 + (e.offsetX / wave.clientWidth) * (t1 - t0);
  const times = edgeTimes();
  const i = nearestEdge(t);
  const pxPerSec = wave.clientWidth / (t1 - t0);
  const inEditZone = e.offsetY > wave.clientHeight * editZone();

  if (inEditZone) {
    // Lower half: boundaries only. Missing one does nothing rather than quietly
    // moving the cursor, so a slip cannot be mistaken for an edit.
    // Snapshot on grab, not on release: the state to return to is the one before the
    // boundary started moving.
    if (Math.abs(times[i] - t) * pxPerSec < 12) {
      snapshot(); grab = i;
      if (gran !== 'line') heldSlots = edgeSlots();
      grabTimes = edgeTimes();
    }
    drawPanel();
    return;
  }
  {
    // Placing the cursor is not a request to hear anything: it is usually the first
    // half of "start here, listen from there". Only follow it while already running,
    // where jumping is what a transport is expected to do.
    grab = null;
    dragSel = { from: t, moved: false };
    cursor = t;
    sel0 = sel1 = null;
    if (playing) playFromPoint(t);
  }
  drawPanel();
});
addEventListener('mousemove', e => {
  if (dragSel && selLine >= 0) {
    const t = timeAt(e.offsetX);
    if (Math.abs(t - dragSel.from) > 0.02) {
      dragSel.moved = true;
      sel0 = Math.min(dragSel.from, t);
      sel1 = Math.max(dragSel.from, t);
      drawPanel();
      drawMap();
    }
    return;
  }
  if (grab === null || selLine < 0) return;
  const [t0, t1] = panelSpan();
  const t = t0 + (e.offsetX / wave.clientWidth) * (t1 - t0);
  // Computed from the layout at grab time, so boundaries pushed aside come back to
  // where they were when the handle is dragged back over them.
  const times = (grabTimes || edgeTimes()).slice();
  const last = times.length - 1;
  const MIN = 0.02;

  /* No boundary jams against its neighbour: whichever handle is held, the boundaries it
     passes are carried along, each keeping a sliver of its own so the units stay in
     order and remain grabbable. The two outer handles are the line's own bounds and may
     go anywhere in the panel (extending the line over ground the words already covered);
     an inner handle pushes words and syllables up to the line's edges but never the
     edges themselves - the line's extent is set by its own handles only. */
  if (grab === 0) {
    times[0] = Math.max(t0, Math.min(t, times[last] - MIN * last));
  } else if (grab === last) {
    times[last] = Math.min(t1, Math.max(t, times[0] + MIN * last));
  } else {
    times[grab] = Math.max(times[0] + MIN * grab, Math.min(t, times[last] - MIN * (last - grab)));
  }
  for (let j = grab + 1; j <= last; j++) times[j] = Math.max(times[j], times[grab] + MIN * (j - grab));
  for (let j = grab - 1; j >= 0; j--) times[j] = Math.min(times[j], times[grab] - MIN * (grab - j));
  applyEdges(times);
  drawPanel();
});
addEventListener('mouseup', async () => {
  if (dragSel) {
    const made = dragSel.moved;
    dragSel = null;
    // Making a selection is not the same as asking to hear it: the usual next move
    // is to adjust an edge, and playback starting on its own gets in the way.
    if (made) {
      plStatus.textContent =
        `selection ${sel0.toFixed(2)} … ${sel1.toFixed(2)} (${(sel1 - sel0).toFixed(2)}s) — space plays it`;
      showRange();
    }
    return;
  }
  if (grab === null) return;
  grab = null;
  heldSlots = null; grabTimes = null;
  rebuildLine(selLine);
  await pushWords();
  /* Letting go of a boundary used to start the line playing. Nothing here asks to hear
     anything: setting an edge is usually one of several adjustments in a row, and sound
     starting on its own each time gets in the way. Playback happens only when asked -
     space, the play button, or a click on a word or token. */
});

wave.addEventListener('dblclick', async e => {
  if (selLine < 0 || gran === 'line' || e.offsetY <= wave.clientHeight * editZone()) return;
  heldSlots = null; grab = null; grabTimes = null;
  const [t0, t1] = panelSpan();
  const t = t0 + (e.offsetX / wave.clientWidth) * (t1 - t0);
  const slots = edgeSlots(), times = slots.map(slotTime);
  const k = nearestEdge(t);
  if (Math.abs(times[k] - t) * wave.clientWidth / (t1 - t0) >= 12) return;
  const sl = slots[k];
  const out = times.slice();
  if (sl.prev && sl.next) {
    // the bud goes right, into the next unit, leaving it at least 40% of its length
    const room = sl.next.end - sl.next.start;
    const d = Math.min(0.15, room * 0.6);
    if (d <= PAUSE_MIN) { plStatus.textContent = 'слишком короткий слог/слово справа, паузу не вставить'; return; }
    snapshot();
    out.splice(k + 1, 0, times[k] + d);
    heldSlots = [...slots.slice(0, k), { prev: sl.prev, next: null }, { prev: null, next: sl.next }, ...slots.slice(k + 1)];
    sl.next.gap = true;
    applyEdges(out);
    plStatus.textContent = `пауза ${times[k].toFixed(2)} … ${(times[k] + d).toFixed(2)} — тяните любую из двух границ`;
  } else if (k > 0 && k < slots.length - 1) {
    // an edge of a pause: its partner comes to it and the pause is gone
    const j = sl.prev ? k + 1 : k - 1;
    snapshot();
    const after = sl.prev ? slots[k + 1].next : sl.next;
    DATA.lines[selLine].words.forEach(x => {
      if (x === after || (x.syl && x.syl[0] === after)) { delete x.gap; if (x.syl) delete x.syl[0].gap; }
    });
    delete after.gap;
    out[j] = times[k];
    applyEdges(out);
    plStatus.textContent = 'пауза убрана';
  } else return;
  heldSlots = null;
  rebuildLine(selLine);
  drawPanel();
  await pushWords();
});

async function pushWords() {
  const ln = DATA.lines[selLine];
  if (!ln || ln._tokensChanged || !ln.words.length) return;
  try {
    await fetch('/api/words', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ line: selLine, words: ln.words }),
    });
  } catch (err) { plStatus.textContent = 'could not send edits: ' + err.message; }
}

// Play from wherever the pointer landed and keep going until stopped.
function playFromPoint(t) {
  cursor = Math.max(0, t);
  if (precise && buffer) {
    if (source) { try { source.stop(); } catch (e) {} }
    if (ctx.state === 'suspended') ctx.resume();
    source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(ctx.destination);
    source.playbackRate.value = rate;
    const at = ctx.currentTime + 0.02;
    playAnchor = at; playOffset = cursor;
    source.start(at, cursor);
  } else {
    a.currentTime = cursor;
    a.playbackRate = rate;
    playOffset = cursor;
    a.play();
  }
  stopAt = null;
  playing = true;
  if (!raf) followCursor();
}

// I marks where the line should begin, O where it should end - taken from the cursor,
// or from the playhead while it is running, so bounds can be set by ear.
function playSelection() {
  if (sel0 === null || sel1 === null) return false;
  play(sel0, sel1, document.querySelector(`[data-id="L${selLine}"]`));
  return true;
}

/* ---- the selection typed in by time ----------------------------------------
   The fields mirror a dragged selection and set one when typed into. A selection lives
   in the panel of a line, so the line nearest the stretch is opened to carry it - the
   stretch is usually a gap between lines, and the neighbour is what one wants to see
   around it anyway. The view is centred on the stretch with the same margin a line gets. */
function showRange() {
  document.getElementById('rg0').value = sel0 === null ? '' : sel0.toFixed(2);
  document.getElementById('rg1').value = sel1 === null ? '' : sel1.toFixed(2);
}
function typedRange() {
  const num = id => parseFloat(document.getElementById(id).value.replace(',', '.'));
  let a = num('rg0'), b = num('rg1');
  if (!isFinite(a)) return;
  if (!isFinite(b) || b <= a) b = a + 0.5;
  const dist = l => Math.max(0, l.start - b, a - l.end);
  let near = -1;
  DATA.lines.forEach((l, i) => { if (near < 0 || dist(l) < dist(DATA.lines[near])) near = i; });
  if (near < 0) return;
  if (near !== selLine) selectLine(near);
  sel0 = a; sel1 = b;
  const pad = 1.5;
  view = { t0: Math.max(0, a - pad), t1: b + pad };
  syncScroll();
  drawPanel();
  drawMap();
  showRange();
  plStatus.textContent =
    `selection ${a.toFixed(2)} … ${b.toFixed(2)} (${(b - a).toFixed(2)}s) — space plays it`;
}
['rg0', 'rg1'].forEach(id => document.getElementById(id).addEventListener('keydown', ev => {
  if (ev.key !== 'Enter') return;
  ev.preventDefault();
  typedRange();
  ev.target.blur();   // so space plays the selection instead of typing into the field
}));

function setBound(which) {
  const t = positionNow();
  const ln = DATA.lines[selLine];
  if (which === 0) bounds[0] = Math.min(t, bounds[1] - 0.05);
  else bounds[1] = Math.max(t, bounds[0] + 0.05);
  plStatus.textContent = `bounds ${bounds[0].toFixed(2)} … ${bounds[1].toFixed(2)} — re-align to apply`;
  drawPanel();
}

document.getElementById('pl-snap').onclick = async () => {
  if (selLine < 0) return;
  plStatus.textContent = 'snapping…';
  try {
    const res = await fetch('/api/snap', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ times: edgeTimes(), radius: 0.12 }),
    });
    const out = await res.json();
    if (out.error) throw new Error(out.error);
    applyEdges(out.times);
    rebuildLine(selLine);
    drawPanel();
    await pushWords();
    plStatus.textContent = 'edges pulled onto the quiet points';
  } catch (err) {
    plStatus.textContent = 'failed: ' + err.message;
  }
};

function selectLine(i) {
  selLine = i;
  const ln = DATA.lines[i];
  bounds = [ln.start, ln.end];
  sel0 = sel1 = null;
  drawMap();
  resetView();
  panel.classList.add('on');
  document.getElementById('pl-title').textContent = `line ${i}: ${ln.text}`;
  plStatus.textContent = '';
  panelFit();
}
document.getElementById('pl-undo').onclick = () => undo();
document.getElementById('pl-cursor').onclick = toggleClock;
document.getElementById('pl-redo').onclick = () => redo();
document.getElementById('pl-realign').onclick = async () => {
  if (selLine < 0) return;
  plStatus.textContent = 'aligning…';
  try {
    const res = await fetch('/api/realign', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ line: selLine, start: bounds[0], end: bounds[1], segment: DATA.lines[selLine] }),
    });
    const out = await res.json();
    if (out.error) throw new Error(out.error);
    const ln = DATA.lines[selLine];
    out.words.forEach((w, j) => {
      if (!ln.words[j]) return;
      ln.words[j].start = w.start; ln.words[j].end = w.end;
      ln.words[j].syl = w.syl; ln.words[j].sf = w.sf;
    });
    ln.start = out.words[0].start; ln.end = out.words[out.words.length - 1].end;
    closeGaps(ln);
    await pushWords();
    if (out.window) bounds = out.window.slice();
    rebuildLine(selLine);
    drawPanel();
    plStatus.textContent = out.window
      ? `done in ${out.window[0].toFixed(2)}…${out.window[1].toFixed(2)} — listen through the words`
      : 'done — listen through the words';
  } catch (err) {
    plStatus.textContent = 'failed: ' + err.message;
  }
};
document.getElementById('pl-save').onclick = async () => {
  plStatus.textContent = 'saving…';
  try {
    await Promise.all(keep.map(fillNewSyllables));
    const res = await fetch('/api/save', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ segments: DATA.lines }),
    });
    const out = await res.json();
    plStatus.textContent = out.error ? ('failed: ' + out.error)
      : `saved, previous kept as ${out.backup}`;
  } catch (err) {
    plStatus.textContent = 'failed: ' + err.message;
  }
};

function rebuildLine(i) {
  const box = document.querySelectorAll('.line')[i];
  const ln = DATA.lines[i];
  const head = box.querySelector('.head');
  head.dataset.from = ln.start; head.dataset.to = ln.end;
  head.querySelector('.t').firstChild.textContent =
    `${ft(ln.start)} – ${ft(ln.end)} `;
  box.querySelectorAll('.w').forEach((el, j) => {
    const w = ln.words[j];
    if (!w) return;
    el.dataset.from = w.start; el.dataset.to = w.end;
    el.querySelector('small').textContent = `${ft(w.start)} (${(w.end - w.start).toFixed(2)})`;
  });
  if (sylOpen && sylOpen.i === i) renderSylbar();
}

/* ---- the syllables of one word, opened under its line ---------------------- */
/* In syllable mode a click on a word opens a strip of its syllables beneath the line:
   each plays on its own, the panel zooms onto the word so its syllable handles are wide
   enough to grab, and the numbers follow the handles. Clicking the word again, or
   leaving syllable mode, closes it. */
const SYL_SPAN = 3;              // seconds shown when a word's syllables open
var sylOpen = null;              // {i, j}: line and word whose syllables are open
function renderSylbar() {
  document.querySelectorAll('.sylbar').forEach(el => { el.classList.remove('on'); el.innerHTML = ''; });
  document.querySelectorAll('.w.sylopen').forEach(el => el.classList.remove('sylopen'));
  if (!sylOpen) return;
  const box = document.querySelectorAll('.line')[sylOpen.i];
  const w = DATA.lines[sylOpen.i] && DATA.lines[sylOpen.i].words[sylOpen.j];
  if (!box || !w) { sylOpen = null; return; }
  const sb = box.querySelector('.sylbar');
  const chip = box.querySelectorAll('.w')[sylOpen.j];
  if (chip) chip.classList.add('sylopen');
  sb.classList.add('on');
  // A single syllable has nothing to split: the strip stays shut rather than opening
  // only to say so. Reached when a re-align leaves an open word with one syllable.
  if (!validSyl(w)) {
    sb.classList.remove('on');
    if (chip) chip.classList.remove('sylopen');
    sylOpen = null;
    return;
  }
  sb.innerHTML = '';
  const row = document.createElement('span');
  row.className = 'row';
  w.syl.forEach((x, k) => {
    const el = document.createElement('span');
    el.className = 's';
    el.dataset.id = `S${sylOpen.i}.${sylOpen.j}.${k}`;
    el.dataset.from=x.start; el.dataset.to=x.end;
    el.innerHTML = `<span class="stt" contenteditable="false" title="двойной щелчок — править текст слога">${esc(x.text)}</span><small>${ft(x.start)} (${(x.end - x.start).toFixed(2)})</small>`
      + (k ? `<button class="sdel" title="убрать слог: буквы и время уйдут слогу слева">&times;</button>` : '');
    el.onclick = e => {
      e.stopPropagation();
      if (e.target.closest('[contenteditable="true"]')) return;
      if (e.target.closest('.sdel')) delSyl(w, k); else play(x.start, x.end, el);
    };
    el.ondblclick = e => {
      const field=e.target.closest('.stt');
      if (!field) return;
      e.stopPropagation(); stopAll(); snapshot();
      field.contentEditable='true'; field.focus();
      const range=document.createRange(); range.selectNodeContents(field);
      const sel=getSelection(); sel.removeAllRanges(); sel.addRange(range);
    };
    el.querySelector('.stt').addEventListener('keydown', e => {
      if (e.key==='Enter') { e.preventDefault(); e.target.blur(); }
    });
    el.querySelector('.stt').addEventListener('blur', async e => {
      if (e.target.contentEditable!=='true') return;
      e.target.contentEditable='false';
      const line=DATA.lines[sylOpen.i], j=sylOpen.j;
      x.text=e.target.textContent.replace(/\s/gu,' ');
      const text=w.syl.map(s=>s.text).join('');
      replaceLineToken(line,j,text);
      w.text=text; w.sf='hand';
      line.words=line.words.flatMap(cutToken);
      line._tokensChanged=true;
      if (line.words[j] && line.words[j].syl && line.words[j].syl.length>1) {
        sylOpen={i:sylOpen.i,j};
      } else sylOpen=null;
      current=null;
      await afterTokenChange();
    });
    paint(el);
    row.appendChild(el);
  });
  sb.appendChild(row);
  centreSyl(sb, row, chip);
  updateCursorHighlights();
}
/* Removing a syllable is a split taken back: its letters and its time join the syllable
   on its left, so the word still spells itself and nothing is left untimed. The first
   syllable has no left neighbour and no button. Down to one syllable the word simply
   has none - it highlights whole, and the strip closes. */
async function delSyl(w, k) {
  if (!k || !validSyl(w)) return;
  snapshot();
  const [gone] = w.syl.splice(k, 1), left = w.syl[k - 1];
  left.text += gone.text;
  left.end = gone.end;
  if (w.syl.length < 2) { delete w.syl; delete w.sf; }
  else w.sf = 'hand';
  rebuildLine(sylOpen.i);
  renderSylbar();
  drawPanel();
  await pushWords();
  plStatus.textContent = `слог «${gone.text}» присоединён к «${left.text.slice(0, -gone.text.length)}»`;
}
// The syllables sit under their own word: the strip's centre on the word's centre,
// pushed back inside the line where the word is near an edge.
function centreSyl(sb, row, chip) {
  if (!chip) return;
  row.style.left = '0px';
  const b = sb.getBoundingClientRect(), r = row.getBoundingClientRect(), c = chip.getBoundingClientRect();
  const want = (c.left + c.width / 2) - r.width / 2 - r.left;
  const max = b.right - 10 - r.right;
  row.style.left = Math.max(0, Math.min(want, max)) + 'px';
}
window.addEventListener('resize', () => {
  const row = document.querySelector('.sylbar.on .row');
  if (row && sylOpen) centreSyl(row.parentElement, row,
    document.querySelectorAll('.line')[sylOpen.i].querySelectorAll('.w')[sylOpen.j]);
});
function openSyl(i, j) {
  if (sylOpen && sylOpen.i === i && sylOpen.j === j) { sylOpen = null; renderSylbar(); return; }
  // One syllable: the click just plays the word; no strip, no zoom onto it.
  if (!validSyl(DATA.lines[i].words[j])) {
    if (sylOpen) { sylOpen = null; renderSylbar(); drawPanel(); }
    return;
  }
  sylOpen = { i, j };
  if (selLine !== i) selectLine(i);
  const w = DATA.lines[i].words[j];
  // Not a tight crop onto the word: a short word blown up to the whole panel lost its
  // neighbours and felt like a jump. At least SYL_SPAN seconds, centred on the word.
  const mid = (w.start + w.end) / 2, half = Math.max(SYL_SPAN, w.end - w.start + 1.2) / 2;
  view = { t0: Math.max(0, mid - half), t1: Math.max(0, mid - half) + 2 * half };
  renderSylbar();
  drawPanel();
}

/* The row's own handler already selects, places the cursor and honours the buttons
   inside it. A second unconditional binding here re-selected the row whose button was
   pressed, which is what made the panel drift after an insertion. */

/* ---- whole-track map ------------------------------------------------------ */
const mapEl = document.getElementById('map'), mctx = mapEl.getContext('2d');
const mapLabel = document.getElementById('map-label');
const GAP_MIN = 0.6;          // shorter holes are breaths between lines, not lacunae

function mapFit() {
  const r = mapEl.getBoundingClientRect();
  mapEl.width = Math.max(1, Math.floor(r.width * devicePixelRatio));
  mapEl.height = Math.floor(52 * devicePixelRatio);
  drawMap();
}

function coveredSpans() {
  const spans = DATA.lines.map(l => [l.start, l.end]).sort((a, b) => a[0] - b[0]);
  const out = [];
  for (const [s0, s1] of spans) {
    if (out.length && s0 <= out[out.length - 1][1] + 0.01) {
      out[out.length - 1][1] = Math.max(out[out.length - 1][1], s1);
    } else out.push([s0, s1]);
  }
  return out;
}

/* A hole only matters where something is actually being sung, so the vocal envelope
   decides: quiet gaps are the arrangement, loud ones are missing text. */
function lacunae() {
  const dur = DATA.duration || 0, pps = DATA.pps || 1, peaks = DATA.peaks || [];
  const cut = DATA.cutoff || 0;
  const covered = coveredSpans();
  const holes = [];
  let cursor = 0;
  for (const [s0, s1] of covered.concat([[dur, dur]])) {
    if (s0 > cursor + GAP_MIN) holes.push([cursor, s0]);
    cursor = Math.max(cursor, s1);
  }
  return holes.filter(([h0, h1]) => {
    let loud = 0, n = 0;
    for (let i = Math.floor(h0 * pps); i < Math.ceil(h1 * pps) && i < peaks.length; i++) {
      n++; if (peaks[i] > cut) loud++;
    }
    return n > 0 && loud / n > 0.25;
  });
}

let mapHoles = [];
var mapReady = true;
function drawMap() {
  updateCursorHighlights();
  const W = mapEl.width, H = mapEl.height, dur = DATA.duration || 1;
  const x = t => (t / dur) * W;
  mctx.fillStyle = '#141416'; mctx.fillRect(0, 0, W, H);

  const waveH = H * 0.52, mid = waveH * 0.5;
  const peaks = DATA.peaks || [], pps = DATA.pps || 1;
  mctx.strokeStyle = '#4a4a52'; mctx.beginPath();
  for (let px = 0; px < W; px++) {
    const t0 = (px / W) * dur, t1 = ((px + 1) / W) * dur;
    let top = 0;
    for (let i = Math.floor(t0 * pps); i <= Math.ceil(t1 * pps) && i < peaks.length; i++) {
      top = Math.max(top, peaks[i]);
    }
    const h = top * mid;
    mctx.moveTo(px + 0.5, mid - h); mctx.lineTo(px + 0.5, mid + h);
  }
  mctx.stroke();

  const barTop = waveH + H * 0.10, barH = H * 0.28;
  mctx.fillStyle = '#233040'; mctx.fillRect(0, barTop, W, barH);
  mctx.fillStyle = '#4479ad';
  for (const [s0, s1] of coveredSpans()) {
    mctx.fillRect(x(s0), barTop, Math.max(1, x(s1) - x(s0)), barH);
  }
  mctx.fillStyle = 'rgba(232,160,88,0.55)';
  for (const [o0, o1] of overlapSpans(0, dur)) {
    mctx.fillRect(x(o0), barTop, Math.max(1, x(o1) - x(o0)), barH);
  }
  mapHoles = lacunae();
  mctx.fillStyle = '#c8952a';
  for (const [h0, h1] of mapHoles) {
    mctx.fillRect(x(h0), barTop - H * 0.06, Math.max(2, x(h1) - x(h0)), barH + H * 0.12);
  }

  if (workRegion) {
    mctx.fillStyle = 'rgba(122,162,208,0.16)';
    mctx.fillRect(x(workRegion.t0), 0, x(workRegion.t1) - x(workRegion.t0), H);
    mctx.strokeStyle = '#7aa2d0'; mctx.lineWidth = 2 * devicePixelRatio;
    mctx.strokeRect(x(workRegion.t0), 1, x(workRegion.t1) - x(workRegion.t0), H - 2);
  }
  /* What is on screen in the panel: everything else is dimmed and the span gets a bright
     frame, so where the panel sits in the track reads at a glance. A hairline outline was
     there before and went unnoticed. */
  if (typeof view !== 'undefined' && view) {
    const v0 = x(view.t0), vw = Math.max(4 * devicePixelRatio, x(view.t1) - x(view.t0));
    mctx.fillStyle = 'rgba(0,0,0,0.5)';
    mctx.fillRect(0, 0, v0, H);
    mctx.fillRect(v0 + vw, 0, W - v0 - vw, H);
    mctx.strokeStyle = '#f4f4f6'; mctx.lineWidth = 2 * devicePixelRatio;
    mctx.strokeRect(v0, devicePixelRatio, vw, H - 2 * devicePixelRatio);
  }
  /* The selection dragged on the waveform belongs on the map too: the panel shows a few
     seconds, so without this there is nothing to say where in the track that patch sits. */
  if (typeof sel0 !== 'undefined' && sel0 !== null && sel1 !== null) {
    const a0 = Math.min(sel0, sel1), a1 = Math.max(sel0, sel1);
    mctx.fillStyle = 'rgba(140,190,240,0.30)';
    mctx.fillRect(x(a0), 0, Math.max(2, x(a1) - x(a0)), H);
    mctx.strokeStyle = '#8cbef0'; mctx.lineWidth = devicePixelRatio;
    mctx.beginPath();
    mctx.moveTo(x(a0), 0); mctx.lineTo(x(a0), H);
    mctx.moveTo(x(a1), 0); mctx.lineTo(x(a1), H);
    mctx.stroke();
  }
  const t = positionNow();
  mctx.strokeStyle = '#d05a5a'; mctx.lineWidth = devicePixelRatio;
  mctx.beginPath(); mctx.moveTo(x(t), 0); mctx.lineTo(x(t), H); mctx.stroke();

  const fmt = v => v.toFixed(2) + 's';
  mapLabel.innerHTML = workRegion
    ? `region ${fmt(workRegion.t0)} – ${fmt(workRegion.t1)} · holes in it <b>${
        mapHoles.filter(h => h[1] > workRegion.t0 && h[0] < workRegion.t1).length}</b>`
    : `whole track · holes with vocal and no line: <b>${mapHoles.length}</b>`;
}

function mapTime(ev) {
  const r = mapEl.getBoundingClientRect();
  const frac = Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width));
  return frac * (DATA.duration || 1);
}

let mapDrag = null;
mapEl.addEventListener('pointerdown', ev => {
  mapDrag = { from: mapTime(ev), x0: ev.clientX };
  mapEl.setPointerCapture(ev.pointerId);
});
mapEl.addEventListener('pointermove', ev => {
  if (!mapDrag) return;
  const to = mapTime(ev);
  workRegion = { t0: Math.min(mapDrag.from, to), t1: Math.max(mapDrag.from, to) };
  drawMap();
});
mapEl.addEventListener('pointerup', ev => {
  if (!mapDrag) return;
  const moved = Math.abs(ev.clientX - mapDrag.x0);
  mapDrag = null;
  /* A click is not a region: too small a drag means the cursor was being placed, and
     leaving a sliver of a region behind would hide almost every line. */
  if (moved < 4) {
    workRegion=null;
    const at=mapTime(ev);
    if(playing) playFromPoint(at); else cursor=at;
    drawPanel();
  }
  applyRegion();
});
document.getElementById('map-clear').onclick = () => { workRegion = null; applyRegion(); };

function applyRegion() {
  applyFilter();
  if (workRegion && typeof view !== 'undefined' && view) {
    view = { t0: workRegion.t0, t1: workRegion.t1 };
    if (typeof drawPanel === 'function') drawPanel();
  }
  drawMap();
}

a.addEventListener('timeupdate', drawMap);
addEventListener('resize', mapFit);
/* Measuring once on script end caught the canvas at a couple of pixels wide - the
   wrapper had not been laid out yet - and the map was drawn into that sliver. Watching
   the element means the size is taken whenever it is actually known. */
new ResizeObserver(() => {
  const w = Math.max(1, Math.floor(mapEl.getBoundingClientRect().width * devicePixelRatio));
  if (w !== mapEl.width) mapFit();
}).observe(mapEl);
addEventListener('load', mapFit);
/* The observer is not enough on its own: a window that has not been painted yet never
   reports a resize, and the map stays two pixels wide - which looks like the feature is
   missing rather than like a sizing bug. Measuring again on the next frame and once more
   shortly after costs nothing and removes the case entirely. */
requestAnimationFrame(mapFit);
setTimeout(mapFit, 400);
mapFit();


/* ---- deleting a line ------------------------------------------------------ */
/* Marked here and removed from the list that gets saved, rather than deleted from the
   file behind the page: nothing leaves the track until Save is pressed, so a misclick
   costs a click to undo. */
var removed = new Set();

function refreshDeleted() {
  if (!removed) return;
  document.querySelectorAll('.line').forEach(box => {
    const id = box.querySelector('.head').dataset.lid;
    box.classList.toggle('gone', removed.has(id));
  });
  const el = document.getElementById('n-gone');
  if (el) el.textContent = removed.size;
  updateCursorHighlights();
}

document.addEventListener('click', ev => {
  const button = ev.target.closest('.del');
  if (!button) return;
  ev.stopPropagation();
  const head = button.closest('.head');
  const id = head.dataset.lid;
  if (removed.has(id)) removed.delete(id); else removed.add(id);
  refreshDeleted();
});

/* Save sends only the lines that survive, and the server rebuilds the track from that
   list, so a deleted line really goes. */
const _origSave = document.getElementById('pl-save').onclick;
document.getElementById('pl-save').onclick = async () => {
  const keep = DATA.lines.filter(l => !removed.has(l.id || l._tmp));
  const status = document.getElementById('pl-status');
  status.textContent = 'saving…';
  try {
    await Promise.all(keep.map(fillNewSyllables));
    const res = await fetch('/api/save', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ segments: keep, authoritative: true }),
    });
    const out = await res.json();
    status.textContent = out.error
      ? 'error: ' + out.error
      : `saved (${keep.length} lines, ${removed.size} removed) · backup ${out.backup}`;
  } catch (e) {
    status.textContent = 'error: ' + e.message;
  }
};


document.getElementById('pl-complete').onclick = async () => {
  const button = document.getElementById('pl-complete');
  const status = document.getElementById('pl-complete-status');
  button.disabled = true;
  status.textContent = 'Сохраняю правки и завершаю проверку…';
  try {
    const keep = DATA.lines.filter(l => !removed.has(l.id || l._tmp));
    await Promise.all(keep.map(fillNewSyllables));
    const response = await fetch('/api/complete', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ track: DATA.track, segments: keep }),
    });
    const out = await response.json();
    if (!response.ok || out.error) throw new Error(out.error || response.statusText);
    status.textContent = 'Проверка завершена · 100%';
  } catch (e) {
    status.textContent = 'Ошибка: ' + e.message;
  } finally { button.disabled = false; }
};

/* ---- automatic text / word synchronization ------------------------------- */
const lineEditSessions = new WeakMap();
const wordEditSessions = new WeakMap();
const lineBeforeInputs = new WeakMap();
const cloneWords = words => JSON.parse(JSON.stringify(words));
list.addEventListener('focusin', ev => {
  const token=ev.target.closest && ev.target.closest('.tt');
  if (token) {
    const chip=token.closest('.w'), line=DATA.lines[+chip.dataset.line];
    wordEditSessions.set(token,{text:line.text,words:cloneWords(line.words)});
  }
  const field = ev.target.closest && ev.target.closest('.txt');
  if (!field || lineEditSessions.has(field)) return;
  const id = field.closest('.head').dataset.lid;
  const line = DATA.lines.find(l => (l.id || l._tmp) === id);
  if (!line) return;
  snapshot();
  lineEditSessions.set(field, { ...line, words: cloneWords(line.words) });
});
list.addEventListener('beforeinput', ev => {
  const field=ev.target.closest && ev.target.closest('.txt');
  if (!field) return;
  const id=field.closest('.head').dataset.lid;
  const line=DATA.lines.find(l=>(l.id || l._tmp)===id);
  const ranges=ev.getTargetRanges && ev.getTargetRanges();
  if (!line || !ranges || !ranges.length) return;
  const r=ranges[0], prefix=document.createRange();
  prefix.selectNodeContents(field); prefix.setEnd(r.startContainer,r.startOffset);
  const from=prefix.toString().length;
  prefix.setEnd(r.endContainer,r.endOffset);
  lineBeforeInputs.set(field,{base:{...line,text:field.textContent,words:cloneWords(line.words)},
    edit:{from,to:prefix.toString().length}});
});
list.addEventListener('input', ev => {
  const field = ev.target.closest && ev.target.closest('.txt');
  if (!field) return;
  const id = field.closest('.head').dataset.lid;
  const i = DATA.lines.findIndex(l => (l.id || l._tmp) === id);
  if (i < 0) return;
  const line = DATA.lines[i];
  const pending=lineBeforeInputs.get(field);
  const base = (pending && pending.base) || lineEditSessions.get(field) || { ...line, words: cloneWords(line.words) };
  line.text = field.textContent.replace(/\s/gu,' ');
  line.words = syncTextWords(base, line.text, pending && pending.edit);
  lineBeforeInputs.delete(field);
  line._tokensChanged = true;
  updateLineBounds(line);
  if (current && current.closest('.line') === field.closest('.line')) current = null;
  sylOpen = null;
  field.closest('.line').classList.remove('tokens-differ');
  renderWordChips(field.closest('.line'), line, i);
  rebuildLine(i);
  renderSylbar();
  drawMap();
  if (selLine === i) { bounds = [line.start, line.end]; drawPanel(); }
});
function updateLineBounds(line) {
  if (line.words.length) {
    line.start=line.words[0].start;
    line.end=line.words[line.words.length-1].end;
  }
}
function replaceLineToken(line,j,text) {
  const spans=lineTokenSpans(line), span=spans[j];
  if (!span) { line.text=joinWords(line.words.slice(0,j))+' '+text; return; }
  const raw=line.text.slice(span.from,span.to);
  const prefix=raw.match(/^[^\p{L}\p{M}\p{N}\u0027\u2018\u2019\u02BC\uFF07]*/u)[0];
  const suffix=raw.match(/[^\p{L}\p{M}\p{N}\u0027\u2018\u2019\u02BC\uFF07]*$/u)[0];
  line.text=line.text.slice(0,span.from)+prefix+text+suffix+line.text.slice(span.to);
}
async function fillNewSyllables(line) {
  const pending=line.words.filter(w=>!w.syl || !w.syl.length);
  if (!pending.length) return;
  const signature=JSON.stringify(line.words.map(w=>[w.text,w.start,w.end]));
  try {
    const response=await fetch('/api/syllables', {method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({words:pending})});
    if (!response.ok) return;
    const out=await response.json();
    if (!Array.isArray(out.words) || signature!==JSON.stringify(line.words.map(w=>[w.text,w.start,w.end]))) return;
    pending.forEach((w,i)=>{ if(out.words[i] && out.words[i].syl) {w.syl=out.words[i].syl; w.sf='auto';} });
    if (sylOpen) renderSylbar();
  } catch(e) {}
}
function cleanToken(text) {
  return (text || '').replace(/[^\p{L}\p{M}\p{N}\u0027\u2018\u2019\u02BC\uFF07\s]/gu, '').replace(/\s/gu,' ');
}
function tokenSpans(text, splitSpaces=false) {
  const out=[];
  // Whitespace is an ordinary token character. Only the row button opts in to
  // space delimiters; all implicit normalization keeps manual grouping intact.
  const pattern=splitSpaces ? /[^\s\-\u2010-\u2015\u2212]+/gu : /[^\-\u2010-\u2015\u2212]+/gu;
  for(const match of text.matchAll(pattern)) {
    const leading=match[0].length-match[0].trimStart().length;
    const raw=match[0].trim();
    const token=cleanToken(raw).trim();
    if(wordMatchKey(token)) out.push({text:token,from:match.index+leading,to:match.index+leading+raw.length});
  }
  return out;
}
function splitWords(text, splitSpaces=false) { return tokenSpans(text,splitSpaces).map(p=>p.text); }
function wordMatchKey(text) {
  return cleanToken(text).replace(/[\u0027\u2018\u2019\u02BC\uFF07]/gu,'').replace(/\s+/gu,' ').trim().toLocaleLowerCase();
}
function lineTokenSpans(line) {
  const text=line.text || '', starts=[],ends=[]; let normalized='',rawIndex=0;
  for(const c of text) {
    if(/\s/u.test(c)) {
      if(!normalized.endsWith(' ')) { normalized+=' ';starts.push(rawIndex);ends.push(rawIndex+c.length); }
      else ends[ends.length-1]=rawIndex+c.length;
    } else {
      const key=wordMatchKey(c);
      for(let k=0;k<key.length;k++) { normalized+=key[k];starts.push(rawIndex);ends.push(rawIndex+c.length); }
    }
    rawIndex+=c.length;
  }
  const spans=[];let offset=0;
  for(const word of line.words) {
    const key=wordMatchKey(word.text),at=normalized.indexOf(key,offset);
    if(!key || at<0) return [];
    let from=starts[at],to=ends[at+key.length-1];
    const floor=spans.length ? spans[spans.length-1].to : 0;
    while(from>floor && !/[\s\-\u2010-\u2015\u2212]/u.test(text[from-1]) && !wordMatchKey(text[from-1])) from--;
    while(to<text.length && !/[\s\-\u2010-\u2015\u2212]/u.test(text[to]) && !wordMatchKey(text[to])) to++;
    spans.push({from,to,text:cleanToken(text.slice(from,to)).trim()});
    offset=at+key.length;
  }
  return spans;
}
function spellWord(word,text) {
  if(word.text===text) return;
  if(word.syl && wordMatchKey(word.text)===wordMatchKey(text)) {
    const chars=Array.from(text); let offset=0;
    word.syl.forEach((s,i)=>{
      const count=Array.from(s.text).filter(c=>!/[\u0027\u2018\u2019\u02BC\uFF07]/u.test(c)).length;
      const start=offset; let letters=0;
      if(i===word.syl.length-1) offset=chars.length;
      else while(offset<chars.length && letters<count) {
        if(!/[\u0027\u2018\u2019\u02BC\uFF07]/u.test(chars[offset])) letters++;
        offset++;
      }
      s.text=chars.slice(start,offset).join('');
    });
  }
  word.text=text;
}
function restoreApostrophes(line) {
  const spans=lineTokenSpans(line);
  if(spans.length===line.words.length && spans.every((p,i)=>wordMatchKey(p.text)===wordMatchKey(line.words[i].text)))
    line.words.forEach((w,i)=>spellWord(w,spans[i].text));
}
function syncTextWords(base,text,edit=null) {
  const old=cloneWords(base.words).flatMap(cutToken);
  if(!old.length) return shareSpan(base,splitWords(text));
  const source={...base,words:old},spans=lineTokenSpans(source),before=base.text || '';
  if(spans.length!==old.length) return shareSpan(base,splitWords(text));
  if(!edit) {
    let from=0,to=before.length,end=text.length;
    while(from<to && from<end && before[from]===text[from]) from++;
    while(to>from && end>from && before[to-1]===text[end-1]) {to--;end--;}
    edit={from,to};
  }
  // Keep the ownership of original characters. Inserted text belongs to the token
  // at the edit position, even when it contains spaces; deletion removes only the
  // affected characters/tokens. This also distinguishes identical repeated words.
  const owners=new Array(before.length).fill(-1);
  spans.forEach((span,i)=>{
    const start=i ? span.from : 0,end=i+1<spans.length ? spans[i+1].from : before.length;
    for(let k=start;k<end;k++) owners[k]=i;
  });
  const inserted=Math.max(0,text.length-before.length+edit.to-edit.from);
  const owner=owners[Math.min(edit.from,Math.max(0,owners.length-1))] ?? 0;
  const nextOwners=[...owners.slice(0,edit.from),...new Array(inserted).fill(Math.max(0,owner)),...owners.slice(edit.to)];
  const chunks=old.map(()=> '');
  for(let k=0;k<text.length;k++) if(nextOwners[k]>=0) chunks[nextOwners[k]]+=text[k];
  const out=[];
  old.forEach((word,i)=>{
    const raw=chunks[i].trim(),parts=tokenSpans(raw);
    if(!parts.length) return;
    if(parts.length===1 && wordMatchKey(word.text)===wordMatchKey(parts[0].text)) {
      spellWord(word,parts[0].text);out.push(word);
    } else {
      if(word.text!==raw) {delete word.syl;delete word.sf;}
      word.text=raw;out.push(...cutToken(word));
    }
  });
  return out;
}

/* A token holding several words comes apart where splitWords says. Time follows the
   letters, or the measured syllables when the word has them, and each syllable goes to
   the piece it belongs to; one the cut lands inside is shared by its letters. The first
   piece stays the same word object, so it keeps its id. */
function cutToken(w, options={}) {
  if (!w.id && !w._editKey) w._editKey='word-'+Math.random().toString(36).slice(2);
  const text = w.text || '', parts = tokenSpans(text,!!options.spaces);
  if (!parts.length) return [];
  const syl = w.syl && w.syl.map(s => s.text).join('') === text ? w.syl : null;
  const timeAt = c => {
    if (!syl) return w.start + (w.end-w.start)*c/Math.max(1,text.length);
    let off=0;
    for (const s of syl) {
      if (c<off+s.text.length) return s.start+(s.end-s.start)*(c-off)/s.text.length;
      off+=s.text.length;
    }
    return w.end;
  };
  return parts.map((p,k) => {
    const piece = { ...w, text:p.text,
      start:k ? timeAt(p.from) : w.start,
      end:k+1<parts.length ? timeAt(parts[k+1].from) : w.end };
    if (k) { delete piece.id; piece._editKey=(w.id || w._editKey)+'-part-'+k; }
    const cut=[]; let offset=0;
    for (const s of syl || []) {
      const lo=Math.max(p.from,offset), hi=Math.min(p.to,offset+s.text.length);
      if (lo<hi) {
        const clean=cleanToken(text.slice(lo,hi));
        if (clean) cut.push({...s,text:clean,start:timeAt(lo),end:hi===offset+s.text.length ? s.end : timeAt(hi)});
      }
      offset+=s.text.length;
    }
    if (cut.length && cut.map(s=>s.text).join('')===piece.text) {
      cut[0].start=piece.start; cut[cut.length-1].end=piece.end;
      piece.syl=cut;
    } else { delete piece.syl; delete piece.sf; }
    return piece;
  });
}
function joinWords(words) {
  // A dash standing on its own between spaces is punctuation, not half a compound.
  let out = '', prev = '';
  words.forEach(w => {
    const t = (w.text || '').trim();
    if (!t) return;
    out += (!out || (prev.endsWith('-') && prev !== '-') ? '' : ' ') + t;
    prev = t;
  });
  return out;
}
function wordsSig(line) {
  return JSON.stringify(line.words.map(w => [w.text, w.start, w.end]));
}
/* The line's span is shared by the letters in each word, the way split_hyphens.py
   guesses; a brand-new line has no span yet, so every word starts where it was parked. */
function shareSpan(line, words) {
  if (!words.length) return [];
  const total = words.reduce((n, w) => n + Math.max(1, w.length), 0);
  const span = line.end - line.start;
  let t = line.start;
  return words.map(w => {
    const end = t + span * Math.max(1, w.length) / total;
    const out = { text: w, start: t, end: end, s: { sus: 0, conf: 0, voiced: 1, pace: 1 } };
    t = end;
    return out;
  });
}

/* Commit redraws after the field loses focus; typing itself only redraws chips. */
list.addEventListener('focusout', async ev => {
  const field=ev.target.closest && ev.target.closest('.txt');
  if (!field) return;
  lineEditSessions.delete(field);
  const id=field.closest('.head').dataset.lid;
  const line=DATA.lines.find(l=>(l.id || l._tmp)===id);
  if (line) await fillNewSyllables(line);
});

list.addEventListener('keydown', ev => {
  if (!ev.target.closest('.txt')) return;
  ev.stopPropagation();                       // let space be a space while typing
  if (ev.key === 'Enter') { ev.preventDefault(); ev.target.blur(); }
});

list.addEventListener('click', async ev=>{
  const button=ev.target.closest('.splitwords');
  if(!button) return;
  ev.stopPropagation();
  const id=button.closest('.head').dataset.lid;
  const line=DATA.lines.find(l=>(l.id || l._tmp)===id);
  if(!line) return;
  snapshot();
  line.words=line.words.flatMap(word=>cutToken(word,{spaces:true}));
  if(!line.words.length) line.words=shareSpan(line,splitWords(line.text || '',true));
  line._tokensChanged=true;
  sylOpen=null;current=null;
  await fillNewSyllables(line);
  await afterTokenChange();
  drawMap();
});

/* A new line arrives with no span at all: it is parked at the end of the line it
   follows, and given its place by ear like the other placeholders. */
list.addEventListener('click', ev => {
  const button = ev.target.closest('.addln');
  if (!button) return;
  ev.stopPropagation();
  const id = button.closest('.head').dataset.lid;
  const i = DATA.lines.findIndex(l => (l.id || l._tmp) === id);
  if (i < 0) return;
  snapshot();
  const at = DATA.lines[i].end;
  DATA.lines.splice(i + 1, 0, {
    _tmp: 'new-' + Math.random().toString(36).slice(2, 9),
    text: '', start: at, end: at,
    words: [],
    conf: 0, sus: 0, flag: '',
  });
  const keepLid = selectedLid;
  renderList();
  selectedLid = keepLid;
  restoreSelection();
  const fresh = list.querySelectorAll('.txt')[i + 1];
  if (fresh) { fresh.focus(); document.execCommand('selectAll', false, null); }
});


/* ---- the selection follows the line, not its number ----------------------- */
var selectedLid = null;

function restoreSelection() {
  if (!selectedLid || typeof DATA === 'undefined') return;
  const i = DATA.lines.findIndex(l => (l.id || l._tmp) === selectedLid);
  const box = document.getElementById('panel');
  if (i < 0) {
    /* The selected line has been removed: close the panel rather than leave it aimed
       at whatever took its index. */
    selLine = -1;
    selectedLid = null;
    if (box) box.classList.remove('on');
    return;
  }
  selLine = i;
  const title = document.getElementById('pl-title');
  if (title) title.textContent = `line ${i}: ${DATA.lines[i].text}`;
  const head = document.querySelector(`[data-lid="${selectedLid}"]`);
  if (head) head.closest('.line').classList.add('open');
  if (typeof drawPanel === 'function' && selLine >= 0 && typeof bounds !== 'undefined'
      && bounds) drawPanel();
}

/* Wrapping rather than editing the original, so the note about what selection means
   stays in one place. */
const _selectLine = selectLine;
selectLine = function (i) {
  _selectLine(i);
  const line = DATA.lines[i];
  selectedLid = line ? (line.id || line._tmp) : null;
  /* `current` outlives playback on purpose, so a word can be marked right after it was
     heard. But it was never cleared on selection, so after auditioning something in one
     line and then clicking another, the digit keys still went to the old element - the
     mark landed on a line other than the highlighted one. Picking a line is the newer
     pointing gesture, so it takes over. */
  current = null;
  updateCursorHighlights();
};


/* ---- keys: remove a line, or make one from a selected range --------------- */
addEventListener('keydown', ev => {
  if (isTyping(ev.target)) return;   // typing, not commanding

  if (ev.key === 'Delete') {
    if (selLine < 0 || !selectedLid) return;
    ev.preventDefault();
    if (removed.has(selectedLid)) removed.delete(selectedLid);
    else removed.add(selectedLid);
    refreshDeleted();
    const status = document.getElementById('pl-status');
    if (status) status.textContent = removed.has(selectedLid)
      ? `строка помечена на удаление (${removed.size} всего) — Del отменяет`
      : `пометка снята (${removed.size} осталось)`;
    return;
  }

  /* A range on the waveform is a different question from a boundary, so the same key
     can answer both without ambiguity: with a range, I means "this is a line". */
  if ((ev.key === 'i' || ev.key === 'I') && sel0 !== null && sel1 !== null
      && Math.abs(sel1 - sel0) > 0.05) {
    ev.preventDefault();
    ev.stopPropagation();
    const a = Math.min(sel0, sel1), b = Math.max(sel0, sel1);
    const at = DATA.lines.findIndex(l => l.start > a);
    const index = at < 0 ? DATA.lines.length : at;
    const fresh = {
      _tmp: 'new-' + Math.random().toString(36).slice(2, 9),
      text: '', start: a, end: b,
      words: [{ text: '', start: a, end: b,
                s: { sus: 0, conf: 0, voiced: 1, pace: 1 } }],
      conf: 0, sus: 0, flag: '',
    };
    DATA.lines.splice(index, 0, fresh);
    selectedLid = fresh._tmp;
    renderList();
    selectedLid = fresh._tmp;
    restoreSelection();
    const field = list.querySelectorAll('.txt')[index];
    if (field) { field.focus(); document.execCommand('selectAll', false, null); }
    const status = document.getElementById('pl-status');
    if (status) status.textContent =
      `строка создана из выделения ${a.toFixed(2)}–${b.toFixed(2)} — впиши текст`;
  }
}, true);


/* ---- lines still waiting for their words ---------------------------------- */
function countEmpty() {
  const el = document.getElementById('n-empty');
  if (!el) return;
  const n = DATA.lines.filter(l => !(l.text || '').trim()).length;
  el.textContent = n;
  el.parentElement.style.display = n ? '' : 'none';
}
list.addEventListener('input', countEmpty);
document.addEventListener('click', countEmpty);
countEmpty();

</script>
"""


def find_audio(track_dir, base):
    """The mix to audition, whatever the fetcher happened to call it.

    The conventional name is "<base> (Original).wav", but a track pulled from YouTube
    lands as "(youtube).wav" and any missing file fails silently in the browser: the
    page loads, the duration reads 0:00 and space does nothing. So look for what is
    actually there, and never offer an instrumental - the point is to hear the singing.
    """
    preferred = [f"{base} (Original).wav", f"{base} (Original).flac"]
    for name in preferred:
        if os.path.exists(os.path.join(track_dir, name)):
            return name
    pool = []
    for name in sorted(os.listdir(track_dir)):
        if not name.lower().endswith((".wav", ".flac", ".mp3", ".m4a")):
            continue
        if "instrumental" in name.lower() or "vocals" in name.lower():
            continue
        pool.append(name)
    if not pool:
        raise SystemExit(f"no audio to play beside the page in {track_dir}")
    return pool[0]


def syllables_payload(w):
    """The word's timed syllables for the page: syl [{text, start, end}], sf = who timed them."""
    if not w.get("syllables"):
        return {}
    return {"syl": [{"text": x["text"], "start": round(x["start_time"], 3),
                     "end": round(x["end_time"], 3), **({"gap": True} if x.get("gap_before") else {})}
                    for x in w["syllables"]],
            "sf": w.get("syllables_from")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--audio", default=None)
    ap.add_argument("--marks", default="")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    corrections = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    segs = json.load(open(corrections, encoding="utf-8"))["corrected_segments"]

    per_word = sorted((s["end_time"] - s["start_time"]) / max(1, len(s["words"])) for s in segs)
    median = per_word[len(per_word) // 2] if per_word else 0.2

    scored = score_words(segs, vocal_envelope(track))
    worst = sorted((w["_score"]["sus"] for w in scored), reverse=True)
    cutoff = worst[int(len(worst) * 0.15)] if worst else 1.0   # the top sixth

    lines, total = [], 0
    for s in segs:
        n = max(1, len(s["words"]))
        dur = s["end_time"] - s["start_time"]
        flag = ""
        if dur > 0 and n / dur > 5.0:
            flag = "squeezed"
        elif dur / n > median * 3:
            flag = "stretched"
        words = [{"text": w["text"], "start": round(w["start_time"], 3),
                  "end": round(w["end_time"], 3), "s": w["_score"],
                  "id": w.get("id"), **({"gap": True} if w.get("gap_before") else {}),
                  **syllables_payload(w)} for w in s["words"]]
        total += 1 + len(words)
        lines.append({"id": s.get("id"), "text": s["text"], "start": round(s["start_time"], 3),
                      "end": round(s["end_time"], 3), "flag": flag, "words": words,
                      "sus": round(max((w["s"]["sus"] for w in words), default=0), 3),
                      "conf": round(
                          sum(w["s"]["conf"] for w in words) / max(1, len(words)), 3)})

    audio = args.audio or find_audio(track, args.base)
    marks = ""
    if args.marks:
        chips = "".join(
            f'<span class="chip" onclick="a.currentTime={float(m) - 1:.2f};a.play()">{float(m):.2f}s</span> '
            for m in args.marks.split(",") if m.strip())
        marks = f'<span style="color:#7a7a80">chorus candidates:</span> {chips}'

    peaks, pps = amplitude_peaks(track)
    payload = {"track": args.base, "lines": lines, "total": total,
               "cutoff": round(cutoff, 3), "peaks": peaks, "pps": pps,
               "duration": round(len(peaks) / pps, 2) if peaks else 0,
               "stems": [{"path": r["path"], "label": r["label"]}
                         for r in list_stems(track, args.base, source=audio)]}

    out = args.out or os.path.join(track, "timing check.html")
    out = os.path.expanduser(out)
    spec_dir = os.path.join(track, "timing check spec")
    spec = spectrogram_tiles(track, spec_dir)
    if spec:
        rel = os.path.relpath(spec_dir, os.path.dirname(os.path.abspath(out)))
        payload["spec"] = {"dir": rel.replace(os.sep, "/"), "n": spec["n"],
                           "tile": spec["tile"], "cps": spec["cps"]}
    html = (TEMPLATE
            .replace("__TITLE__", args.base)
            .replace("__AUDIO__", audio.replace("&", "&amp;"))
            .replace("__MARKS__", marks)
            .replace("__DATA__", json.dumps(payload, ensure_ascii=False)))

    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"{len(lines)} lines, {total - len(lines)} words, {total} markable atoms")
    print(f"{sum(1 for l in lines if l['flag'])} lines pre-flagged by the timing check")
    print("written:", out)


if __name__ == "__main__":
    main()
