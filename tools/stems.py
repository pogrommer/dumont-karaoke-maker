"""Every playable audio file of a track: the mix, the stems and the instrumentals.

Used by the timing tool (make_player.py) for its stem switch and by the web app for
its stem players. A file name carries what it is in the last brackets - "(Vocals
model_bs_roformer_ep_317_sdr_12.9755.ckpt)", "(Instrumental with gaps)" - so the kind
is read from there and the separation model is shortened to a name people say.
"""
import os
import re

AUDIO = (".wav", ".flac", ".mp3", ".m4a", ".ogg", ".opus")

# separation model file -> the name it goes by
MODELS = [("bs_roformer", "BS-Roformer"), ("aufr33", "aufr33/viperx"), ("becruily", "becruily"),
          ("gabox", "gabox"), ("inst_v2", "inst v2")]

KINDS = [  # (word in the brackets, kind) - the longer phrases first
    ("lead vocals", "lead"), ("backing vocals", "backing"), ("vocals", "vocals"),
    ("instrumental", "instrumental"), ("inst_", "instrumental"), ("karaoke", "instrumental")]

RU = {"original": "Оригинал", "vocals": "Вокал", "lead": "Основной вокал",
      "backing": "Бэк-вокал", "instrumental": "Минус", "other": "Дорожка"}

ORDER = ["original", "vocals", "lead", "backing", "instrumental", "other"]


def short_model(text):
    def one(m):
        token = m.group(0)
        for key, name in MODELS:
            if key in token:
                return name
        return token[:-5] if token.endswith(".ckpt") else token
    return re.sub(r"[\w.\-]*(?:roformer|\.ckpt)[\w.\-]*", one, text)


def describe(name, base):
    """kind code and the rest of the bracket text, model shortened.

    A stem split a second time is named "(Vocals A)_(Vocals)_B" / "(Vocals A)_(Instrumental)_B":
    the vocal run through a karaoke model, whose "vocals" is the lead and whose
    "instrumental" is what is left of the singing - the backing vocals.
    """
    stem = os.path.splitext(name)[0]
    if stem.startswith(base):
        stem = stem[len(base):]
    chain = re.match(r"\s*\((Vocals[^)]*)\)_\((Vocals|Instrumental)\)_(.+)$", stem)
    if chain:
        kind = "lead" if chain.group(2) == "Vocals" else "backing"
        return kind, short_model(chain.group(3))
    m = re.search(r"\((.*)\)", stem)
    inner = (m.group(1) if m else stem.strip("() ")).strip()
    low = inner.lower()
    kind, detail = "other", inner
    for word, k in KINDS:
        i = low.find(word)
        if i >= 0:
            kind = k
            detail = (inner[:i] + inner[i + len(word):]) if word != "inst_" else inner
            break
    detail = short_model(detail).strip(" _-·")
    return kind, re.sub(r"\s+", " ", detail)


def list_stems(track_dir, base, source=None):
    """[{path, kind, detail, label}] - path relative to the track folder, the mix first.

    source is the mix the pipeline uses (the same rule as build_final.py); it is listed first.
    """
    rows, seen = [], set()
    for sub in ("", "stems"):
        d = os.path.join(track_dir, sub)
        if not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            full = os.path.join(d, n)
            if not n.lower().endswith(AUDIO) or not os.path.isfile(full):
                continue
            kind, detail = describe(n, base)
            if kind == "other" and not sub:
                kind = "original"
            # the instrumental is moved out of stems/ and often left behind as a copy too
            key = (kind, detail, os.path.getsize(full))
            if key in seen:
                continue
            seen.add(key)
            label = RU[kind] + (f" · {detail}" if detail and detail.lower() != "original" else "")
            rows.append({"path": f"{sub}/{n}" if sub else n, "kind": kind,
                         "detail": detail, "label": label})
    # the same label twice is two formats of one thing (Original .wav and .flac)
    twice = {r["label"] for r in rows if sum(x["label"] == r["label"] for x in rows) > 1}
    for r in rows:
        if r["label"] in twice:
            r["label"] += " · " + os.path.splitext(r["path"])[1][1:].upper()
    rows.sort(key=lambda r: (r["path"] != source, ORDER.index(r["kind"])))
    return rows


if __name__ == "__main__":
    import sys
    b = sys.argv[1]
    for r in list_stems(os.path.expanduser(f"~/karaoke-gen/output/{b}"), b):
        print(f"{r['kind']:13} {r['label']:40} {r['path']}")
