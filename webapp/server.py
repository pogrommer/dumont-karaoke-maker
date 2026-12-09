"""Local site that walks a track through the karaoke pipeline without Claude.

Nothing here re-implements a stage: every button runs the same command CLAUDE.md lists,
in the same order, and the track folder stays the only state. What the site adds is the
queue (one GPU, so one job at a time), the live log, and the rules that used to live in
the operator's head - the build gate, the backups, the 720p threshold, no promo card on
Slavic tracks.

Dumont Karaoke Maker. Run: webapp/run_web.sh  ->  http://127.0.0.1:8000
"""
import asyncio
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
import unicodedata
import urllib.parse
import urllib.request
import uuid
from datetime import datetime

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

ROOT = os.path.expanduser("~/karaoke-gen")
OUT = os.path.join(ROOT, "output")
TOOLS = os.path.join(ROOT, "tools")
import sys
sys.path.insert(0, TOOLS)
from stems import list_stems  # noqa: E402
from qwen_timings import corrections_from_qwen
from editor_sessions import EditorSessions
import apple_library
import lyricdown
from line_anchors import parse_lrc, with_sheet
STYLES = os.path.join(ROOT, "styles")
PY = os.path.join(ROOT, ".venv", "bin", "python")
BIN = os.path.join(ROOT, ".venv", "bin")
SEP_MODELS = os.path.expanduser("~/audio-separator-models")
WEB = os.path.dirname(os.path.abspath(__file__))

TIMING_PORT = 8080
HEAVY_MB = 30          # 720p is built only when 1080p is heavier than this (20.09.2026)
SLAVIC = {"ru", "uk", "be", "bg", "sr", "mk", "hr", "bs", "sl", "cs", "sk", "pl"}
SEP_DEFAULT = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"

app = FastAPI()


# ---------------------------------------------------------------- track folder

def track_dir(base):
    path = os.path.realpath(os.path.join(OUT, base))
    if os.path.dirname(path) != os.path.realpath(OUT) or not os.path.isdir(path):
        raise HTTPException(404, "no_track")
    return path


def stamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def lyr(base, label, ext):
    return os.path.join(OUT, base, "lyrics", f"{base} ({label}){ext}")


def corrections(base):
    return lyr(base, "Lyrics Corrections", ".json")


def has_syllables(base):
    """True when any word carries timed syllables (tools/syllables.py, USDB, the timing
    editor) - then the default highlight is by syllable, as measured."""
    try:
        segs = json.load(open(corrections(base), encoding="utf-8"))["corrected_segments"]
    except (OSError, ValueError, KeyError):
        return False
    return any(len(w.get("syllables") or []) > 1 for s in segs for w in s.get("words", []))


def sheet_path(base):
    return lyr(base, "Lyrics File", ".txt")


def karaoke_ass(base):
    return lyr(base, "Karaoke", ".ass")


def state_path(base):
    return os.path.join(OUT, base, "web_state.json")


