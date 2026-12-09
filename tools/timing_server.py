"""Serve the timing checker and re-align a single line on request.

The page cannot do this itself - alignment needs the model - so the work stays here
and the browser asks for it. The acoustic model is run once at startup over the whole
vocal and the result kept in memory; a re-align is then just a search through a slice
of that, which comes back fast enough to feel immediate.

Endpoints:
  POST /api/realign  {"line": n, "start": s, "end": e}  -> new word timings for that line
  POST /api/save     {"segments": [...]}                -> writes the corrections file
Everything else is served from the track folder.

Usage:
  timing_server.py "<track base name>" [--port 8080]
"""
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import threading
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import torch
import torchaudio

SR = 16000
CHUNK = 60

import sys  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from syllables import split as split_syllables, even as even_syllables, Measurer  # noqa: E402


def take_syllables(target, w):
    """Syllables as the page sent them ({text, start, end} + sf) onto a stored word.
    None, or ones that no longer spell the word (it was retyped), drop the word's."""
    syl = w.get("syl")
    if syl and len(syl) > 1 and "".join(x["text"] for x in syl) == target["text"]:
        target["syllables"] = [{"text": x["text"], "start_time": round(float(x["start"]), 3),
                                "end_time": round(float(x["end"]), 3),
                                **({"gap_before": True} if x.get("gap") else {})} for x in syl]
        target["syllables_from"] = w.get("sf") or "mms"
    else:
        target.pop("syllables", None)
        target.pop("syllables_from", None)


def take_gap(target, w):
    """gap = a silence before this word that the operator made by hand; every other
    hole inside a line is closed by the page, so the mark is what keeps this one."""
    if w.get("gap"):
        target["gap_before"] = True
    else:
        target.pop("gap_before", None)


def page_word(w):
    out = {"text": w["text"], "start": w["start_time"], "end": w["end_time"],
           "conf": w.get("confidence", 0)}
    if w.get("gap_before"):
        out["gap"] = True
    if w.get("syllables"):
        out["syl"] = [{"text": x["text"], "start": x["start_time"], "end": x["end_time"],
                       **({"gap": True} if x.get("gap_before") else {})}
                      for x in w["syllables"]]
        out["sf"] = w.get("syllables_from")
    return out


def token_for(word):
    return re.sub(r"[^a-z']", "", word.lower().replace("’", "'")).strip("'")


class Aligner:
    def __init__(self, track_dir, base):
        self.lock = threading.Lock()
        self.path = os.path.join(track_dir, "lyrics", f"{base} (Lyrics Corrections).json")
        with open(self.path, encoding="utf-8") as fh:
            self.data = json.load(fh)

        stems = os.path.join(track_dir, "stems")
        vocals = os.path.join(stems, next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n))
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", vocals, "-f", "f32le", "-ac", "1",
             "-ar", str(SR), "-"], check=True, stdout=subprocess.PIPE).stdout
        wav = torch.from_numpy(np.frombuffer(raw, dtype=np.float32).copy()).unsqueeze(0)
        self.samples = wav.shape[1]

        self._wav = wav
        self.emission = None
        # A fine loudness curve, used to pull a hand-placed edge onto the nearest
        # quiet moment. Cuts sound clean in the gaps between sounds, not mid-vowel.
        step = int(0.005 * SR)
        frames = wav[0, : (self.samples // step) * step].reshape(-1, step)
        self.energy = frames.abs().mean(dim=1).numpy()
        self.energy_step = 0.005


    def _ensure_model(self):
        if self.emission is not None:
            return
        wav = self._wav
        device = "cuda" if torch.cuda.is_available() else "cpu"
        bundle = torchaudio.pipelines.MMS_FA
        model = bundle.get_model(with_star=False).to(device).eval()
        self.tokenizer = bundle.get_tokenizer()
        self.aligner = bundle.get_aligner()

        parts = []
        with torch.inference_mode():
            for start in range(0, self.samples, CHUNK * SR):
                emission, _ = model(wav[:, start:start + CHUNK * SR].to(device))
                parts.append(emission.cpu())
        self.emission = torch.cat(parts, dim=1)
        self.spf = (self.samples / SR) / self.emission.shape[1]
        # syllable boundaries inside a word come from the same emission
        self.syllables = Measurer(self.emission[0], self.spf)
        print(f"model ready on {device}: {self.emission.shape[1]} frames, "
              f"{self.spf * 1000:.1f} ms each")

    def realign(self, line, start, end, segment=None):
        with self.lock:
            segs = self.data["corrected_segments"]
            if segment is not None:
                # Align the browser's edited line in isolation; structural edits remain
                # local until the authoritative Save, including new lines without ids.
                segs = [{"text": segment.get("text", ""), "words": [
                    {"id": w.get("id"), "text": w["text"],
                     "start_time": float(w["start"]), "end_time": float(w["end"])}
                    for w in segment.get("words", [])]}]
                line = 0
            if not 0 <= line < len(segs):
                raise ValueError("no such line")
            words = segs[line]["words"]
            tokens = [(i, token_for(w["text"])) for i, w in enumerate(words)]
            usable = [(i, t) for i, t in tokens if t]
            if not usable or end - start < 0.05:
                raise ValueError("nothing to align")

            # CTC needs at least one frame per character, plus one wherever a letter
            # repeats. A window drawn by hand can easily be shorter than that, and the
            # failure is opaque - "targets length is too long" - so grow it here and
            # say by how much rather than handing the message back to the reader.
            self._ensure_model()
            tokenised = self.tokenizer([t for _, t in usable])
            need_frames = sum(len(tok) for tok in tokenised)
            need_frames += sum(1 for tok in tokenised for a, b in zip(tok, tok[1:]) if a == b)
            need = (need_frames + 4) * self.spf
            widened = 0.0
            if end - start < need:
                middle = (start + end) / 2
                start = max(0.0, middle - need / 2)
                end = min(self.samples / SR, start + need)
                start = max(0.0, end - need)
                widened = need - (end - start)

            f0 = max(0, int(start / self.spf))
            f1 = min(self.emission.shape[1], int(end / self.spf) + 1)
            if f1 - f0 < need_frames + 2:
                raise ValueError(
                    f"needs at least {need:.2f}s of audio for {need_frames} symbols, "
                    f"only {end - start:.2f}s available here")
            spans = self.aligner(self.emission[0, f0:f1], tokenised)

            prev = start
            for (i, _), span in zip(usable, spans):
                a = start + span[0].start * self.spf
                b = start + span[-1].end * self.spf
                a, b = max(start, min(a, end)), max(start, min(b, end))
                a = max(a, prev)
                b = max(b, a)
                words[i]["start_time"] = round(a, 3)
                words[i]["end_time"] = round(b, 3)
                words[i]["confidence"] = round(float(np.mean([s.score for s in span])), 4)
                prev = b
            for i, t in tokens:
                if not t:
                    anchor = words[i - 1]["end_time"] if i else start
                    words[i]["start_time"] = words[i]["end_time"] = round(anchor, 3)

            segs[line]["start_time"] = words[0]["start_time"]
            segs[line]["end_time"] = words[-1]["end_time"]
            # the words moved, so every syllable in the line is measured again
            self.syllables.segments(segs, force=True, only={line})
            return {
                "words": [page_word(w) for w in words],
                "window": [round(start, 3), round(end, 3)],
            }

    def snap(self, times, radius=0.12):
        """Move each boundary to the quietest instant within radius of where it sits."""
        out = []
        for t in times:
            centre = int(float(t) / self.energy_step)
            lo = max(0, centre - int(radius / self.energy_step))
            hi = min(len(self.energy), centre + int(radius / self.energy_step) + 1)
            if hi <= lo:
                out.append(round(float(t), 3))
                continue
            window = self.energy[lo:hi]
            # prefer the quietest point, but break ties toward where the user put it
            bias = np.abs(np.arange(lo, hi) - centre) * (window.max() + 1e-9) * 0.0025
            out.append(round((lo + int(np.argmin(window + bias))) * self.energy_step, 3))
        return out

    def set_words(self, line, words):
        """Take hand-placed word boundaries as given, in order."""
        with self.lock:
            segs = self.data["corrected_segments"]
            target = segs[line]["words"]
            # A partial list would leave the untouched words at times that no longer
            # relate to their neighbours - one of them ended up before the start of
            # its own line during testing. The caller sends the whole line or nothing.
            if len(words) != len(target):
                raise ValueError(
                    f"expected {len(target)} words for line {line}, got {len(words)}")
            prev = None
            for i, w in enumerate(words):
                if i >= len(target):
                    break
                a, b = float(w["start"]), float(w["end"])
                if prev is not None:
                    a = max(a, prev)
                b = max(b, a)
                target[i]["start_time"], target[i]["end_time"] = round(a, 3), round(b, 3)
                take_syllables(target[i], w)
                take_gap(target[i], w)
                prev = b
            segs[line]["start_time"] = target[0]["start_time"]
            segs[line]["end_time"] = target[-1]["end_time"]
            return [page_word(w) for w in target]

    def rebuild(self, segments):
        """Replace the track's lines with exactly what the browser sent.

        Matching is by id: a line that arrives with a known id keeps everything the page
        does not carry - confidence, singer - and takes the times and words it does. A
        line with an unknown id is new and is built from scratch. A line that does not
        arrive at all has been deleted, and simply is not written.
        """
        import uuid as _uuid

        known = {s.get("id"): s for s in self.data["corrected_segments"]}
        rebuilt = []
        for sent in segments:
            base = known.get(sent.get("id"))
            words = []
            for w in sent.get("words", []):
                start, end = float(w["start"]), float(w["end"])
                words.append({
                    "id": w.get("id") or _uuid.uuid4().hex,
                    "text": w.get("text", ""),
                    "start_time": start, "end_time": end,
                    "confidence": None, "created_during_correction": base is None,
                    "singer": (base or {}).get("singer"),
                })
                take_syllables(words[-1], w)
                take_gap(words[-1], w)
            if not words:
                continue
            rebuilt.append({
                "id": (base or {}).get("id") or _uuid.uuid4().hex,
                "text": sent.get("text") or " ".join(w["text"] for w in words),
                "words": words,
                "start_time": words[0]["start_time"],
                "end_time": words[-1]["end_time"],
                "singer": (base or {}).get("singer"),
            })
        removed = len(self.data["corrected_segments"]) - len(
            [r for r in rebuilt if r["id"] in known])
        self.data["corrected_segments"] = rebuilt
        return removed

    def _reload_if_changed(self):
        """Re-read the corrections file if something else has written to it."""
        try:
            stamp = os.path.getmtime(self.path)
        except OSError:
            return
        if getattr(self, "_stamp", None) == stamp:
            return
        with open(self.path, encoding="utf-8") as fh:
            self.data = json.load(fh)
        self._stamp = stamp
        print(f"corrections file changed on disk; reloaded "
              f"{len(self.data['corrected_segments'])} lines")

    def save(self, segments=None, authoritative=False):
        with self.lock:
            self._reload_if_changed()
            if segments is not None and authoritative:
                removed = self.rebuild(segments)
                print(f"rebuilt from browser: {len(segments)} lines, {removed} removed")
            elif segments:
                for i, seg in enumerate(segments):
                    if i < len(self.data["corrected_segments"]):
                        target = self.data["corrected_segments"][i]
                        for j, w in enumerate(seg.get("words", [])):
                            if j < len(target["words"]):
                                target["words"][j]["start_time"] = float(w["start"])
                                target["words"][j]["end_time"] = float(w["end"])
                                take_syllables(target["words"][j], w)
                                take_gap(target["words"][j], w)
                        if target["words"]:
                            target["start_time"] = target["words"][0]["start_time"]
                            target["end_time"] = target["words"][-1]["end_time"]
            self.data["resized_segments"] = json.loads(json.dumps(self.data["corrected_segments"]))
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            shutil.copy2(self.path, f"{self.path}.bak-{stamp}")
            with open(self.path, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, ensure_ascii=False)
            return {"saved": os.path.basename(self.path), "backup": f"bak-{stamp}"}


def make_handler(aligner, directory):
    class Slice:
        """A file that stops after so many bytes, so a range answer ends where it should."""

        def __init__(self, fh, length):
            self.fh, self.left = fh, length

        def read(self, n=-1):
            if self.left <= 0:
                return b""
            if n is None or n < 0:
                n = self.left
            chunk = self.fh.read(min(n, self.left))
            self.left -= len(chunk)
            return chunk

        def close(self):
            self.fh.close()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=directory, **kw)

        def log_message(self, *a):
            pass

        def end_headers(self):
            # Announce the capability, or the browser will not even try to seek.
            self.send_header("Accept-Ranges", "bytes")
            super().end_headers()

        def send_head(self):
            """Answer a byte range with 206, everything else the ordinary way.

            The audio here is a 65 MB wav and the point of the tool is to jump straight
            to one word, so this is not a nicety - without it every jump is a fresh
            download from the top of the file.
            """
            rng = self.headers.get("Range")
            path = self.translate_path(self.path)
            if not rng or os.path.isdir(path) or not os.path.isfile(path):
                return super().send_head()
            unit, _, spec = rng.partition("=")
            if unit.strip().lower() != "bytes" or "," in spec:
                return super().send_head()
            size = os.path.getsize(path)
            first, _, last = spec.partition("-")
            try:
                if first.strip():
                    start = int(first)
                    end = int(last) if last.strip() else size - 1
                else:
                    start = max(0, size - int(last))
                    end = size - 1
            except ValueError:
                return super().send_head()
            end = min(end, size - 1)
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return None
            fh = open(path, "rb")
            fh.seek(start)
            self.send_response(206)
            self.send_header("Content-Type", self.guess_type(path))
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            return Slice(fh, end - start + 1)

        def _json(self, code, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._json(400, {"error": "bad json"})
            try:
                if self.path == "/api/syllables":
                    # Text edits need an immediate syllable layout, without measuring
                    # audio or touching existing manual syllables. Times are estimates.
                    result = []
                    for word in payload.get("words", []):
                        item = dict(word)
                        parts = split_syllables(item["text"])
                        if parts:
                            item["syl"] = [{"text": x["text"], "start": x["start_time"], "end": x["end_time"]}
                                           for x in even_syllables(parts, float(item["start"]), float(item["end"]))]
                            item["sf"] = "auto"
                        result.append(item)
                    return self._json(200, {"words": result})
                if self.path == "/api/realign":
                    out = aligner.realign(int(payload["line"]),
                                          float(payload["start"]), float(payload["end"]), payload.get("segment"))
                    print(f"realigned line {payload['line']} in "
                          f"{out['window'][0]:.2f}..{out['window'][1]:.2f}")
                    return self._json(200, out)
                if self.path == "/api/snap":
                    return self._json(200, {"times": aligner.snap(
                        payload["times"], float(payload.get("radius", 0.12)))})
                if self.path == "/api/words":
                    return self._json(200, {"words": aligner.set_words(
                        int(payload["line"]), payload["words"])})
                if self.path == "/api/complete":
                    track = os.path.basename(os.path.normpath(directory))
                    if payload.get("track") != track:
                        return self._json(409, {"error": f"this server serves {track}"})
                    # Save current edits first; a failed save must never sign off the track.
                    result = aligner.save(payload["segments"], True)
                    if result.get("error"):
                        return self._json(400, result)
                    state_path = os.path.join(directory, "web_state.json")
                    try:
                        with open(state_path, encoding="utf-8") as fh:
                            state = json.load(fh)
                    except FileNotFoundError:
                        state = {}
                    state["verified_at"] = datetime.now().timestamp()
                    with open(state_path + ".review.tmp", "w", encoding="utf-8") as fh:
                        json.dump(state, fh, ensure_ascii=False, indent=2)
                    os.replace(state_path + ".review.tmp", state_path)
                    return self._json(200, {**result, "verified": True, "pct": 100})
                if self.path == "/api/save":
                    return self._json(200, aligner.save(payload.get("segments"),
                                                   payload.get("authoritative", False)))
                if self.path == "/api/vocals":
                    track = os.path.basename(os.path.normpath(directory))
                    if payload.get("track") != track:
                        return self._json(409, {"error": f"this server serves {track}"})
                    vocals = payload.get("vocals")
                    if not isinstance(vocals, dict) or any(
                            not isinstance(k, str) or type(v) is not int or v not in (1, 2, 3, 4)
                            for k, v in vocals.items()):
                        return self._json(400, {"error": "invalid vocals"})
                    path = os.path.join(directory, "timing vocals.json")
                    with aligner.lock:
                        if not vocals and os.path.exists(path):
                            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                            shutil.copy2(path, f"{path}.bak-{stamp}")
                        with open(path + ".tmp", "w", encoding="utf-8") as fh:
                            json.dump({"track": track, "saved": datetime.now().isoformat(),
                                       "at": payload.get("at", 0), "vocals": vocals},
                                      fh, ensure_ascii=False, indent=1)
                        os.replace(path + ".tmp", path)
                    return self._json(200, {"vocals": len(vocals)})
                if self.path == "/api/marks":
                    # One server serves one track; a tab left over from another must not
                    # write its marks here.
                    track = os.path.basename(os.path.normpath(directory))
                    if payload.get("track") != track:
                        return self._json(409, {"error": f"this server serves {track}"})
                    marks = payload.get("marks")
                    if not isinstance(marks, dict):
                        return self._json(400, {"error": "no marks"})
                    path = os.path.join(directory, "timing marks.json")
                    with aligner.lock:
                        if not marks and os.path.exists(path):
                            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                            shutil.copy2(path, f"{path}.bak-{stamp}")
                        with open(path + ".tmp", "w", encoding="utf-8") as fh:
                            json.dump({"track": track, "saved": datetime.now().isoformat(),
                                       "at": payload.get("at", 0), "marks": marks},
                                      fh, ensure_ascii=False, indent=1)
                        os.replace(path + ".tmp", path)
                    return self._json(200, {"marks": len(marks)})
                if self.path == "/api/progress":
                    # lines marked by ear; the web UI shows the share as a percent
                    out = {"done": int(payload["done"]), "total": int(payload["total"]),
                           "at": datetime.now().timestamp()}
                    prog = aligner.path.replace("(Lyrics Corrections).json",
                                                "(Timing Progress).json")
                    with open(prog, "w", encoding="utf-8") as fh:
                        json.dump(out, fh)
                    return self._json(200, out)
            except Exception as e:
                return self._json(500, {"error": str(e)})
            self._json(404, {"error": "unknown endpoint"})

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--socket-fd", type=int)
    # Bound to loopback by default, but loopback inside WSL is not the same loopback the
    # Windows browser sees - under mirrored networking the forwarded localhost simply
    # times out. Binding to 0.0.0.0 makes the page reachable at the machine's own address.
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    aligner = Aligner(track, args.base)
    if args.socket_fd is None:
        server = ThreadingHTTPServer((args.host, args.port), make_handler(aligner, track))
    else:
        server = ThreadingHTTPServer((args.host, args.port), make_handler(aligner, track), bind_and_activate=False)
        server.socket.close()
        server.socket = socket.socket(fileno=args.socket_fd)
        server.server_address = server.socket.getsockname()
        server.server_activate()
    print(f"serving {track}")
    print(f"open http://localhost:{args.port}/timing%20check.html")
    server.serve_forever()


if __name__ == "__main__":
    main()