def load_state(base):
    try:
        with open(state_path(base), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_state(base, **changes):
    st = load_state(base)
    st.update(changes)
    with open(state_path(base), "w", encoding="utf-8") as fh:
        json.dump(st, fh, ensure_ascii=False, indent=2)
    return st


def mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def last_build(base):
    """What the previous build recorded - the recipe for 'do it like last time'."""
    for res in ("1080p", "720p"):
        try:
            with open(os.path.join(OUT, base, f"build {res}.json"), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            continue
    return {}


def source_mix(base):
    """Same rule as build_final.py: conventional name first, else the one plain mix."""
    d = os.path.join(OUT, base)
    for name in (f"{base} (Original).wav", f"{base} (Original).flac"):
        if os.path.exists(os.path.join(d, name)):
            return os.path.join(d, name)
    pool = [n for n in sorted(os.listdir(d))
            if n.lower().endswith((".wav", ".flac", ".mp3", ".m4a"))
            and "instrumental" not in n.lower() and "vocals" not in n.lower()]
    return os.path.join(d, pool[0]) if pool else None


def vocal_stem(base):
    """The full vocal - align_reference.py takes the first '(Vocals' in stems/ the same way."""
    stems = os.path.join(OUT, base, "stems")
    if not os.path.isdir(stems):
        return None
    names = [n for n in sorted(os.listdir(stems)) if "(Vocals" in n]
    return os.path.join(stems, names[0]) if names else None


def instrumentals(base):
    d = os.path.join(OUT, base)
    return [n for n in sorted(os.listdir(d)) if n.startswith(f"{base} (Instrumental")]


def outputs(base):
    d = os.path.join(OUT, base)
    keep = []
    for n in sorted(os.listdir(d)):
        p = os.path.join(d, n)
        if os.path.isfile(p) and (n.endswith(".mp4") or n.endswith("(Lyrics).txt")
                                  or n.endswith("(Title).png") or n.startswith("build ")):
            keep.append({"name": n, "mb": round(os.path.getsize(p) / 2**20, 1),
                         "time": datetime.fromtimestamp(mtime(p)).strftime("%d.%m %H:%M")})
    return keep


def segments(base):
    try:
        with open(corrections(base), encoding="utf-8") as fh:
            return json.load(fh).get("corrected_segments") or []
    except (OSError, ValueError):
        return []


def language(base):
    """Stored choice, else a guess from the sheet: Cyrillic means Russian-like."""
    st = load_state(base)
    if st.get("language"):
        return st["language"], False
    text = ""
    for p in (sheet_path(base), os.path.join(OUT, base, f"{base} (Lyrics).txt")):
        if os.path.exists(p):
            text = open(p, encoding="utf-8").read()
            break
    letters = [c for c in text if c.isalpha()]
    if letters and sum("а" <= c.lower() <= "я" or c in "ёЁ" for c in letters) > len(letters) / 2:
        return "ru", True
    return ("en", True) if letters else ("", True)


def style_of(base):
    st = load_state(base)
    if st.get("style"):
        return st["style"]
    s = last_build(base).get("args", {}).get("style")
    return s or ""


def gate(base):
    """Why the build may not start. Empty list = go.

    The order mirrors the house rule: alignment is only a draft for the timing tool, the
    operator signs the timings off by ear, and the subtitles must come from those timings.
    """
    # "code" is what the page translates; "text" is for the job log
    why = []
    st = load_state(base)
    if not os.path.exists(corrections(base)):
        return [{"code": "no_timings", "text": "нет таймингов — сначала автотайминг", "go": "align"}]
    r = subprocess.run([PY, os.path.join(TOOLS, "check_ready.py"), base],
                       capture_output=True, text=True, cwd=ROOT)
    if r.returncode != 0:
        msg = (r.stdout + r.stderr).strip().splitlines()
        why.append({"code": "check_ready", "text": "check_ready.py нашёл незаконченные строки",
                    "detail": "\n".join(msg[-20:]), "go": "timing"})
    if not st.get("verified_at") or st.get("verified_at", 0) < st.get("align_at", 0):
        why.append({"code": "not_verified", "go": "timing",
                    "text": "тайминги не отмечены проверенными после последнего выравнивания"})
    if not os.path.exists(karaoke_ass(base)):
        why.append({"code": "no_subs", "text": "нет субтитров", "go": "subs"})
    elif mtime(karaoke_ass(base)) < mtime(corrections(base)):
        why.append({"code": "subs_stale", "text": "субтитры старше таймингов", "go": "subs"})
    if not style_of(base):
        why.append({"code": "no_style", "text": "не выбран стиль", "go": "subs"})
    elif os.path.exists(karaoke_ass(base)) and \
            mtime(karaoke_ass(base)) < mtime(os.path.join(ROOT, style_of(base))):
        why.append({"code": "subs_style", "text": "оформление менялось после субтитров", "go": "subs"})
    if len(instrumentals(base)) != 1 and not st.get("instrumental"):
        why.append({"code": "instrumentals", "n": len(instrumentals(base)), "go": "build",
                    "text": f"минусовок в папке {len(instrumentals(base))}, нужна одна"})
    return why


def stages(base):
    d = os.path.join(OUT, base)
    st = load_state(base)
    has = lambda p: os.path.exists(p)
    finals = [n for n in os.listdir(d) if "(Final Karaoke" in n and n.endswith(".mp4")]
    return {
        "audio": bool(source_mix(base)),
        "sheet": has(sheet_path(base)),
        "stems": bool(vocal_stem(base)) and bool(instrumentals(base)),
        "aligned": has(corrections(base)),
        "verified": bool(st.get("verified_at")) and st.get("verified_at", 0) >= st.get("align_at", 0),
        "subs": has(karaoke_ass(base)) and mtime(karaoke_ass(base)) >= mtime(corrections(base)),
        "built": bool(finals),
        "title": has(os.path.join(d, f"{base} (Title).png")),
    }


def archive(base, names, why):
    """Old deliverables go to archive/, never away (house rule)."""
    names = [n for n in names if os.path.exists(os.path.join(OUT, base, n))]
    if not names:
        return None
    dest = os.path.join(OUT, base, "archive", f"{stamp()} {why}")
    os.makedirs(dest, exist_ok=True)
    for n in names:
        shutil.move(os.path.join(OUT, base, n), os.path.join(dest, os.path.basename(n)))
    return dest


# ---------------------------------------------------------------- job queue

class Job:
    def __init__(self, base, step, title, params):
        self.id = uuid.uuid4().hex[:10]
        self.base, self.step, self.title, self.params = base, step, title, params
        self.status = "queued"
        self.progress = None
        self.lines = []
        self.created = time.time()
        self.started = self.ended = None
        self.proc = None
        self.cancelled = False
        self.result = {}
        logs = os.path.join(OUT, base, "logs")
        os.makedirs(logs, exist_ok=True)
        self.log_path = os.path.join(logs, f"web {stamp()} {step}.log")

        # progress: a job is a list of phases; each phase reports a measured fraction when
        # its tool prints one (tqdm, yt-dlp, ffmpeg), otherwise an estimate from how long
        # the same phase took on earlier tracks, per second of audio
        self.phases, self.phase_i, self.phase_t0 = [], -1, None
        self.phase_frac, self.kind = None, None
        self.eta = None
        self.audio_s = None

    def plan(self, *names):
        self.phases = [n for n in names if n]

    def phase(self, name):
        self._close_phase()
        if name not in self.phases:
            self.phases.append(name)
        self.phase_i = self.phases.index(name)
        self.phase_t0, self.phase_frac, self.kind = time.time(), None, None
        self.say(f"## {name}")

    def _close_phase(self):
        if self.phase_t0 and self.audio_s and not self.cancelled:
            record_timing(f"{self.step}:{self.phases[self.phase_i]}",
                          (time.time() - self.phase_t0) / self.audio_s)

    def tick(self):
        """Recompute overall progress; called every second while the job runs."""
        if not self.phases or self.phase_i < 0:
            return
        frac, kind = self.phase_frac, "measured" if self.phase_frac is not None else None
        elapsed = time.time() - self.phase_t0
        expect = expected_seconds(f"{self.step}:{self.phases[self.phase_i]}", self.audio_s)
        if frac is None and expect:
            frac, kind = min(0.95, elapsed / expect), "estimated"
        self.kind = kind
        n = len(self.phases)
        if frac is None:
            self.progress, self.eta = None, None
            return
        self.progress = int(100 * (self.phase_i + frac) / n)
        if frac > 0.02:
            self.eta = int(elapsed / frac - elapsed)
        elif expect:
            self.eta = int(expect - elapsed)

    def say(self, text):
        for line in str(text).splitlines() or [""]:
            self.lines.append(line)
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            m = (re.search(r"(\d{1,3})%\|", line)
                 or re.search(r"\[download\]\s+([\d.]+)%", line))
            if m:
                self.phase_frac = min(1.0, float(m.group(1)) / 100)
            m = re.search(r"time=(\d+):(\d+):([\d.]+)", line)
            if m and self.audio_s:
                t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                self.phase_frac = min(1.0, t / self.audio_s)

    async def sh(self, argv, env=None, capture=False):
        """Run one command, streaming its output into the log. Raises on failure."""
        if self.cancelled:
            raise asyncio.CancelledError()
        shown = " ".join(f'"{a}"' if " " in a else a for a in argv)
        if env:
            shown = " ".join(f"{k}={v}" for k, v in env.items()) + " " + shown
        self.say(f"$ {shown}")
        full_env = dict(os.environ, PYTHONUNBUFFERED="1", **(env or {}))
        self.proc = await asyncio.create_subprocess_exec(
            *argv, cwd=ROOT, env=full_env, start_new_session=True,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        captured = []
        buf = b""
        while True:
            chunk = await self.proc.stdout.read(4096)
            if not chunk:
                break
            buf += chunk
            # tqdm redraws with \r; treat it as a line end so progress shows live
            parts = re.split(rb"[\r\n]", buf)
            buf = parts.pop()
            for p in parts:
                if p.strip():
                    s = p.decode("utf-8", "replace")
                    self.say(s)
                    captured.append(s)
        if buf.strip():
            s = buf.decode("utf-8", "replace")
            self.say(s)
            captured.append(s)
        rc = await self.proc.wait()
        self.proc = None
        if self.cancelled:
            raise asyncio.CancelledError()
        if rc != 0:
            raise RuntimeError(f"команда завершилась с кодом {rc}")
        return captured

    def view(self, lines=False):
        v = {k: getattr(self, k) for k in
             ("id", "base", "step", "title", "params", "status", "progress", "created", "started",
              "ended", "result", "phases", "phase_i", "kind", "eta")}
        v["params"] = {k: val for k, val in self.params.items() if "pass" not in k}
        v["log"] = os.path.relpath(self.log_path, os.path.join(OUT, self.base))
        if lines:
            v["lines"] = self.lines[-400:]
        return v


JOBS = {}
QUEUE = asyncio.Queue()
TIMINGS = os.path.join(ROOT, "logs", "web_timings.json")


def record_timing(key, per_audio_second):
    """Keep the last few runs of each phase; the median is the next estimate."""
    try:
        data = json.load(open(TIMINGS, encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[key] = (data.get(key, []) + [round(per_audio_second, 4)])[-7:]
    os.makedirs(os.path.dirname(TIMINGS), exist_ok=True)
    with open(TIMINGS, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)


def expected_seconds(key, audio_s):
    if not audio_s:
        return None
    try:
        runs = json.load(open(TIMINGS, encoding="utf-8")).get(key)
    except (OSError, ValueError):
        return None
    return float(sorted(runs)[len(runs) // 2]) * audio_s if runs else None


def audio_seconds(base):
    src = source_mix(base)
    if not src:
        return None
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", src], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


async def ticker():
    while True:
        await asyncio.sleep(1)
        for job in JOBS.values():
            if job.status == "running":
                job.tick()


async def worker():
    while True:
        job = await QUEUE.get()
        if job.cancelled:
            continue
        job.status, job.started = "running", time.time()
        job.audio_s = audio_seconds(job.base)
        job.say(f"# {job.title} — {job.base}  ({datetime.now():%d.%m.%Y %H:%M:%S})")
        try:
            await STEPS[job.step](job)
            job._close_phase()
            job.status = "done"
            job.progress, job.eta = 100, 0
            job.say("# готово")
        except asyncio.CancelledError:
            job.status = "cancelled"
            job.say("# остановлено")
        except Exception as e:  # the log is the report; the queue must keep going
            job.status = "failed"
            job.say(f"# ошибка: {e}")
        job.ended = time.time()
        write_history(job)


def write_history(job):
    """One line per finished job in the track's logs/history.jsonl.

    The in-memory queue forgets everything on restart; this file does not. It is what
    the report for Claude is built from, so someone helping later sees what was run, with
    which parameters, how it ended and where the full log is.
    """
    row = {"id": job.id, "step": job.step, "status": job.status,
           "started": datetime.fromtimestamp(job.started).isoformat(timespec="seconds")
           if job.started else None,
           "seconds": round(job.ended - job.started, 1) if job.started else None,
           "params": {k: v for k, v in job.params.items() if "pass" not in k and k != "lrc"},
           "phases": job.phases, "log": os.path.relpath(job.log_path, os.path.join(OUT, job.base)),
           "last_lines": job.lines[-6:]}
    try:
        with open(os.path.join(OUT, job.base, "logs", "history.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


@app.on_event("startup")
async def _start():
    asyncio.create_task(worker())
    asyncio.create_task(ticker())


# ---------------------------------------------------------------- steps

async def step_separate(job):
    base, p = job.base, job.params
    model = p.get("model") or SEP_DEFAULT
    src = source_mix(base)
    if not src:
        raise RuntimeError("в папке трека нет исходной фонограммы")
    stems = os.path.join(OUT, base, "stems")
    os.makedirs(stems, exist_ok=True)
    voc, inst = f"{base} (Vocals {model})", f"{base} (Instrumental {model})"
    old = [os.path.join("stems", voc + ".flac"), inst + ".flac"]
    moved = archive(base, old, "перед разделением")
    if moved:
        job.say(f"прежние стемы этой модели перенесены в {os.path.relpath(moved, OUT)}")
    argv = [os.path.join(BIN, "audio-separator"), src, "-m", model,
            "--model_file_dir", SEP_MODELS, "--output_dir", stems, "--output_format", "FLAC",
            "--custom_output_names", json.dumps({"Vocals": voc, "Instrumental": inst},
                                                ensure_ascii=False)]
    if p.get("autocast") and os.environ.get("DUMONT_DEVICE") != "cpu":
        argv.append("--use_autocast")
    job.phase("separate")
    await job.sh(argv)
    shutil.move(os.path.join(stems, inst + ".flac"), os.path.join(OUT, base, inst + ".flac"))
    job.say(f"минусовка: {inst}.flac  ·  вокал: stems/{voc}.flac")


async def step_whisper(job):
    base, p = job.base, job.params
    voc = vocal_stem(base)
    if not voc:
        raise RuntimeError("нет вокального стема — сначала разделение")
    engine = p.get("engine") or "whisper"
    if engine not in {"whisper", "qwen"}:
        raise RuntimeError("неизвестный движок распознавания")
    if engine == "qwen":
        qpy = os.path.join(ROOT, ".venv-qwen-asr", "bin", "python")
        if not os.path.isfile(qpy):
            raise RuntimeError("Qwen не установлен: запустите tools/setup_qwen_asr.sh")
        tag = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + job.id[:8]
        out = os.path.join(OUT, base, "lyrics", "qwen", tag + ".json")
        job.phase("qwen")
        await job.sh([qpy, os.path.join(TOOLS, "transcribe_qwen.py"), voc,
                      "--output", out, "--language", p.get("language") or "",
                      "--device", p.get("device") or os.environ.get("DUMONT_DEVICE", "cpu")])
        with open(out, encoding="utf-8") as fh:
            data = json.load(fh)
        text = data["text"].strip()
        if not text:
            raise RuntimeError("Qwen не распознал слов; прежний черновик сохранён")
        timed = corrections_from_qwen(data) if data.get("aligner") else None
        if timed and timed["metadata"].get("zero_duration_words"):
            job.say(f"Внимание: {timed['metadata']['zero_duration_words']} слов с нулевой длительностью — проверьте вручную в редакторе.")
        timed_draft = lyr(base, "Qwen Timings", ".json")
        if os.path.exists(timed_draft):
            shutil.copy2(timed_draft, os.path.join(os.path.dirname(out), tag + " (previous timings).json"))
        if timed:
            with open(timed_draft + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(timed, fh, ensure_ascii=False, indent=2)
            os.replace(timed_draft + ".tmp", timed_draft)
        elif os.path.exists(timed_draft):
            shutil.move(timed_draft, os.path.join(os.path.dirname(out), tag + " (unaltered older timings).json"))
        draft = lyr(base, "Qwen draft", ".txt")
        if os.path.exists(draft):
            shutil.copy2(draft, os.path.join(os.path.dirname(out), tag + " (previous draft).txt"))
        with open(draft + ".tmp", "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        os.replace(draft + ".tmp", draft)
        save_state(base, asr_engine="qwen")
        job.result = {"draft": os.path.relpath(draft, os.path.join(OUT, base))}
        if timed and not os.path.exists(sheet_path(base)) and not os.path.exists(corrections(base)):
            await step_qwen_apply(job)
        else:
            job.say("Текст и тайминги Qwen сохранены отдельно. Кнопка применения — в Распознавании." if timed
                    else "Сохранён текст Qwen. Для выбранного языка выравниватель не поддерживается.")
        return
    size = p.get("size") or "large-v3"
    out = os.path.join(OUT, base, "lyrics", "whisper")
    os.makedirs(out, exist_ok=True)
    argv = [os.path.join(BIN, "whisper"), voc, "--model", size,
            "--device", p.get("device") or os.environ.get("DUMONT_DEVICE", "cpu"), "--output_format", "json",
            "--output_dir", out, "--verbose", "False", "--fp16", "False" if (p.get("device") or os.environ.get("DUMONT_DEVICE", "cpu")) == "cpu" else "True"]
    if p.get("language"):
        argv += ["--language", p["language"]]
    job.phase("whisper")
    await job.sh(argv)
    save_state(base, asr_engine="whisper")
    name = os.path.splitext(os.path.basename(voc))[0] + ".json"
    data = json.load(open(os.path.join(out, name), encoding="utf-8"))
    draft = lyr(base, "Whisper draft", ".txt")
    with open(draft, "w", encoding="utf-8") as fh:
        fh.write("\n".join(s["text"].strip() for s in data.get("segments", [])) + "\n")
    job.result = {"draft": os.path.relpath(draft, os.path.join(OUT, base))}
    job.say(f"черновой текст: {job.result['draft']} — лист не тронут")


async def step_qwen_apply(job):
    base = job.base
    path = lyr(base, "Qwen Timings", ".json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    segs = data.get("corrected_segments") or []
    if not segs or not all(s.get("words") for s in segs):
        raise RuntimeError("Нет таймингов Qwen; повторите распознавание")
    # The queue serializes this operation with ASR and all other track jobs.
    for dest in (corrections(base), sheet_path(base)):
        if os.path.exists(dest):
            shutil.copy2(dest, dest + ".bak-" + stamp() + "-" + job.id[:8])
    with open(corrections(base) + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    with open(sheet_path(base) + ".tmp", "w", encoding="utf-8") as fh:
        fh.write("\n".join(s["text"] for s in segs) + "\n")
    os.replace(sheet_path(base) + ".tmp", sheet_path(base))
    os.replace(corrections(base) + ".tmp", corrections(base))
    save_state(base, align_at=time.time(), timings_from="qwen", verified_at=0)
    job.result = {**(job.result or {}), "timings": os.path.relpath(corrections(base), os.path.join(OUT, base))}
    job.say("Текст и тайминги Qwen применены. Откройте Тайминги для ручной проверки и правки.")


async def step_syllables(job):
    """Syllable times inside every word, measured by the aligner (tools/syllables.py).
    Hand-timed syllables (USDB, the timing editor) are kept."""
    job.phase("syllables")
    await job.sh([PY, os.path.join(TOOLS, "syllables.py"), job.base])


async def step_align(job):
    base, p = job.base, job.params
    if not os.path.exists(sheet_path(base)):
        raise RuntimeError("нет листа (Lyrics File).txt")
    if p.get("use_imported"):
        anchors = saved_lrc_anchors(base, load_state(base))
        if not anchors:
            raise RuntimeError("Нет импортированных якорей. Сначала сохраните текст с таймингами в Импорте.")
        if p.get("ignore"):
            raise RuntimeError("Пропуск интервалов доступен только при выравнивании без якорей")
        job.params = {**anchors, **p, "lrc": anchors["lrc"], "lrc_id": str(anchors.get("id") or stamp()),
                      "keep_sheet": True, "auto_offset": False}
        await step_lrclib(job)
        if not p.get("dry_run"):
            save_state(base, alignment_mode="anchors")
        return
    if not p.get("dry_run") and os.path.exists(corrections(base)):
        bak = f"{corrections(base)}.bak-{stamp()}"
        shutil.copy2(corrections(base), bak)
        job.say(f"копия таймингов: {os.path.basename(bak)}")
    argv = [PY, os.path.join(TOOLS, "align_reference.py"), base]
    if p.get("ignore"):
        argv += ["--ignore", p["ignore"]]
    if p.get("dry_run"):
        argv.append("--dry-run")
    hyphens = p.get("hyphens", True) and not p.get("dry_run")
    job.plan("align", "hyphens" if hyphens else None, None if p.get("dry_run") else "syllables")
    job.phase("align")
    await job.sh(argv)
    if p.get("dry_run"):
        return
    if hyphens:
        job.phase("hyphens")
        await job.sh([PY, os.path.join(TOOLS, "split_compounds.py"), base, "--apply"])
        await job.sh([PY, os.path.join(TOOLS, "split_hyphens.py"), base, "--apply"])
    await step_syllables(job)
    save_state(base, align_at=time.time(), timings_from="align", alignment_mode="fresh", verified_at=0)


async def step_timing(job):
    """One owned editor per track; other tracks get independent reserved ports."""
    row, created = EDITORS.reserve(job.base)
    if not created:
        job.result = EDITORS.view(row)
        return
    try:
        job.plan("player", "model_load")
        job.phase("player")
        await job.sh([PY, os.path.join(TOOLS, "make_player.py"), job.base])
        job.phase("model_load")
        log_path = os.path.join(OUT, job.base, "logs", f"timing_server {stamp()} {row['port']}.log")
        EDITORS.launch(row, log_path)
        job.say(f"слот {row['port'] - TIMING_PORT + 1} · порт {row['port']} · загрузка…")
        for _ in range(240):
            await asyncio.sleep(1)
            if job.cancelled:
                raise asyncio.CancelledError()
            EDITORS.list()
            if row["status"] == "ready":
                job.result = EDITORS.view(row)
                job.say(f"редактор готов: {job.result['url']}")
                return
            if row["status"] == "closed":
                raise RuntimeError("Редактор закрыт или не запустился — см. журнал")
        raise RuntimeError("Редактор не ответил за 4 минуты")
    except BaseException:
        EDITORS.close(row["port"])
        raise


async def step_subs(job):
    base, p = job.base, job.params
    style = p.get("style") or style_of(base) or DEFAULT_STYLE
    if style == DEFAULT_STYLE:
        style = new_style(base)
        job.say(f"стиль по умолчанию → своя копия {style}")
    save_state(base, style=style)
    # page / scroll / line (KARAOKE_LAYOUT); only pages need a page plan
    layout = p.get("layout") if p.get("layout") in ("page", "scroll", "line") else "page"
    groups = (p.get("page_groups") or "").strip()
    paged = layout == "page" and not groups
    job.plan("pages" if paged else None, "ass", "underline" if p.get("marks") else None,
             "trim" if str(p.get("trim_after") or "").strip() else None)
    if paged:
        job.phase("pages")
        out = await job.sh([PY, os.path.join(TOOLS, "page_groups.py"), base])
        # page_groups.py ends with "KARAOKE_PAGE_GROUPS=4,4,3"; a bare "4,4,3" is taken too
        groups = next((m.group(1) for l in reversed(out)
                       if (m := re.fullmatch(r"(?:KARAOKE_PAGE_GROUPS=)?([\d, ]+)", l.strip()))), "")
        if not groups:
            raise RuntimeError("page_groups.py не выдал разбивку")
    # The user's rule (26.10.2026): a track whose words carry syllable timings is
    # highlighted by those syllables unless the form says otherwise.
    env = {"KARAOKE_HIGHLIGHT": p.get("highlight") or ("syllable" if has_syllables(base) else "word"),
           "KARAOKE_FILL": p.get("fill") or "wipe",
           "KARAOKE_PAGE_GROUPS": groups,
           "KARAOKE_LAYOUT": layout,
           # syllable highlight picks its hyphenation dictionary by the track language
           "KARAOKE_LANG": language(base)[0]}
    for key, var in (("force_instrumental", "KARAOKE_FORCE_INSTRUMENTAL"),
                     ("vocals_for_sections", "KARAOKE_VOCALS_FOR_SECTIONS"),
                     ("endcard_fade", "KARAOKE_ENDCARD_FADE")):
        if str(p.get(key) or "").strip():
            env[var] = str(p[key]).strip()
    if os.path.exists(karaoke_ass(base)):
        shutil.copy2(karaoke_ass(base), f"{karaoke_ass(base)}.bak-{stamp()}")
    argv = [PY, os.path.join(TOOLS, "gen_ass.py"), base, style,
            os.path.join("output", base, "lyrics")]
    if p.get("resolution"):
        argv += ["--resolution", p["resolution"]]
    if p.get("voices"):
        argv.append("--voices")
    job.phase("ass")
    await job.sh(argv, env=env)
    if p.get("marks"):
        job.phase("underline")
        await job.sh([PY, os.path.join(TOOLS, "underline_words.py"), base,
                      os.path.join(OUT, base, p["marks"]), "--apply"])
    if str(p.get("trim_after") or "").strip():
        job.phase("trim")
        await job.sh([PY, os.path.join(TOOLS, "trim_trailing_events.py"),
                      "--after", str(p["trim_after"]), karaoke_ass(base)])
    save_state(base, subs_env=env)


async def step_build(job):
    base, p = job.base, job.params
    why = gate(base)
    if why:
        raise RuntimeError("сборка закрыта: " + "; ".join(w["text"] for w in why))
    style = style_of(base)
    d = os.path.join(OUT, base)
    cache = os.path.join(d, "_build_cache")
    # the burn cache only knows about .ass and the instrumental; a style edit must re-burn
    if os.path.isdir(cache) and mtime(os.path.join(ROOT, style)) > mtime(cache):
        os.rename(cache, f"{cache}.stale-{stamp()}")
        job.say("стиль новее кэша прожига — кэш отложен, прожиг заново")
    old = [n for n in os.listdir(d) if n.endswith(".mp4") and
           ("(Final Karaoke" in n or "(With Vocals" in n)] + \
          [n for n in os.listdir(d) if n.startswith("build ") and n.endswith(".json")] + \
          [n for n in os.listdir(d) if n.endswith("(Lyrics).txt")]
    moved = archive(base, old, "перед сборкой")
    if moved:
        job.say(f"прежняя выдача перенесена в {os.path.relpath(moved, OUT)}")
    lang, _ = language(base)
    argv = [PY, os.path.join(TOOLS, "build_final.py"), base, "--style", style]
    no_end = p.get("no_end_card")
    if no_end is None:
        no_end = lang in SLAVIC
    if no_end:
        argv.append("--no-end-card")
    inst = p.get("instrumental") or load_state(base).get("instrumental")
    if inst:
        argv += ["--instrumental", inst]
    # the Title tab keeps its card with the track, not in a style: a style chosen later may
    # still name an older card (or another track's), so the tab's card is passed explicitly
    card = load_state(base).get("title_card")
    if card:
        png = os.path.join(d, f"{base} (Title).png")
        if card.get("mode") == "none":
            argv += ["--title-seconds", "0"]
        elif os.path.exists(png):
            argv += ["--title-card", png]
            if not str(p.get("title_seconds") or "").strip():
                argv += ["--title-seconds", str(min(5.0, float(card.get("seconds") or 5)))]
    for flag in ("fx", "glow_sigma", "glow_gain", "glow_colour", "audio_kbps", "lyrics_end",
                 "title_seconds", "promo_seconds", "fade", "tail_black"):
        if str(p.get(flag) or "").strip():
            argv += ["--" + flag.replace("_", "-"), str(p[flag])]
    job.phase("b1080")
    await job.sh(argv)
    final = os.path.join(d, f"{base} (Final Karaoke 1080p).mp4")
    mb = os.path.getsize(final) / 2**20 if os.path.exists(final) else 0
    job.say(f"1080p: {mb:.1f} МБ (порог 720p — {HEAVY_MB} МБ)")
    if mb > HEAVY_MB and p.get("auto_720", True):
        job.phase("b720")
        await job.sh(argv + ["--scale", "1280x720", "--target-mb", str(p.get("target_mb") or 20)])
    elif mb:
        job.say("720p не нужен")
    job.result = {"outputs": outputs(base)}


async def step_aegisub(job):
    job.phase("aegisub")
    await job.sh([PY, os.path.join(TOOLS, "aegisub_io.py"), job.params.get("mode", "export"),
                  job.base])
    if job.params.get("mode") == "import":
        save_state(job.base, imported_at=time.time())


async def step_usdb(job):
    """A track that USDB has: fetch what is missing, separate, convert the chart.

    Alignment and transcription are skipped - the chart is hand-timed. The review mark is
    still required before a build: the chart was timed against someone else's file.
    """
    base, p = job.base, job.params
    d = os.path.join(OUT, base)
    need_audio = not source_mix(base) and p.get("audio_url")
    need_stems = not vocal_stem(base) or not instrumentals(base)
    job.plan("download" if need_audio else None, "cover" if p.get("cover_url") else None,
             "separate" if need_stems else None, "import", "syllables")
    if need_audio:
        job.phase("download")
        await job.sh([os.path.join(BIN, "yt-dlp"), "-f", "bestaudio", "--no-playlist",
                      "--newline", "-o", os.path.join(d, "source", f"{base} (usdb).%(ext)s"),
                      p["audio_url"]])
        got = [n for n in os.listdir(os.path.join(d, "source")) if n.startswith(f"{base} (usdb).")]
        if not got:
            raise RuntimeError("yt-dlp ничего не скачал")
        await job.sh(["ffmpeg", "-v", "error", "-y", "-i", os.path.join(d, "source", got[0]),
                      "-vn", os.path.join(d, f"{base} (Original).wav")])
        job.audio_s = audio_seconds(base)
    if p.get("cover_url"):
        job.phase("cover")
        try:
            ext = os.path.splitext(urllib.parse.urlparse(p["cover_url"]).path)[1] or ".jpg"
            data = USDB.fetch(p["cover_url"])
            with open(os.path.join(d, "source", f"{base} (Cover){ext}"), "wb") as fh:
                fh.write(data)
            job.say(f"обложка: source/{base} (Cover){ext}")
        except Exception as e:   # a missing cover must not stop the track
            job.say(f"обложку скачать не удалось: {e}")
    if need_stems:
        await step_separate(job)
    job.phase("import")
    out = await job.sh([PY, os.path.join(TOOLS, "usdb_import.py"), base, p["txt"],
                        "--auto-offset"] + (["--offset", str(p["offset"])] if p.get("offset") else []))
    # the chart's syllables are kept; one-note words that have several get measured
    await step_syllables(job)
    code = next((l.split("=", 1)[1] for l in out if l.startswith("LANGUAGE_CODE=")), "")
    changes = {"align_at": time.time(), "timings_from": "usdb"}
    if code and not load_state(base).get("language"):
        changes["language"] = code
    save_state(base, **changes)


async def step_lrclib(job):
    """Synced lyrics from LRCLIB: separate if needed, then align words inside each line."""
    base, p = job.base, job.params
    d = os.path.join(OUT, base)
    p.setdefault("keep_sheet", os.path.exists(sheet_path(base)))
    os.makedirs(os.path.join(d, "source"), exist_ok=True)
    lrc_id = str(p.get("lrc_id") or stamp())
    if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?", lrc_id):
        raise ValueError("Некорректный ID LRCLIB")
    path = os.path.join(d, "source", f"{base} (LRCLIB {lrc_id}).lrc")
    offset = float(p.get("offset", 0))
    scale = float(p.get("scale", 1))
    if not (-3600 <= offset <= 3600 and 0.25 <= scale <= 4):
        raise ValueError("Сдвиг или масштаб вне допустимого диапазона")
    if p.get("keep_sheet"):
        with open(sheet_path(base), encoding="utf-8") as fh:
            with_sheet(parse_lrc(p["lrc"]), fh.read())
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(p["lrc"])
    need_stems = not vocal_stem(base) or not instrumentals(base)
    job.plan("separate" if need_stems else None, "lrc_align", "syllables")
    if need_stems:
        await step_separate(job)
    job.phase("lrc_align")
    argv = [PY, os.path.join(TOOLS, "lrc_align.py"), base, path,
            "--offset", str(offset), "--scale", str(scale)]
    if p.get("auto_offset", True):
        argv.append("--auto-offset")
    if p.get("keep_sheet"):
        argv += ["--sheet", sheet_path(base)]
    if p.get("dry_run"):
        argv.append("--dry-run")
    await job.sh(argv)
    if p.get("dry_run"):
        return
    if p.get("hyphens", True):
        await job.sh([PY, os.path.join(TOOLS, "split_compounds.py"), base, "--apply"])
        await job.sh([PY, os.path.join(TOOLS, "split_hyphens.py"), base, "--apply"])
    await step_syllables(job)
    save_state(base, align_at=time.time(), timings_from="lrclib", verified_at=0,
               lrc_anchors={"id": lrc_id, "lrc": p["lrc"], "offset": offset,
                            "scale": scale, "source": p.get("source", "LRCLIB"), "auto_offset": p.get("auto_offset", True)})


async def step_fetch_audio(job):
    """Audio from a URL (YouTube and anything else yt-dlp reads) into (Original).wav."""
    base, url = job.base, job.params["url"]
    d = os.path.join(OUT, base)
    os.makedirs(os.path.join(d, "source"), exist_ok=True)
    tag = stamp()
    job.plan("download", "convert")
    job.phase("download")
    await job.sh([os.path.join(BIN, "yt-dlp"), "-f", "bestaudio", "--no-playlist", "--newline",
                  "-o", os.path.join(d, "source", f"{base} (download {tag}).%(ext)s"), url])
    got = [n for n in os.listdir(os.path.join(d, "source")) if f"(download {tag})." in n]
    if not got:
        raise RuntimeError("yt-dlp ничего не скачал")
    job.phase("convert")
    moved = archive(base, [f"{base} (Original).wav"], "замена аудио")
    if moved:
        job.say(f"прежнее аудио перенесено в {os.path.relpath(moved, OUT)}")
    await job.sh(["ffmpeg", "-v", "error", "-y", "-i", os.path.join(d, "source", got[0]),
                  "-vn", os.path.join(d, f"{base} (Original).wav")])
    save_state(base, audio_url=url)
    job.say(f"аудио: {base} (Original).wav  ·  исходник: source/{got[0]}")


STEPS = {"qwen_apply": step_qwen_apply, "separate": step_separate, "whisper": step_whisper, "align": step_align,
         "timing": step_timing, "subs": step_subs, "build": step_build,
         "aegisub": step_aegisub, "usdb": step_usdb, "lrclib": step_lrclib,
         "fetch_audio": step_fetch_audio}
TITLES = {"qwen_apply": "Применить текст и тайминги Qwen", "separate": "Разделение на стемы", "whisper": "Распознавание вокала",
          "align": "Автотайминг", "timing": "Тайминг-тулза", "subs": "Субтитры",
          "build": "Сборка видео", "aegisub": "Aegisub", "usdb": "Трек из USDB",
          "lrclib": "Тайминги из LRCLIB", "fetch_audio": "Скачивание аудио"}


# ---------------------------------------------------------------- USDB

CONF = os.path.expanduser("~/.config/dumont-karaoke")
USDB_CREDS = os.path.join(CONF, "usdb.json")


class UsdbClient:
    """usdb.animux.de as usdb_syncer reads it: a PHP site, a session cookie, HTML pages.

    The login is the operator's own, typed into the settings page and kept in
    ~/.config/dumont-karaoke/usdb.json (mode 600, outside the repo). It is never sent back
    to the page.
    """
    URL = "https://usdb.animux.de/index.php"
    UA = {"User-Agent": "Mozilla/5.0 (DumontKaraokeMaker)"}

    def __init__(self):
        self.reset()

    def reset(self):
        import http.cookiejar
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.logged = False

    def creds(self):
        try:
            return json.load(open(USDB_CREDS, encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def fetch(self, url, data=None):
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body, headers=self.UA)
        return self.opener.open(req, timeout=25).read()

    def _get(self, params, data=None):
        url = self.URL + ("?" + urllib.parse.urlencode(params) if params else "")
        return self.fetch(url, data).decode("utf-8", "replace")

    def login(self):
        c = self.creds()
        if not c.get("user") or not c.get("password"):
            raise HTTPException(412, "usdb_no_login")
        html = self._get({}, {"user": c["user"], "pass": c["password"], "login": "Login"})
        if "Login or Password invalid" in html:
            raise HTTPException(401, "usdb_bad_login")
        self.logged = True

    def page(self, params, data=None):
        if not self.logged:
            self.login()
        html = self._get(params, data)
        if "You are not logged in" in html:
            self.login()
            html = self._get(params, data)
        return html

    def search(self, artist, title):
        html = self.page({"link": "list"}, {"interpret": artist, "title": title, "order": "id",
                                            "ud": "desc", "limit": "50", "details": "1",
                                            "start": "0"})
        rows = []
        for m in re.finditer(r'<tr class="list_tr\d"\s+data-songid="(\d+)"(.*?)</tr>', html, re.S):
            cells = re.findall(r"<td[^>]*>(.*?)</td>", m.group(2), re.S)
            if len(cells) < 12:
                continue
            txt = lambda c: html_unescape(re.sub(r"<[^>]+>", "", c)).strip()
            rows.append({"id": int(m.group(1)), "artist": txt(cells[2]), "title": txt(cells[3]),
                         "genre": txt(cells[4]), "year": txt(cells[5]), "edition": txt(cells[6]),
                         "golden": txt(cells[7]), "language": txt(cells[8]),
                         "creator": txt(cells[9]),
                         "rating": cells[10].count("star.png") + 0.5 * cells[10].count("half_star"),
                         "views": txt(cells[11])})
        return rows

    def txt(self, song_id):
        html = self.page({"link": "gettxt", "id": str(song_id)}, {"wd": "1"})
        m = re.search(r"<textarea[^>]*>(.*?)</textarea>", html, re.S)
        if not m:
            raise HTTPException(502, "usdb_no_txt")
        return html_unescape(m.group(1))

    def detail(self, song_id):
        html = self.page({"link": "detail", "id": str(song_id)})
        cover = re.search(r'<img src="(data/cover/[^"]+)"', html)
        yts = re.findall(r"(?:youtube(?:-nocookie)?\.com/(?:watch\?v=|embed/)|youtu\.be/)"
                         r"([\w-]{11})", html)
        return {"cover": "https://usdb.animux.de/" + cover.group(1) if cover else None,
                "youtube": list(dict.fromkeys(yts))}


def html_unescape(s):
    import html as _h
    return _h.unescape(s)


USDB = UsdbClient()


def meta_resource(value):
    """#VIDEO meta values, by usdb_syncer's rules: URL, host/path, Vimeo or YouTube id."""
    if not value:
        return None
    if "://" in value:
        return value
    if "/" in value:
        return f"https://{value}"
    if re.fullmatch(r"\d{2,10}", value):
        return f"https://vimeo.com/{value}"
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", value):
        return f"https://www.youtube.com/watch?v={value}"
    return None


def meta_cover(value):
    if not value:
        return None
    if "://" in value:
        return value.replace("images.fanart.tv", "assets.fanart.tv")
    if "/" in value:
        return f"https://{value}"
    return f"https://assets.fanart.tv/fanart/{value}"


def usdb_meta(txt):
    head = {}
    for line in txt.splitlines():
        if line.startswith("#") and ":" in line:
            k, v = line[1:].split(":", 1)
            head[k.strip().upper()] = v.strip()
    meta = {}
    if "=" in head.get("VIDEO", ""):
        for pair in head["VIDEO"].split(","):
            if "=" in pair:
                k, v = pair.strip().split("=", 1)
                meta[k.lower()] = urllib.parse.unquote(v)
    return head, meta_resource(meta.get("a") or meta.get("v")), meta_cover(meta.get("co"))

EDITORS = EditorSessions(ROOT, PY, TIMING_PORT)


# ---------------------------------------------------------------- API

@app.get("/api/tracks")
def api_tracks():
    rows = []
    for n in sorted(os.listdir(OUT)):
        d = os.path.join(OUT, n)
        if not os.path.isdir(d) or n in ("logs", "staging") or n.startswith("."):
            continue
        try:
            rows.append({"base": n, "stages": stages(n), "updated": mtime(d),
                         "style": style_of(n), "manual": manual_progress(n)})
        except OSError:
            continue
    return rows


def saved_lrc_anchors(base, state):
    if state.get("lrc_anchors"):
        return state["lrc_anchors"]
    source = os.path.join(OUT, base, "source")
    if not os.path.isdir(source):
        return None
    candidates = []
    for name in os.listdir(source):
        match = re.fullmatch(re.escape(base) + r" \(LRCLIB ([0-9]+(?:-[0-9]+)?)\)\.lrc", name)
        if match:
            path = os.path.join(source, name)
            candidates.append((os.path.getmtime(path), path, match[1]))
    if not candidates:
        return None
    _, path, lrc_id = max(candidates)
    with open(path, encoding="utf-8") as fh:
        return {"id": lrc_id, "lrc": fh.read()}




def anchor_status(base, state):
    anchors = saved_lrc_anchors(base, state)
    if not anchors:
        return None
    try:
        with open(sheet_path(base), encoding="utf-8") as fh:
            text = fh.read()
        entries = parse_lrc(anchors["lrc"])
        with_sheet(entries, text)
        return {"compatible": True}
    except (ValueError, OSError) as e:
        return {"compatible": False, "message": str(e)}


def store_line_anchors(base, data):
    text = str(data.get("lrc") or "")
    entries = parse_lrc(text)
    if not any(words for _, words in entries):
        raise HTTPException(400, "В импорте нет времён строк")
    offset, scale = float(data.get("offset", 0)), float(data.get("scale", 1))
    if not (-3600 <= offset <= 3600 and .25 <= scale <= 4):
        raise HTTPException(400, "Сдвиг или масштаб вне допустимого диапазона")
    ident = str(data.get("id") or data.get("lrc_id") or stamp())
    if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?", ident):
        raise HTTPException(400, "Некорректный ID импорта")
    folder = os.path.join(OUT, base, "source")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{base} (Imported Lines {stamp()}-{uuid.uuid4().hex[:8]}).lrc")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    if data.get("chart"):
        with open(path + ".ultrastar.txt", "w", encoding="utf-8") as fh:
            fh.write(str(data["chart"]))
    anchors = {"id": ident, "lrc": text, "offset": offset, "scale": scale,
               "source": str(data.get("source") or "LRC"), "file": os.path.basename(path)}
    save_state(base, lrc_anchors=anchors, alignment_mode="anchors")
    return anchors


@app.post("/api/tracks/{base}/anchors")
def api_store_anchors(base, body: dict):
    track_dir(base)
    return store_line_anchors(base, body)


@app.get("/api/tracks/{base}")
def api_track(base):
    track_dir(base)
    segs = segments(base)
    lang, guessed = language(base)
    first = segs[0]["start_time"] if segs else None
    last = segs[-1]["end_time"] if segs else None
    marks = [os.path.relpath(os.path.join(dp, f), os.path.join(OUT, base))
             for dp, _, fs in os.walk(os.path.join(OUT, base, "lyrics"))
             for f in fs if f.startswith("timing marks") and f.endswith(".json")]
    lb = last_build(base)
    state = load_state(base)
    return {
        "base": base, "stages": stages(base), "state": state,
        "lrc_anchors": saved_lrc_anchors(base, state),
        "anchor_status": anchor_status(base, state),
        "language": lang, "language_guessed": guessed, "slavic": lang in SLAVIC,
        "style": style_of(base), "default_style": DEFAULT_STYLE,
        "styles": [os.path.basename(DEFAULT_STYLE)]
        + sorted(f for f in os.listdir(STYLES) if f.endswith(".json") and f"styles/{f}" != DEFAULT_STYLE),
        "source": os.path.basename(source_mix(base) or ""),
        "cover": next((os.path.join("source", n) for n in sorted(os.listdir(os.path.join(OUT, base, "source")))
                       if n.startswith(f"{base} (Cover)")), "")
        if os.path.isdir(os.path.join(OUT, base, "source")) else "",
        "vocal_stem": os.path.basename(vocal_stem(base) or ""),
        "instrumentals": instrumentals(base),
        "stems": [{**r, "mb": round(os.path.getsize(os.path.join(OUT, base, r["path"])) / 2**20, 1)}
                  for r in list_stems(os.path.join(OUT, base), base,
                                      source=os.path.basename(source_mix(base) or ""))],
        "lines": len(segs), "first_word": first, "last_end": last,
        "has_syllables": has_syllables(base),
        "suggest_force_instrumental": f"0-{first:.1f}" if first and first > 10 else "",
        "marks": sorted(marks), "outputs": outputs(base),
        "last_build_env": lb.get("env", {}), "last_build_args": lb.get("args", {}),
        "sheet": open(sheet_path(base), encoding="utf-8").read()
        if os.path.exists(sheet_path(base)) else "",
        "whisper_draft": os.path.exists(lyr(base, "Whisper draft", ".txt")),
        "qwen_timings": os.path.exists(lyr(base, "Qwen Timings", ".json")),
        "qwen_draft": os.path.exists(lyr(base, "Qwen draft", ".txt")),
        "timing": {"running": bool(EDITORS.existing(base)),
                   "sessions": EDITORS.list()},
        "manual": manual_progress(base),
    }


def manual_progress(base):
    """Explicit sign-off completes the review; otherwise report clicked words."""
    st = load_state(base)
    if st.get("verified_at") and st["verified_at"] >= st.get("align_at", 0):
        total = sum(len(s.get("words", [])) for s in segments(base))
        return {"done": total, "total": total, "pct": 100, "verified": True}
    try:
        with open(lyr(base, "Timing Progress", ".json"), encoding="utf-8") as fh:
            p = json.load(fh)
        return {"done": p["done"], "total": p["total"],
                "pct": round(100 * p["done"] / p["total"]) if p["total"] else 0}
    except (OSError, ValueError, KeyError):
        return None


@app.get("/api/tracks/{base}/gate")
def api_gate(base):
    track_dir(base)
    return {"blocked": gate(base)}


@app.post("/api/tracks/{base}/run/{step}")
async def api_run(base, step, params: dict | None = None):
    track_dir(base)
    if step not in STEPS:
        raise HTTPException(404, f"нет шага {step}")
    if step == "timing":
        pending = next((j for j in JOBS.values() if j.base == base and j.step == step
                        and j.status in ("queued", "running")), None)
        if pending:
            return pending.view()
    job = Job(base, step, TITLES[step], params or {})
    JOBS[job.id] = job
    await QUEUE.put(job)
    return job.view()


@app.post("/api/tracks/{base}/state")
def api_state(base, body: dict):
    track_dir(base)
    allowed = {"artist", "title", "language", "style", "instrumental", "verified"}
    changes = {k: v for k, v in body.items() if k in allowed}
    if "verified" in changes:
        changes["verified_at"] = time.time() if changes.pop("verified") else 0
    return save_state(base, **changes)


@app.post("/api/tracks/{base}/sheet")
def api_sheet(base, body: dict):
    track_dir(base)
    path = sheet_path(base)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        shutil.copy2(path, f"{path}.bak-{stamp()}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body.get("text", "").rstrip() + "\n")
    return {"saved": os.path.basename(path)}


@app.post("/api/tracks/{base}/aegisub-open")
def api_aegisub_open(base):
    track_dir(base)
    path = lyr(base, "Aegisub", ".ass")
    if not os.path.exists(path):
        raise HTTPException(400, "сначала экспорт в Aegisub")
    if not os.environ.get("WSL_DISTRO_NAME"):
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"opened": path}
    win = "\\\\wsl.localhost\\" + os.environ.get("WSL_DISTRO_NAME", "Ubuntu") + \
          path.replace("/", "\\")
    subprocess.Popen(["cmd.exe", "/c", "start", "", win], cwd="/mnt/c",
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"opened": win}


def windows_path(path):
    return "\\\\wsl.localhost\\" + os.environ.get("WSL_DISTRO_NAME", "Ubuntu") + \
        path.replace("/", "\\")


@app.post("/api/tracks/{base}/open-folder")
def api_open_folder(base):
    """The track folder in Windows Explorer (explorer.exe through WSL interop)."""
    d = track_dir(base)
    if not os.environ.get("WSL_DISTRO_NAME"):
        subprocess.Popen(["xdg-open", d], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"opened": d}
    subprocess.Popen(["explorer.exe", windows_path(d)], cwd="/mnt/c",
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"opened": windows_path(d)}



@app.get("/api/apple-library")
async def api_apple_library(q: str = ""):
    try:
        return await asyncio.to_thread(apple_library.search, q)
    except (OSError, ValueError) as e:
        raise HTTPException(400, f"Не удалось прочитать медиатеку Apple: {e}")


def apple_file(item_id):
    try:
        return apple_library.resolve(item_id)
    except (OSError, ValueError) as e:
        raise HTTPException(400, str(e))



@app.get("/api/itunes/search")
def api_itunes_search(q: str, country: str = ""):
    country = (country or apple_library.store_country()).lower()
    if not re.fullmatch(r"[a-z]{2}", country):
        raise HTTPException(400, "Нужен двухбуквенный код страны магазина iTunes")
    if len(q.strip()) < 2:
        return {"country": country, "items": []}
    params = urllib.parse.urlencode(dict(term=q, entity="song", media="music", country=country, limit=25))
    try:
        results = http_json("https://itunes.apple.com/search?" + params, timeout=20).get("results", [])
    except Exception:
        raise HTTPException(502, "Магазин iTunes временно недоступен. Повторите поиск позже.")
    local = apple_library.search(q)["items"]
    words = apple_library.normalize(q).split()
    rows = []
    for row in results:
        if row.get("kind") != "song" or not row.get("trackViewUrl"):
            continue
        hay = apple_library.normalize(row.get("artistName", "") + " " + row.get("trackName", "") + " " + row.get("collectionName", ""))
        if not all(word in hay for word in words):
            continue
        url = urllib.parse.urlparse(row["trackViewUrl"])
        if url.scheme != "https" or url.hostname not in {"music.apple.com", "itunes.apple.com"}:
            continue
        query = dict(urllib.parse.parse_qsl(url.query)); query["app"] = "itunes"
        buy_url = urllib.parse.urlunparse(url._replace(query=urllib.parse.urlencode(query)))
        duration = (row.get("trackTimeMillis") or 0) / 1000
        match = next((x for x in local if x["playable"] and (
            x.get("store_track_id") == row.get("trackId") or (
                apple_library.normalize(x["artist"]) == apple_library.normalize(row.get("artistName", "")) and
                apple_library.normalize(x["title"]) == apple_library.normalize(row.get("trackName", "")) and
                apple_library.normalize(x["album"]) == apple_library.normalize(row.get("collectionName", "")) and
                abs(x["duration"] - duration) <= 2))), None)
        price = row.get("trackPrice")
        rows.append(dict(id=row["trackId"], artist=row.get("artistName", ""), title=row.get("trackName", ""),
                         album=row.get("collectionName", ""), duration=duration, price=price,
                         currency=row.get("currency", ""), buy_url=buy_url,
                         purchasable=isinstance(price, (int, float)) and price >= 0,
                         local=match))
    return {"country": country, "items": rows[:10]}


@app.get("/api/apple-library/{item_id}/audio")
def api_apple_preview(item_id: str):
    path = apple_file(item_id)
    if path.suffix.lower() == ".m4p":
        raise HTTPException(400, "Нужен файл покупки без защиты")
    return FileResponse(path)


async def import_apple_audio(base, item_id):
    path = apple_file(item_id)
    if path.suffix.lower() == ".m4p":
        raise HTTPException(400, "Нужен файл покупки без защиты")
    d = os.path.join(OUT, base)
    os.makedirs(os.path.join(d, "source"), exist_ok=True)
    tag = "Apple Music " + stamp() + "-" + uuid.uuid4().hex[:8]
    src = os.path.join(d, "source", f"{base} ({tag}){path.suffix.lower()}")
    tmp = os.path.join(d, f".{tag}.wav")
    await asyncio.to_thread(shutil.copy2, path, src)
    r = await asyncio.to_thread(subprocess.run,
        ["ffmpeg", "-v", "error", "-y", "-i", src, "-map", "0:a:0", "-vn", "-c:a", "pcm_s16le", tmp],
        capture_output=True, text=True)
    if r.returncode != 0:
        if os.path.exists(tmp):
            os.remove(tmp)  # Only this invocation's incomplete temporary decode.
        raise HTTPException(400, "Apple Music: файл не декодируется. Проверьте скачивание покупки. Прежнее аудио сохранено.")
    # Replace only after decoding succeeds; keep the exact downloaded M4A in source/.
    archive(base, [f"{base} (Original).wav", f"{base} (Original).flac"], "Apple Music " + uuid.uuid4().hex[:8])
    os.replace(tmp, os.path.join(d, f"{base} (Original).wav"))
    save_state(base, audio_from="apple_library", apple_library_id=item_id,
               apple_source_file=os.path.basename(path), audio_import_at=time.time(), verified_at=0)


@app.post("/api/tracks/{base}/audio")
async def api_audio(base, audio: UploadFile | None = File(None),
                    album: str = Form(""), album_track: int = Form(0),
                    library_id: str = Form("")):
    """Add or replace the track's mix. The previous (Original).wav goes to archive/."""
    d = track_dir(base)
    if not (audio and audio.filename) and not (album and album_track) and not library_id:
        raise HTTPException(400, "need_audio")
    os.makedirs(os.path.join(d, "source"), exist_ok=True)
    if library_id:
        if any(j.base == base and j.status in {"running", "queued"} for j in JOBS.values()):
            raise HTTPException(409, "Дождитесь завершения задач этого трека перед заменой аудио")
        await import_apple_audio(base, library_id)
    else:
        archive(base, [f"{base} (Original).wav"], "замена аудио")
        await place_audio(base, audio, album, album_track, f"upload {stamp()}")
    return {"source": f"{base} (Original).wav"}


# ---------------------------------------------------------------- album rips (FLAC + CUE)
# An album is uploaded once into albums/<id>/ and stays there: several songs usually come
# from the same record. tools/cue_track.py does the reading and the cutting.

ALBUMS = os.path.join(ROOT, "albums")


def album_dir(aid):
    path = os.path.join(ALBUMS, aid or "")
    if not re.fullmatch(r"[0-9a-f]{12}", aid or "") or not os.path.isdir(path):
        raise HTTPException(404, "no_album")
    return path


def album_info(aid):
    folder = album_dir(aid)
    with open(os.path.join(folder, "album.json"), encoding="utf-8") as fh:
        info = json.load(fh)
    size = sum(os.path.getsize(os.path.join(folder, n)) for n in os.listdir(folder))
    return {**info, "id": aid, "size_mb": round(size / 2**20)}


def tool_error(r):
    lines = (r.stderr or "").strip().splitlines()
    return lines[-1] if lines else f"код {r.returncode}"


async def place_audio(base, audio, album, album_track, tag):
    """Put the mix in the track folder: the upload (or the track cut from a staged album)
    stays as it is in source/, and (Original).wav, which every tool reads, is made from it."""
    d = os.path.join(OUT, base)
    if album and album_track:
        folder = album_dir(album)
        src = os.path.join(d, "source", f"{base} (album {album} track {int(album_track):02d}).flac")
        r = await asyncio.to_thread(subprocess.run, [PY, os.path.join(TOOLS, "cue_track.py"), "cut",
                                    folder, str(int(album_track)), src], capture_output=True, text=True)
        if r.returncode != 0:
            raise HTTPException(400, f"CUE: {tool_error(r)}")
        save_state(base, album=album, album_track=int(album_track))
    else:
        ext = os.path.splitext(audio.filename or "")[1].lower() or ".bin"
        src = os.path.join(d, "source", f"{base} ({tag}){ext}")
        with open(src, "wb") as fh:
            await asyncio.to_thread(shutil.copyfileobj, audio.file, fh)
    r = await asyncio.to_thread(subprocess.run, ["ffmpeg", "-v", "error", "-y", "-i", src, "-vn",
                                os.path.join(d, f"{base} (Original).wav")], capture_output=True, text=True)
    if r.returncode != 0:
        raise HTTPException(400, f"ffmpeg не прочитал файл: {r.stderr[-300:]}")


@app.post("/api/albums")
async def api_album_upload(files: list[UploadFile] = File(...)):
    """Stage an album rip: its .cue and the audio file(s) the sheet names."""
    names = [os.path.basename(f.filename or "") for f in files]
    if sum(n.lower().endswith(".cue") for n in names) != 1:
        raise HTTPException(400, "album_need_cue")
    tmp = os.path.join(ALBUMS, "incoming-" + uuid.uuid4().hex)
    os.makedirs(tmp)
    try:
        for f, n in zip(files, names):
            with open(os.path.join(tmp, n), "wb") as fh:
                await asyncio.to_thread(shutil.copyfileobj, f.file, fh)
        r = await asyncio.to_thread(subprocess.run, [PY, os.path.join(TOOLS, "cue_track.py"), "list", tmp],
                                    capture_output=True, text=True)
        if r.returncode != 0:
            raise HTTPException(400, f"CUE: {tool_error(r)}")
        # the same rip uploaded again lands on the same id instead of a second copy
        h = hashlib.sha1()
        for n in sorted(names):
            p = os.path.join(tmp, n)
            h.update(n.encode() + str(os.path.getsize(p)).encode())
            if n.lower().endswith(".cue"):
                with open(p, "rb") as fh:
                    h.update(fh.read())
        aid = h.hexdigest()[:12]
        dest = os.path.join(ALBUMS, aid)
        if not os.path.isdir(dest):
            with open(os.path.join(tmp, "album.json"), "w", encoding="utf-8") as fh:
                json.dump({**json.loads(r.stdout), "files": names, "uploaded_at": time.time()},
                          fh, ensure_ascii=False, indent=2)
            os.rename(tmp, dest)
    finally:
        if os.path.isdir(tmp):
            shutil.rmtree(tmp)
    return album_info(aid)


@app.get("/api/albums")
def api_albums():
    if not os.path.isdir(ALBUMS):
        return []
    out = [album_info(a) for a in os.listdir(ALBUMS)
           if re.fullmatch(r"[0-9a-f]{12}", a) and os.path.exists(os.path.join(ALBUMS, a, "album.json"))]
    return sorted(out, key=lambda a: -a.get("uploaded_at", 0))


@app.delete("/api/albums/{aid}")
def api_album_delete(aid):
    """Only the staged copy goes; tracks already cut keep theirs in source/."""
    shutil.rmtree(album_dir(aid))
    return {"ok": True}


@app.get("/api/timing/sessions")
def api_timing_sessions():
    rows = EDITORS.list()
    for job in JOBS.values():
        if job.step == "timing" and job.status in ("queued", "running") and not any(r["base"] == job.base for r in rows):
            rows.append({"slot": None, "port": None, "base": job.base,
                         "status": "queued", "job": job.id})
    return rows


@app.post("/api/tracks/{base}/timing-session")
async def api_timing_open(base):
    track_dir(base)
    row = EDITORS.existing(base)
    if row:
        return {"session": EDITORS.view(row)}
    return {"job": await api_run(base, "timing", {})}


@app.delete("/api/timing/sessions/{port}")
def api_timing_close(port: int):
    try:
        closed = EDITORS.close(port)
    except KeyError:
        raise HTTPException(404, "Нет такого слота редактора")
    for job in JOBS.values():
        if job.step == "timing" and job.base == closed["base"] and job.status in ("queued", "running"):
            api_cancel(job.id)
    return closed


@app.get("/api/tracks/{base}/file")
def api_file(base, path: str):
    d = track_dir(base)
    full = os.path.realpath(os.path.join(d, path))
    if not full.startswith(d + os.sep) or not os.path.isfile(full):
        raise HTTPException(404, "нет файла")
    return FileResponse(full, filename=os.path.basename(full))


@app.get("/api/jobs")
def api_jobs():
    return sorted((j.view() for j in JOBS.values()), key=lambda v: v["created"], reverse=True)


@app.post("/api/jobs/{jid}/cancel")
def api_cancel(jid):
    job = JOBS.get(jid)
    if not job:
        raise HTTPException(404)
    job.cancelled = True
    if job.proc and job.proc.returncode is None:
        os.killpg(job.proc.pid, signal.SIGTERM)
    if job.status == "queued":
        job.status = "cancelled"
    return job.view()


@app.get("/api/jobs/{jid}/stream")
async def api_stream(jid):
    job = JOBS.get(jid)
    if not job:
        raise HTTPException(404)

    async def gen():
        sent = 0
        while True:
            lines = job.lines
            while sent < len(lines):
                yield f"data: {json.dumps({'line': lines[sent]}, ensure_ascii=False)}\n\n"
                sent += 1
            state = {k: getattr(job, k) for k in ("status", "progress", "result", "phases",
                                                  "phase_i", "kind", "eta", "started")}
            yield f"data: {json.dumps(state, ensure_ascii=False)}\n\n"
            if job.status in ("done", "failed", "cancelled") and sent >= len(job.lines):
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(gen(), media_type="text/event-stream")


# ---------------------------------------------------------------- new track

TRANSLIT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                    "a b v g d e yo zh z i y k l m n o p r s t u f kh ts ch sh shch  y  e yu ya".split(" ")))


def folder_name(artist, title):
    """'Artist - Title' in Latin, the way the existing folders are named."""
    def tr(s):
        out = []
        for c in s:
            low = c.lower()
            if low in TRANSLIT:
                t = TRANSLIT[low]
                out.append(t.capitalize() if c != low and t else t)
            else:
                out.append(c)
        s = "".join(out)
        s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
        return re.sub(r'[\\/:*?"<>|]', "", s).strip()
    return f"{tr(artist)} - {tr(title)}"


@app.get("/api/artists")
def api_artists():
    """Artists of the tracks already made, most tracks first - the artist fields suggest
    from this. A folder counts under its Latin folder name and, if the site made it, under
    the name as typed (Cyrillic stays Cyrillic)."""
    count = {}
    for d in os.listdir(OUT):
        if " - " not in d or not os.path.isdir(os.path.join(OUT, d)):
            continue
        names = {d.split(" - ", 1)[0].strip(), (load_state(d).get("artist") or "").strip()} - {""}
        for n in names:
            count[n] = count.get(n, 0) + 1
    return [n for n, _ in sorted(count.items(), key=lambda x: (-x[1], x[0].lower()))]


@app.get("/api/name")
def api_name(artist: str, title: str):
    base = folder_name(artist, title)
    return {"base": base, "exists": os.path.isdir(os.path.join(OUT, base))}


@app.post("/api/tracks")
async def api_create(artist: str = Form(...), title: str = Form(...),
                     language: str = Form(""), lyrics: str = Form(""),
                     lrc: str = Form(""), lrc_id: str = Form(""),
                     anchor_source: str = Form("LRC"), anchor_chart: str = Form(""),
                     audio_url: str = Form(""), cover_url: str = Form(""),
                     audio: UploadFile | None = File(None),
                     album: str = Form(""), album_track: int = Form(0),
                     library_id: str = Form(""),
                     cover: UploadFile | None = File(None)):
    """A new track from an uploaded file, a track of a staged album, or an audio URL found
    by the search (or pasted). The cover is a URL or a file (picked or pasted).

    With a URL the download is a queued job, so whatever follows (LRCLIB timing) is queued
    after it and finds the audio in place.
    """
    has_file = (audio is not None and bool(audio.filename)) or bool(album and album_track) or bool(library_id)
    if not has_file and not audio_url:
        raise HTTPException(400, "need_audio")
    if album:
        album_dir(album)
    base = folder_name(artist, title)
    d = os.path.join(OUT, base)
    if os.path.exists(d):
        raise HTTPException(409, f"трек «{base}» уже есть")
    os.makedirs(os.path.join(d, "source"))
    os.makedirs(os.path.join(d, "lyrics"))
    if library_id:
        await import_apple_audio(base, library_id)
    elif has_file:
        await place_audio(base, audio, album, album_track, "upload")
    if lyrics.strip():
        with open(sheet_path(base), "w", encoding="utf-8") as fh:
            fh.write(lyrics.rstrip() + "\n")
    save_state(base, artist=artist, title=title, language=language,
               created_at=time.time())
    if cover_url or (cover is not None and cover.filename):
        try:
            await api_cover_save(base, url=cover_url, image=cover)
        except HTTPException:
            pass            # a missing cover never blocks a new track; it can be picked later
    first = None
    if not has_file:
        job = Job(base, "fetch_audio", TITLES["fetch_audio"], {"url": audio_url})
        JOBS[job.id] = job
        await QUEUE.put(job)
        first = job.id
    if lrc.strip():
        # Import is storage only. Timing mode is an explicit choice on the Timing page.
        store_line_anchors(base, {"lrc": lrc, "lrc_id": lrc_id, "source": anchor_source, "chart": anchor_chart})
    return {"base": base, "job": first}


@app.get("/api/lyrics/search")
def api_lyrics_search(artist: str, title: str):
    """LRCLIB: plain and synced text. Synced gives line times only, never word times."""
    q = urllib.parse.urlencode({"artist_name": artist, "track_name": title})
    req = urllib.request.Request(f"https://lrclib.net/api/search?{q}",
                                 headers={"User-Agent": "bowie-karaoke-local/1.0"})
    try:
        rows = json.load(urllib.request.urlopen(req, timeout=15))
    except Exception as e:
        raise HTTPException(502, f"LRCLIB не ответил: {e}")
    return [{"id": r.get("id"), "artist": r.get("artistName"), "title": r.get("trackName"),
             "album": r.get("albumName"), "duration": r.get("duration"),
             "plain": r.get("plainLyrics") or "", "synced": bool(r.get("syncedLyrics")),
             "lrc": r.get("syncedLyrics") or ""}
            for r in rows[:15]]



@app.get("/api/lyricdown/search")
def api_lyricdown_search(artist: str = "", title: str = ""):
    try:
        return lyricdown.search(artist, title)
    except Exception as e:
        raise HTTPException(502, f"LyricDown не ответил: {type(e).__name__}")


@app.get("/api/lyricdown/lyrics")
def api_lyricdown_lyrics(path: str):
    try:
        return lyricdown.lyrics(path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"LyricDown не ответил: {type(e).__name__}")


@app.get("/api/settings/usdb")
def api_usdb_settings():
    c = USDB.creds()
    return {"user": c.get("user", ""), "has_password": bool(c.get("password"))}


@app.post("/api/settings/usdb")
def api_usdb_save(body: dict):
    c = USDB.creds()
    c["user"] = body.get("user", c.get("user", "")).strip()
    if body.get("password"):
        c["password"] = body["password"]
    os.makedirs(CONF, mode=0o700, exist_ok=True)
    with open(USDB_CREDS, "w", encoding="utf-8") as fh:
        json.dump(c, fh)
    os.chmod(USDB_CREDS, 0o600)
    USDB.reset()
    USDB.login()          # raises 401 with a code the page shows if the login is wrong
    return {"ok": True, "user": c["user"]}


@app.get("/api/usdb/search")
def api_usdb_search(artist: str = "", title: str = ""):
    try:
        return USDB.search(artist, title)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"USDB: {e}")



@app.get("/api/usdb/{song_id}/lyrics")
def api_usdb_plain(song_id: int):
    from usdb_import import parse, words_of
    try:
        text = USDB.txt(song_id)
        head, lines = parse(text)
        words = [words_of(line) for line in lines]
        lrc = "\n".join(f"[{int(line[0]['start']//60):02d}:{line[0]['start']%60:06.3f}]" + " ".join(w["text"] for w in line) for line in words if line)
        return {"plain": "\n".join(" ".join(w["text"] for w in line) for line in words), "lrc": lrc, "chart": text, "synced": True}
    except HTTPException:
        raise
    except (Exception, SystemExit) as e:
        raise HTTPException(502, f"USDB: не удалось прочитать текст ({type(e).__name__})")


@app.post("/api/usdb/create")
async def api_usdb_create(song_id: int = Form(...), artist: str = Form(""),
                          title: str = Form(""), language: str = Form(""),
                          attach: str = Form(""), model: str = Form(""),
                          audio: UploadFile | None = File(None),
                          album: str = Form(""), album_track: int = Form(0),
                          library_id: str = Form(""),
                          own_audio_url: str = Form("", alias="audio_url"),
                          own_cover_url: str = Form("", alias="cover_url"),
                          cover: UploadFile | None = File(None)):
    """Start a track from a USDB chart. With attach, an existing folder is used as is.

    Audio and cover the user chose elsewhere (search, file, album, clipboard) win over the
    links in the chart."""
    txt = await asyncio.to_thread(USDB.txt, song_id)
    head, audio_url, cover_url = usdb_meta(txt)
    try:
        info = await asyncio.to_thread(USDB.detail, song_id)
    except Exception:
        info = {"cover": None, "youtube": []}
    if not audio_url and info["youtube"]:
        audio_url = f"https://www.youtube.com/watch?v={info['youtube'][0]}"
    audio_url = own_audio_url or audio_url
    cover_url = cover_url or info["cover"]
    own_cover = bool(own_cover_url or (cover is not None and cover.filename))
    base = folder_name(artist or head.get("ARTIST", ""), title or head.get("TITLE", ""))
    d = os.path.join(OUT, base)
    if os.path.exists(d) and not attach:
        raise HTTPException(409, f"exists:{base}")
    for sub in ("source", "lyrics"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    txt_path = os.path.join(d, "source", f"{base} (USDB {song_id}).txt")
    with open(txt_path, "w", encoding="utf-8") as fh:
        fh.write(txt)
    if library_id:
        await import_apple_audio(base, library_id)
    elif (audio is not None and audio.filename) or (album and album_track):
        await place_audio(base, audio, album, album_track, "upload")
    if not source_mix(base) and not audio_url:
        raise HTTPException(400, "usdb_no_audio")
    save_state(base, artist=artist or head.get("ARTIST", ""), title=title or head.get("TITLE", ""),
               usdb_id=song_id, usdb_audio=audio_url, usdb_cover=cover_url,
               **({"language": language} if language else {}))
    if own_cover:
        try:
            await api_cover_save(base, url=own_cover_url, image=cover)
        except HTTPException:
            own_cover = False       # fall back to the chart's cover
    job = Job(base, "usdb", TITLES["usdb"],
              {"txt": txt_path, "audio_url": audio_url, "cover_url": None if own_cover else cover_url,
               "model": model or SEP_DEFAULT})
    JOBS[job.id] = job
    await QUEUE.put(job)
    return {"base": base, "job": job.id, "audio_url": audio_url, "cover_url": cover_url}


def http_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "DumontKaraokeMaker/1.0 (local)"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


@app.get("/api/audio/search")
def api_audio_search(q: str, n: int = 6, expect: float = 0):
    """Audio candidates with what is known before downloading anything.

    yt-dlp resolves each hit's formats, so the best audio-only stream can be described:
    codec, bitrate, sample rate, channels, size. YouTube tops out at ~130-160 kbps Opus or
    128 kbps AAC - lossy either way; nothing lossless is on offer there. SoundCloud search
    only yields 30-second previews without a login, so previews are dropped. Sorted:
    official uploads, then the duration closest to `expect` (the length LRCLIB/USDB give
    for the version the timing was made for), then bitrate.
    """
    def run(prefix, k):
        r = subprocess.run([os.path.join(BIN, "yt-dlp"), "-J", "--no-warnings", f"{prefix}{k}:{q}"],
                           capture_output=True, text=True, timeout=150)
        return json.loads(r.stdout).get("entries", []) if r.returncode == 0 and r.stdout else []

    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(2) as pool:
        yt, sc = pool.submit(run, "ytsearch", n), pool.submit(run, "scsearch", 3)
        entries = [("YouTube", e) for e in yt.result()] + [("SoundCloud", e) for e in sc.result()]
    rows = []
    for source, e in entries:
        audio = [f for f in e.get("formats") or []
                 if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")
                 and "preview" not in (f.get("format_id") or "")]
        if not audio:
            continue
        best = max(audio, key=lambda f: (f.get("abr") or f.get("tbr") or 0))
        size = best.get("filesize") or best.get("filesize_approx")
        channel = e.get("channel") or e.get("uploader") or ""
        dur = e.get("duration")
        rows.append({
            "source": source, "id": e.get("id"), "title": e.get("title"), "channel": channel,
            "url": e.get("webpage_url") or e.get("original_url"),
            "official": channel.endswith(" - Topic"), "verified": bool(e.get("channel_is_verified")),
            "duration": dur, "delta": round(dur - expect, 1) if dur and expect else None,
            "codec": best.get("acodec"), "kbps": round(best.get("abr") or best.get("tbr") or 0),
            "hz": best.get("asr"), "ch": best.get("audio_channels"),
            "mb": round(size / 2**20, 1) if size else None,
            "album": e.get("album"), "year": e.get("release_year") or (e.get("upload_date") or "")[:4],
            "uploaded": e.get("upload_date"), "views": e.get("view_count"),
            "thumb": f"https://i.ytimg.com/vi/{e.get('id')}/mqdefault.jpg" if source == "YouTube" else e.get("thumbnail"),
        })
    rows.sort(key=lambda r: (not r["official"], abs(r["delta"]) if r["delta"] is not None else 99,
                             -(r["kbps"] or 0)))
    return rows


@app.get("/api/cover/search")
def api_cover_search(artist: str, title: str):
    """Album art from iTunes (up to 3000 px), Deezer (1000 px) and Cover Art Archive.

    Each source fails on its own: one being down (MusicBrainz often answers 503) must not
    hide the others.
    """
    out, errors = [], []
    term = urllib.parse.quote(f"{artist} {title}")
    try:
        for r in http_json(f"https://itunes.apple.com/search?term={term}&entity=song&limit=8")["results"]:
            art = r.get("artworkUrl100") or ""
            if art:
                out.append({"source": "iTunes", "album": r.get("collectionName"), "artist": r.get("artistName"),
                            "year": (r.get("releaseDate") or "")[:4], "preview": art.replace("100x100", "300x300"),
                            "url": art.replace("100x100bb", "3000x3000bb"), "size": "до 3000 px"})
    except Exception as e:
        errors.append(f"iTunes: {e}")
    try:
        for r in http_json(f"https://api.deezer.com/search?q={term}&limit=8").get("data", []):
            al = r.get("album") or {}
            if al.get("cover_xl"):
                out.append({"source": "Deezer", "album": al.get("title"), "artist": (r.get("artist") or {}).get("name"),
                            "year": "", "preview": al.get("cover_medium"), "url": al["cover_xl"], "size": "1000 px"})
    except Exception as e:
        errors.append(f"Deezer: {e}")
    try:
        q = urllib.parse.quote(f'artist:"{artist}" AND recording:"{title}"')
        for r in http_json(f"https://musicbrainz.org/ws/2/release/?query={q}&fmt=json&limit=5")["releases"]:
            out.append({"source": "Cover Art Archive", "album": r.get("title"),
                        "artist": artist, "year": (r.get("date") or "")[:4],
                        "preview": f"https://coverartarchive.org/release/{r['id']}/front-250",
                        "url": f"https://coverartarchive.org/release/{r['id']}/front", "size": "оригинал"})
    except Exception as e:
        errors.append(f"MusicBrainz: {e}")
    seen, uniq = set(), []
    for c in out:                      # the same album turns up once per song hit
        key = (c["source"], c["url"])
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    return {"covers": uniq, "errors": errors}


@app.post("/api/tracks/{base}/cover")
async def api_cover_save(base, url: str = Form(""), image: UploadFile | None = File(None)):
    """Save the chosen cover as source/<track> (Cover).<ext>; an earlier one goes to archive/."""
    d = track_dir(base)
    os.makedirs(os.path.join(d, "source"), exist_ok=True)
    if image is not None and image.filename:
        data, ext = await image.read(), os.path.splitext(image.filename)[1].lower() or ".jpg"
    elif url:
        req = urllib.request.Request(url, headers={"User-Agent": "DumontKaraokeMaker/1.0 (local)"})
        try:
            resp = await asyncio.to_thread(lambda: urllib.request.urlopen(req, timeout=30))
            data = resp.read()
        except Exception as e:
            raise HTTPException(502, f"обложку не скачать: {e}")
        ctype = resp.headers.get("Content-Type", "")
        ext = ".png" if "png" in ctype else ".webp" if "webp" in ctype else ".jpg"
    else:
        raise HTTPException(400, "нет ни ссылки, ни файла")
    old = [os.path.join("source", n) for n in os.listdir(os.path.join(d, "source"))
           if n.startswith(f"{base} (Cover)")]
    archive(base, old, "замена обложки")
    name = f"{base} (Cover){ext}"
    with open(os.path.join(d, "source", name), "wb") as fh:
        fh.write(data)
    save_state(base, cover=os.path.join("source", name), cover_url=url or "upload")
    return {"cover": os.path.join("source", name), "kb": len(data) // 1024}


@app.post("/api/tracks/{base}/fetch-audio")
async def api_fetch_audio(base, body: dict):
    track_dir(base)
    job = Job(base, "fetch_audio", TITLES["fetch_audio"], {"url": body["url"]})
    JOBS[job.id] = job
    await QUEUE.put(job)
    return job.view()


def tail(path, n):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read().splitlines()[-n:]
    except OSError:
        return []


@app.post("/api/tracks/{base}/report")
def api_report(base, body: dict | None = None):
    """Everything needed to help with this track, in one Markdown file in its logs/.

    Written for whoever picks the problem up - Claude or a person: what the track has,
    why the build is or isn't allowed, what was run and how it ended, the tails of the
    latest logs, and which version of the code did it. The operator's note goes first.
    """
    d = track_dir(base)
    note = (body or {}).get("note", "").strip()
    git = subprocess.run(["git", "-C", ROOT, "log", "-1", "--format=%h %cd", "--date=short"],
                         capture_output=True, text=True).stdout.strip()
    dirty = len(subprocess.run(["git", "-C", ROOT, "status", "--porcelain"],
                               capture_output=True, text=True).stdout.splitlines())
    hist = tail(os.path.join(d, "logs", "history.jsonl"), 25)
    logs = sorted((n for n in os.listdir(os.path.join(d, "logs")) if n.startswith("web ")),
                  reverse=True)[:3] if os.path.isdir(os.path.join(d, "logs")) else []
    tsl = sorted(n for n in os.listdir(os.path.join(d, "logs"))
                 if n.startswith("timing_server")) if os.path.isdir(os.path.join(d, "logs")) else []
    files = []
    for sub in ("", "lyrics", "stems", "source"):
        p = os.path.join(d, sub)
        if os.path.isdir(p):
            for n in sorted(os.listdir(p)):
                if os.path.isfile(os.path.join(p, n)) and ".bak-" not in n:
                    files.append(f"{os.path.join(sub, n)}  ({os.path.getsize(os.path.join(p, n)) // 1024} КБ, "
                                 f"{datetime.fromtimestamp(mtime(os.path.join(p, n))):%d.%m %H:%M})")
    lines = [f"# Отчёт по треку: {base}", "",
             f"Создан {datetime.now():%d.%m.%Y %H:%M} на сайте Dumont Karaoke Maker "
             f"(~/karaoke-gen/webapp). Код: {git or '?'}, незакоммиченных файлов: {dirty}.", ""]
    if note:
        lines += ["## Что случилось (со слов оператора)", "", note, ""]
    lines += ["## Состояние", "", "```json",
              json.dumps({"stages": stages(base), "state": load_state(base),
                          "language": language(base)[0], "style": style_of(base),
                          "gate": [w["text"] for w in gate(base)]}, ensure_ascii=False, indent=1),
              "```", "", "## Файлы", ""] + [f"- {f}" for f in files] + \
            ["", "## Последние задачи (logs/history.jsonl)", "", "```"] + hist + ["```", ""]
    for n in logs:
        lines += [f"## Хвост журнала logs/{n}", "", "```"] + tail(os.path.join(d, "logs", n), 60) + ["```", ""]
    if tsl:
        lines += [f"## Хвост logs/{tsl[-1]}", "", "```"] + tail(os.path.join(d, "logs", tsl[-1]), 30) + ["```", ""]
    lines += ["## Журнал сервера сайта (logs/web_server.log)", "", "```"] + \
             [l for l in tail(os.path.join(ROOT, "logs", "web_server.log"), 80)
              if "GET /api/jobs" not in l][-30:] + ["```", ""]
    path = os.path.join(d, "logs", f"report {stamp()}.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return {"path": os.path.relpath(path, d), "linux": path, "windows": windows_path(path),
            "text": "\n".join(lines)}


# ---------------------------------------------------------------- design: style, title, end card
#
# The look of a track lives in its style file and nowhere else. The design tab edits a
# working copy in the browser and writes it back here. A style that other tracks also use
# is never edited in place: the track gets its own copy first, so restyling one song
# cannot quietly restyle another.

ASSETS = os.path.join(ROOT, "assets")
import karaoke_gen as _karaoke_package
FONT_DIRS = [os.path.join(ROOT, "fonts"),
             os.path.join(os.path.dirname(_karaoke_package.__file__), "lyrics_transcriber", "output", "fonts")]
FONT_EXT = (".ttf", ".otf", ".ttc")
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")
PREVIEW_DIR = "/tmp/dumont-preview"


def all_fonts():
    """Every font the renderer can see, by file name; fonts/ wins over site-packages."""
    seen = {}
    for d in FONT_DIRS:
        if not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            if n.lower().endswith(FONT_EXT) and n not in seen:
                seen[n] = os.path.join(d, n)
    return seen


_FONT_NAMES = {}


def font_family(path):
    """The family name libass matches on - the file name is not it. That is name 1: FreeType (and so PIL)
    prefers the typographic name 16 where there is one ("Oswald" for Oswald SemiBold, "Teko" for Teko Light),
    and libass, asked for that, quietly falls back to DejaVu Sans."""
    key = (path, mtime(path))
    if key not in _FONT_NAMES:
        try:
            from fontTools.ttLib import TTFont
            f = TTFont(path, fontNumber=0, lazy=True)
            fam, sub = f["name"].getDebugName(1), f["name"].getDebugName(2) or ""
            f.close()
            if not fam:
                raise ValueError
        except Exception:
            try:
                from PIL import ImageFont
                fam, sub = ImageFont.truetype(path, 20).getname()
            except Exception:
                fam, sub = os.path.splitext(os.path.basename(path))[0], ""
        _FONT_NAMES[key] = (fam, sub)
    return _FONT_NAMES[key]


def fonts_dir():
    """One folder of links to every font, because libass takes a single fontsdir."""
    d = os.path.join(PREVIEW_DIR, "fonts")
    os.makedirs(d, exist_ok=True)
    for n, p in all_fonts().items():
        link = os.path.join(d, n)
        if not os.path.lexists(link):
            os.symlink(p, link)
    return d


_FONT_CYR = {}


def font_cyrillic(path):
    """True when the font draws the whole Russian alphabet - a few odd letters are not enough."""
    key = (path, mtime(path))
    if key not in _FONT_CYR:
        try:
            from fontTools.ttLib import TTFont
            f = TTFont(path, fontNumber=0, lazy=True)
            cmap = f.getBestCmap() or {}
            f.close()
            _FONT_CYR[key] = all(c in cmap for c in range(0x410, 0x450))
        except Exception:
            _FONT_CYR[key] = False
    return _FONT_CYR[key]


_FONT_BOLD = {}


def font_bold(path):
    """True when the font looks heavy. The declared weight lies (AlegreyaBlack and ArchivoXB say 400),
    so the stem is measured: median ink run across the middle of "HOI" against the cap height.
    0.19 and up reads bold (PT Sans Bold 0.19, Roboto 700 0.20; Arial 0.13, Georgia 0.16); a declared
    600+ counts too, for the condensed bolds whose stems are thin against their tall caps."""
    key = (path, mtime(path))
    if key not in _FONT_BOLD:
        bold = False
        try:
            from fontTools.ttLib import TTFont
            f = TTFont(path, fontNumber=0, lazy=True)
            bold = "OS/2" in f and f["OS/2"].usWeightClass >= 600
            f.close()
        except Exception:
            pass
        if not bold:
            try:
                import numpy as np
                from PIL import Image, ImageDraw, ImageFont
                im = Image.new("L", (1400, 400), 0)
                ImageDraw.Draw(im).text((20, 50), "HOI", font=ImageFont.truetype(path, 200), fill=255)
                a = np.array(im) > 128
                ys = np.where(a.any(1))[0]
                row = a[(ys[0] + ys[-1]) // 2].astype(np.int8)
                edges = np.flatnonzero(np.diff(np.concatenate(([0], row, [0]))))
                runs = edges[1::2] - edges[::2]
                bold = len(runs) > 0 and float(np.median(runs)) / (ys[-1] - ys[0] + 1) >= 0.19
            except Exception:
                pass
        _FONT_BOLD[key] = bool(bold)
    return _FONT_BOLD[key]


_FONT_META = {}
# weight words as they trail family names: "Alegreya Black", "Roboto Slab XB", "Montserrat Thin"
WEIGHT_WORDS = {"thin": 100, "hairline": 100, "extralight": 200, "ultralight": 200, "light": 300,
                "regular": 400, "normal": 400, "book": 400, "medium": 500, "semibold": 600, "demibold": 600,
                "sb": 600, "bold": 700, "extrabold": 800, "ultrabold": 800, "xb": 800, "black": 900, "heavy": 900}


def font_meta(path):
    """One family, many weights: the family as the picker groups it, this file's weight and, for a variable
    font, its weight range and named weights. The declared weight is trusted only when it is not 400
    (Alegreya Black says 400, the name knows better); the Montserrat cuts are named "Montserrat Thin" but
    declare 700/800/900 and carry the real family in name 16."""
    key = (path, mtime(path))
    if key not in _FONT_META:
        meta = {"group": os.path.splitext(os.path.basename(path))[0], "weight": 400}
        try:
            from fontTools.ttLib import TTFont
            f = TTFont(path, fontNumber=0, lazy=True)
            nm = f["name"]
            n1, n2, n16 = (nm.getDebugName(i) or "" for i in (1, 2, 16))
            words = (n16 or n1).split()
            said = None
            while len(words) > 1 and (words[-1].lower() in WEIGHT_WORDS or re.fullmatch(r"[1-9]00", words[-1])):
                w = words.pop()
                said = said or WEIGHT_WORDS.get(w.lower(), int(w) if w.isdigit() else None)
            said = said or WEIGHT_WORDS.get(n2.replace(" ", "").lower())
            declared = f["OS/2"].usWeightClass if "OS/2" in f else 400
            meta["group"] = " ".join(words)
            meta["glyphs"] = len(f.getGlyphOrder())
            meta["weight"] = declared if declared not in (0, 400) else (said or 400)
            if "fvar" in f:
                ax = next((a for a in f["fvar"].axes if a.axisTag == "wght"), None)
                if ax:
                    meta["weight"] = int(ax.defaultValue)
                    meta["wrange"] = [int(ax.minValue), int(ax.maxValue)]
                    meta["inst"] = sorted({int(i.coordinates["wght"]) for i in f["fvar"].instances if "wght" in i.coordinates})
            f.close()
        except Exception:
            pass
        _FONT_META[key] = meta
    return _FONT_META[key]


def font_dups(rows):
    """The same family at the same weight twice (Montserrat-900 = Montserrat-Black, two Antons): the picker
    shows one, the most used, then the fuller (ArchivoBlack.ttf is a 161-glyph cut of the 426-glyph
    ArchivoBlack-Regular), then fonts/, then the shorter name. Hidden files still work where named."""
    best = {}
    for r in rows:
        if r.get("wrange"):
            continue
        k = (r["group"].lower(), r["weight"])
        rank = (-r["uses"], -r.get("glyphs", 0), not r["own"], len(r["file"]), r["file"])
        if k not in best or rank < best[k][0]:
            best[k] = (rank, r["file"])
    for r in rows:
        k = (r["group"].lower(), r["weight"])
        r["dup"] = not r.get("wrange") and best[k][1] != r["file"]
    return rows


def font_usage(files):
    """How many style files and title cards use each font; one document counts once."""
    names = set(files)
    docs = []
    if os.path.isdir(STYLES):
        docs += [os.path.join(STYLES, n) for n in os.listdir(STYLES) if n.endswith(".json")]
    if os.path.isdir(OUT):
        docs += [os.path.join(OUT, n, "web_state.json") for n in os.listdir(OUT)]
    use = {}

    def walk(v, found):
        if isinstance(v, dict):
            for x in v.values():
                walk(x, found)
        elif isinstance(v, list):
            for x in v:
                walk(x, found)
        elif isinstance(v, str) and v.lower().endswith(FONT_EXT):
            b = os.path.basename(v)
            if b in names:
                found.add(b)

    for d in docs:
        try:
            with open(d, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            continue
        found = set()
        walk(data, found)
        for b in found:
            use[b] = use.get(b, 0) + 1
    return use


@app.get("/api/fonts")
def api_fonts():
    fonts = all_fonts()
    use = font_usage(fonts)
    rows = []
    for n, p in fonts.items():
        fam, sub = font_family(p)
        rows.append({"file": n, "path": p, "family": fam, "sub": sub,
                     "own": p.startswith(FONT_DIRS[0] + os.sep),
                     "bold": font_bold(p), "cyr": font_cyrillic(p), "uses": use.get(n, 0), **font_meta(p)})
    return sorted(font_dups(rows), key=lambda r: (r["group"].lower(), r["weight"]))


@app.get("/api/fonts/file")
def api_font_file(name: str):
    p = all_fonts().get(os.path.basename(name))
    if not p:
        raise HTTPException(404, "нет шрифта")
    return FileResponse(p)


@app.post("/api/fonts")
async def api_font_upload(font: UploadFile = File(...)):
    name = os.path.basename(font.filename or "")
    if not name.lower().endswith(FONT_EXT):
        raise HTTPException(400, "нужен .ttf или .otf")
    os.makedirs(FONT_DIRS[0], exist_ok=True)
    dest = os.path.join(FONT_DIRS[0], name)
    if os.path.exists(dest):
        raise HTTPException(409, f"{name} уже есть")
    with open(dest, "wb") as fh:
        fh.write(await font.read())
    fam, sub = font_family(dest)
    return {"file": name, "path": dest, "family": fam, "sub": sub, "own": True,
            "bold": font_bold(dest), "cyr": font_cyrillic(dest), "uses": 0, "dup": False, **font_meta(dest)}


def read_style(rel):
    p = os.path.join(ROOT, rel) if rel else ""
    if p and os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def cover_file(base, style):
    """The track's own cover, else the sleeve its style recipe names (older tracks)."""
    src = os.path.join(OUT, base, "source")
    if os.path.isdir(src):
        for n in sorted(os.listdir(src)):
            if n.startswith(f"{base} (Cover)"):
                return os.path.join(src, n)
    # older tracks keep the sleeve in assets/, named in the recipe or after the title card
    text = json.dumps(style, ensure_ascii=False)
    names = re.findall(r"assets/([\w\-]+_cover\.(?:png|jpe?g|webp))", text)
    names += [re.sub(r"_title\w*\.png$", "_cover", n) + ext
              for n in re.findall(r"assets/([\w\-]+_title\w*\.png)", text)
              for ext in (".png", ".jpg", ".jpeg", ".webp")]
    for n in names:
        if os.path.exists(os.path.join(ASSETS, n)):
            return os.path.join(ASSETS, n)
    return ""


def tracks_on_style(rel):
    return [n for n in os.listdir(OUT) if os.path.isdir(os.path.join(OUT, n))
            and not n.startswith(".") and n not in ("logs", "staging") and style_of(n) == rel]


def own_style_name(base):
    stem = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    stem = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_") or "track"
    rel, i = f"styles/{stem}.json", 2
    while os.path.exists(os.path.join(ROOT, rel)):
        rel, i = f"styles/{stem}_{i}.json", i + 1
    return rel


@app.get("/api/tracks/{base}/design")
def api_design(base):
    track_dir(base)
    rel = style_of(base)
    # no style yet: the page opens on the default; the track's own copy is written on the first save
    style = read_style(rel) if rel else default_style()
    return {"style_path": rel, "style": style,
            "shared_with": [n for n in tracks_on_style(rel) if n != base] if rel else [],
            "cover": bool(cover_file(base, style)),
            "has_title": os.path.exists(os.path.join(OUT, base, f"{base} (Title).png")),
            "title_card": load_state(base).get("title_card"),
            # the names as typed (Cyrillic stays Cyrillic); the folder name is the Latin one
            "artist": load_state(base).get("artist") or "", "title": load_state(base).get("title") or "",
            "assets": [n for n in sorted(os.listdir(ASSETS)) if n.lower().endswith(IMG_EXT)]
            if os.path.isdir(ASSETS) else [],
            "subs_stale": bool(rel) and os.path.exists(karaoke_ass(base))
            and mtime(karaoke_ass(base)) < mtime(os.path.join(ROOT, rel))}


@app.get("/api/tracks/{base}/cover-image")
def api_cover_image(base):
    p = cover_file(base, read_style(style_of(base)))
    if not p:
        raise HTTPException(404, "нет обложки")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@app.get("/api/assets/file")
def api_asset_file(name: str):
    p = os.path.join(ASSETS, os.path.basename(name))
    if not os.path.isfile(p):
        raise HTTPException(404, "нет файла")
    return FileResponse(p)


@app.post("/api/assets")
async def api_asset_upload(image: UploadFile = File(...)):
    name = os.path.basename(image.filename or "")
    if not name.lower().endswith(IMG_EXT):
        raise HTTPException(400, "нужна картинка png/jpg")
    if os.path.exists(os.path.join(ASSETS, name)):
        stem, ext = os.path.splitext(name)
        name = f"{stem}_{stamp()}{ext}"
    with open(os.path.join(ASSETS, name), "wb") as fh:
        fh.write(await image.read())
    return {"name": name}


def write_style(base, style):
    """Back up, or fork when the file is shared; the track's state points at the result."""
    rel = style_of(base)
    if not rel or rel == DEFAULT_STYLE or [n for n in tracks_on_style(rel) if n != base]:
        rel = own_style_name(base)
    path = os.path.join(ROOT, rel)
    if os.path.exists(path):
        shutil.copy2(path, f"{path}.bak-{stamp()}")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(style, fh, ensure_ascii=False, indent=2)
    save_state(base, style=rel)
    return rel


# ---------------------------------------------------------------- styles from scratch
#
# A track must not need an older project to borrow a look from. styles/_default.json is the
# template "from scratch": written from the values below the first time it is missing, and
# afterwards whatever the operator saved as the default. It is never a track's own style -
# a track gets a copy, so changing the default later does not restyle finished songs.

DEFAULT_STYLE = "styles/_default.json"
# keys a copy must not inherit: they belong to the song the template was made for
TRACK_ONLY = {"intro": ("existing_image", "background_image"),
              "build": ("instrumental", "lyrics_end", "fx", "fx_under", "gen_ass_env")}


def builtin_style():
    """Every setting the renderer reads, at neutral house values: black, white sung over grey."""
    font = os.path.join(FONT_DIRS[1], "Merriweather-96pt-Bold.ttf")
    card = {"video_duration": 5, "existing_image": None, "background_color": "#000000",
            "background_image": None, "font": font, "artist_color": "#ffffff", "artist_gradient": None,
            "artist_text_transform": None, "title_color": "#ffffff", "title_gradient": None,
            "title_text_transform": None, "title_region": "370, 200, 3100, 480",
            "artist_region": "370, 700, 3100, 480", "extra_text": None, "extra_text_color": "#ffffff",
            "extra_text_gradient": None, "extra_text_region": "370, 1200, 3100, 480",
            "extra_text_text_transform": None}
    endcard = os.path.join(ASSETS, "bowie_promo_endcard.png")

    def voice(sung, unsung, edge):
        return {"primary_color": sung, "secondary_color": unsung, "outline_color": edge,
                "back_color": "0, 0, 0, 0"}
    return {
        "intro": dict(card),
        "end": {**card, "video_duration": 6, "title_region": None, "artist_region": None,
                "extra_text_region": None, "existing_image": endcard if os.path.exists(endcard) else None},
        "karaoke": {
            "background_color": "#000000", "background_image": None,
            "font": font_family(font)[0] if os.path.exists(font) else "Merriweather 96pt", "font_path": font,
            "ass_name": "Default",
            "primary_color": "255, 255, 255, 255", "secondary_color": "150, 150, 150, 255",
            "outline_color": "0, 0, 0, 255", "back_color": "0, 0, 0, 0",
            "bold": False, "italic": False, "underline": False, "strike_out": False,
            "scale_x": 100, "scale_y": 100, "spacing": 0, "angle": 0.0,
            "border_style": 1, "outline": 2, "shadow": 0,
            "margin_l": 0, "margin_r": 0, "margin_v": 0, "encoding": 0,
            "font_size": 96, "max_line_length": 200, "max_visible_lines": 6, "top_padding": 210,
            "line_spacing": 26, "text_case_transform": "none", "text_align": "center",
            "text_center_x": 960, "text_center_y": None, "text_max_width": 1600, "word_gap": 1,
            "screen_gap_threshold": 5.0, "post_roll_time": 0, "fade_in_ms": 0, "fade_out_ms": 0,
            "pixel_indicators": False, "sung_blur": 0, "sung_dim": 0, "scroll_above": 2, "active_scale": 1,
            "lead_in_enabled": True, "lead_in_color": "255, 255, 255",
            "lead_in_width_percent": 3.5, "lead_in_height_percent": 4.0, "lead_in_opacity_percent": 70.0,
            "lead_in_outline_thickness": 0, "lead_in_outline_color": "0, 0, 0",
            "lead_in_gap_threshold": 5.0, "lead_in_horiz_offset_percent": 0.0,
            "lead_in_vert_offset_percent": 0.0,
            "singers": {"1": voice("255, 255, 255, 255", "150, 150, 150, 255", "0, 0, 0, 255"),
                        "2": voice("225, 238, 255, 255", "110, 150, 205, 255", "10, 24, 48, 255")}},
        "cdg": {"font_path": font, "instrumental_background": None, "title_screen_background": None,
                "outro_background": None},
        "build": {"audio_kbps": 256, "gpu_burn": True},
    }


def default_style():
    path = os.path.join(ROOT, DEFAULT_STYLE)
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(builtin_style(), fh, ensure_ascii=False, indent=2)
    return read_style(DEFAULT_STYLE)


def as_template(style):
    """A copy without what tied it to its song (title card, recipes, effects, instrumental),
    and with every setting the default has, so nothing is hidden for being absent."""
    st = json.loads(json.dumps(style))
    for k in [k for k in st if k.startswith("_") or k in ("title_card", "chorus", "title")]:
        del st[k]
    if isinstance(st.get("intro"), dict):
        for k in TRACK_ONLY["intro"]:
            st["intro"][k] = None
    if isinstance(st.get("build"), dict):
        for k in [k for k in st["build"] if k.startswith("_") or k in TRACK_ONLY["build"]]:
            del st["build"][k]
    for blk, vals in builtin_style().items():
        if not isinstance(st.get(blk), dict):
            st[blk] = {}
        for k, v in vals.items():
            st[blk].setdefault(k, v)
    return st


def new_style(base, source=""):
    """The track's own style file, a copy of the default or of the style named."""
    src = source or DEFAULT_STYLE
    style = default_style() if src == DEFAULT_STYLE else read_style(src)
    if not style.get("karaoke"):
        raise HTTPException(400, f"нет такого стиля: {src}")
    rel = own_style_name(base)
    with open(os.path.join(ROOT, rel), "w", encoding="utf-8") as fh:
        json.dump(as_template(style), fh, ensure_ascii=False, indent=2)
    save_state(base, style=rel)
    return rel


@app.post("/api/tracks/{base}/style/new")
def api_style_new(base, body: dict):
    track_dir(base)
    return {"style_path": new_style(base, (body or {}).get("from") or "")}


@app.get("/api/styles/template")
def api_style_template(rel: str = ""):
    """Another style as a starting look, cleaned the same way a copy is; nothing is written."""
    rel = f"styles/{os.path.basename(rel)}" if rel else DEFAULT_STYLE
    if rel == DEFAULT_STYLE:
        return default_style()
    style = read_style(rel)
    if not style.get("karaoke"):
        raise HTTPException(404, f"нет такого стиля: {rel}")
    return as_template(style)


@app.post("/api/styles/default")
def api_style_default(body: dict):
    """The design on screen becomes the template for new tracks, or the built-in one comes back;
    the previous default is kept as .bak."""
    style = builtin_style() if (body or {}).get("reset") else (body or {}).get("style")
    if not isinstance(style, dict) or "karaoke" not in style:
        raise HTTPException(400, "нет стиля")
    path = os.path.join(ROOT, DEFAULT_STYLE)
    if os.path.exists(path):
        shutil.copy2(path, f"{path}.bak-{stamp()}")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(as_template(style), fh, ensure_ascii=False, indent=2)
    return {"style_path": DEFAULT_STYLE}


default_style()


@app.post("/api/tracks/{base}/design")
def api_design_save(base, body: dict):
    track_dir(base)
    style = body.get("style")
    if not isinstance(style, dict) or "karaoke" not in style:
        raise HTTPException(400, "нет стиля")
    return {"style_path": write_style(base, style)}


def ass_colour(value, alpha=None):
    """'R, G, B[, A]' (A 255 = opaque) or #rrggbb -> &HAABBGGRR (ASS: 00 = opaque)."""
    s = str(value)
    if "," in s:
        v = [int(float(x)) for x in s.split(",")]
    else:
        s = s.lstrip("#")
        v = [int(s[i:i + 2], 16) for i in (0, 2, 4)]
    r, g, b = v[:3]
    a = (255 - (v[3] if len(v) > 3 else 255)) if alpha is None else alpha
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def preview_ass(k, lines, glow=None):
    """Real lines of the song: the first sung, the second mid-wipe, the rest still to come.

    glow: the halo copy, as glow_fx.py builds it - only what is sung is drawn, no edges.
    """
    fix = {"uppercase": str.upper, "lowercase": str.lower}.get(
        k.get("text_case_transform") or "none", lambda s: s)
    fs = int(float(k.get("font_size") or 70))
    step = fs + int(float(k.get("line_spacing") or 0))
    cx = int(float(k.get("text_center_x") or 960))
    cy = int(float(k.get("text_center_y") or 540))
    prim = k.get("primary_color") or "255, 255, 255, 255"
    sec = k.get("secondary_color") or "128, 128, 128, 255"
    outline, shadow = k.get("outline", 0), k.get("shadow", 0)
    if glow is not None:
        prim = glow or prim
        sec_c, out_c, back_c = ass_colour(sec, 255), ass_colour("0,0,0", 255), ass_colour("0,0,0", 255)
        outline = shadow = 0
    else:
        sec_c = ass_colour(sec)
        out_c = ass_colour(k.get("outline_color") or "0, 0, 0, 255")
        back_c = ass_colour(k.get("back_color") or "0, 0, 0, 0")
    yes = lambda f: -1 if k.get(f) else 0
    style = ",".join(str(x) for x in (
        "Default", k.get("font") or "Arial", fs, ass_colour(prim), sec_c, out_c, back_c,
        yes("bold"), yes("italic"), yes("underline"), yes("strike_out"),
        k.get("scale_x", 100), k.get("scale_y", 100), k.get("spacing", 0), k.get("angle", 0),
        k.get("border_style", 1), outline, shadow, 5, 0, 0, 0, k.get("encoding", 0)))
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 2\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
            "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, "
            f"Encoding\nStyle: {style}\n\n[Events]\nFormat: Layer, Start, End, Style, Name, "
            "MarginL, MarginR, MarginV, Effect, Text\n")
    y0 = cy - step * (len(lines) - 1) / 2
    out = []
    for i, words in enumerate(lines):
        words = [fix(w) for w in words]
        if i == 0:
            body = "".join(f"{{\\kf5}}{w} " for w in words)
        elif i == 1:   # the frame is taken at 10 s: the middle word is half filled then
            m = len(words) // 2
            body = f"{{\\k{max(0, 990 - 20 * m)}}}" + "".join(f"{{\\kf20}}{w} " for w in words)
        else:
            body = "{\\k3000}" + "".join(f"{{\\kf20}}{w} " for w in words)
        out.append(f"Dialogue: 0,0:00:00.00,0:00:30.00,Default,,0,0,0,,"
                   f"{{\\an5\\pos({cx},{int(y0 + i * step)})}}{body.rstrip()}")
    return head + "\n".join(out) + "\n"


def sample_lines(base, n=3):
    segs = segments(base)
    if not segs:
        return [["Пример", "строки", "караоке"], ["вторая", "строка", "поётся", "сейчас"],
                ["третья", "ещё", "впереди"], ["и", "четвёртая"], ["пятая"]][:n]
    i = max(0, len(segs) // 2 - 1)
    return [[w.get("text", "") for w in s.get("words", [])] or s.get("text", "").split()
            for s in segs[i:i + n]]


@app.post("/api/tracks/{base}/preview")
async def api_preview(base, body: dict):
    """A real libass frame of this track's lines in the given style, not an imitation."""
    from fastapi.responses import Response
    track_dir(base)
    k, b = body.get("karaoke") or {}, body.get("build") or {}
    lines = sample_lines(base, max(1, min(5, int(body.get("lines") or 3))))
    work = os.path.join(PREVIEW_DIR, hashlib.md5(base.encode()).hexdigest()[:10])
    os.makedirs(work, exist_ok=True)
    main = os.path.join(work, "main.ass")
    with open(main, "w", encoding="utf-8") as fh:
        fh.write(preview_ass(k, lines))
    fd = fonts_dir()
    q = lambda p: p.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    sub = lambda a: f"subtitles='{q(a)}':fontsdir='{q(fd)}'"
    black = ["-f", "lavfi", "-i", "color=c=black:s=1920x1080:r=10:d=10.5"]
    inputs, first = black, "[0:v]"
    bg = body.get("bg") or "black"
    if bg == "cover":
        cov = cover_file(base, read_style(style_of(base)))
        if cov:
            inputs = ["-loop", "1", "-t", "10.5", "-r", "10", "-i", cov]
            first = ("[0:v]scale=1920:1080:force_original_aspect_ratio=increase,"
                     "crop=1920:1080,eq=brightness=-0.25,format=yuv420p,")
    elif re.fullmatch(r"#[0-9a-fA-F]{6}", bg):
        inputs = ["-f", "lavfi", "-i", f"color=c=0x{bg[1:]}:s=1920x1080:r=10:d=10.5"]
    sigma = b.get("glow_sigma")
    if sigma not in (None, "", 0, "0"):
        gl = os.path.join(work, "glow.ass")
        gc = b.get("glow_colour")
        with open(gl, "w", encoding="utf-8") as fh:
            fh.write(preview_ass(k, lines, glow=f"{gc}, 255" if gc else ""))
        gain = float(b.get("glow_gain") or 1.2)
        # screen in RGB: in YUV the neutral chroma of black (128) blends into purple
        graph = (f"{first}{sub(main)},format=gbrp[base];[1:v]{sub(gl)},gblur=sigma={float(sigma)},"
                 f"colorchannelmixer=rr={gain}:gg={gain}:bb={gain},format=gbrp[glow];"
                 "[base][glow]blend=all_mode=screen[v]")
        inputs = inputs + black
    else:
        graph = f"{first}{sub(main)}[v]"
    out = os.path.join(work, "frame.png")
    argv = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs,
            "-filter_complex", graph, "-map", "[v]", "-ss", "10", "-frames:v", "1", out]
    r = await asyncio.to_thread(subprocess.run, argv, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out):
        raise HTTPException(500, "кадр не отрисован: " + r.stderr[-400:])
    with open(out, "rb") as fh:
        return Response(fh.read(), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/api/tracks/{base}/title")
async def api_title_save(base, image: UploadFile = File(...), spec: str = Form("{}"),
                         style: str = Form("")):
    """The card drawn in the browser becomes <track> (Title).png (the rule: it lives with
    the track); the earlier one goes to archive/. The style gets the path, the seconds and
    the recipe that drew it, so the card can be re-made later."""
    d = track_dir(base)
    name = f"{base} (Title).png"
    archive(base, [name], "новый титул")
    with open(os.path.join(d, name), "wb") as fh:
        fh.write(await image.read())
    spec_d = json.loads(spec or "{}")
    secs = 0.0 if spec_d.get("mode") == "none" else float(spec_d.get("seconds") or 5)
    # the recipe lives with the track (Title tab, no style needed); the build passes the card itself
    save_state(base, title_card=spec_d)
    st = json.loads(style) if style else read_style(style_of(base))
    if not st or "karaoke" not in st:
        return {"saved": name, "style_path": ""}
    # a style the track already has gets the card too, so a CLI build sees the same thing
    st.setdefault("intro", {})["existing_image"] = os.path.join(d, name)
    st["title_card"] = spec_d
    st.setdefault("build", {})["title_seconds"] = min(5.0, secs)
    return {"saved": name, "style_path": write_style(base, st)}


@app.get("/api/help")
def api_help(lang: str = "ru"):
    name = "help.en.json" if lang == "en" else "help.ru.json"
    with open(os.path.join(WEB, name), encoding="utf-8") as fh:
        return json.load(fh)


@app.middleware("http")
async def no_stale_page(request, call_next):
    """The page changes while the site is being built; never run yesterday's script."""
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/", StaticFiles(directory=os.path.join(WEB, "static"), html=True), name="static")
