"""Read downloaded Apple Music/iTunes media; no account or library DB access."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import unicodedata

CONFIG = Path(__file__).resolve().parents[1] / "webapp" / "apple_library.json"
EXTENSIONS = {".m4a", ".m4p", ".mp3", ".flac", ".wav", ".aif", ".aiff", ".alac"}
_CACHE = {}


def roots():
    if not CONFIG.exists():
        return []
    data = json.loads(CONFIG.read_text(encoding="utf-8"))
    return [Path(p).expanduser().resolve() for p in data.get("roots", [])]


def files():
    seen = set()
    for root in roots():
        if not root.is_dir():
            continue
        for folder, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = [d for d in dirs if not Path(folder, d).is_symlink()]
            for name in sorted(names):
                path = Path(folder, name)
                if path.suffix.lower() not in EXTENSIONS:
                    continue
                resolved = path.resolve()
                if not resolved.is_relative_to(root) or not resolved.is_file() or resolved in seen:
                    continue
                seen.add(resolved)
                yield hashlib.sha256(str(resolved).encode()).hexdigest()[:32], resolved, root


def resolve(item_id):
    if len(item_id) != 32 or any(c not in "0123456789abcdef" for c in item_id):
        raise ValueError("Неизвестный файл медиатеки; обновите поиск")
    for ident, path, root in files():
        if ident == item_id:
            return path
    raise ValueError("Файл медиатеки больше недоступен; скачайте его в Apple Music и обновите поиск")


def metadata(ident, path, root):
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key in _CACHE:
        return {**_CACHE[key], "id": ident}
    result = dict(id=ident, title=path.stem, artist=path.parent.parent.name,
                  album=path.parent.name, filename=path.name, relative=str(path.relative_to(root)),
                  mb=round(stat.st_size / 2**20, 2), playable=False, duration=0,
                  codec="", hz=0, kbps=0, channels=0, error="", store_track_id=None)
    if path.suffix.lower() == ".m4p":
        result["error"] = "Файл M4P защищён; нужен скачанный файл покупки без защиты"
    else:
        try:
            probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                "format=duration:format_tags=title,artist,album:stream=codec_name,codec_type,sample_rate,bit_rate,channels,codec_tag_string",
                "-of", "json", str(path)], capture_output=True, text=True, timeout=15, check=True)
            data = json.loads(probe.stdout)
            audio = next(s for s in data.get("streams", []) if s.get("codec_type") == "audio")
            tags = {k.lower(): v for k, v in data.get("format", {}).get("tags", {}).items()}
            result.update(title=tags.get("title") or result["title"], artist=tags.get("artist") or result["artist"],
                          album=tags.get("album") or result["album"], codec=audio.get("codec_name", ""),
                          duration=float(data.get("format", {}).get("duration") or 0),
                          hz=int(audio.get("sample_rate") or 0), kbps=round(int(audio.get("bit_rate") or 0)/1000),
                          channels=int(audio.get("channels") or 0),
                          playable=audio.get("codec_tag_string") not in {"drms", "drmi", "enca"})
            if not result["playable"]:
                result["error"] = "Защищённый файл; нужен скачанный файл покупки без защиты"
        except (OSError, ValueError, StopIteration, subprocess.SubprocessError):
            result["error"] = "Не удалось прочитать аудиофайл; проверьте, завершено ли скачивание"
    if result["playable"] and path.suffix.lower() == ".m4a":
        try:
            from mutagen.mp4 import MP4
            ids = MP4(path).tags.get("cnID") or []
            result["store_track_id"] = int(ids[0]) if ids else None
        except (ImportError, OSError, ValueError, AttributeError):
            pass
    # Cache only successful probes: incomplete downloads must be retryable.
    if result["playable"]:
        _CACHE[key] = result.copy()
    return result


def normalize(text):
    text = unicodedata.normalize("NFKD", text).casefold()
    return " ".join("".join(c if c.isalnum() else " " for c in text).split())


def search(query=""):
    words = normalize(query).split()
    records = []
    count = 0
    for ident, path, root in files():
        count += 1
        row = metadata(ident, path, root)
        haystack = normalize(" ".join(str(row[k]) for k in ("artist", "title", "album", "relative")))
        if all(word in haystack for word in words):
            records.append(row)
    records.sort(key=lambda x: (not x["playable"], normalize(x["artist"]), normalize(x["album"]), normalize(x["filename"])))
    return dict(items=records[:100], matched=len(records), total=count,
                connected=any(p.is_dir() for p in roots()))


def store_country():
    if CONFIG.exists():
        country = str(json.loads(CONFIG.read_text(encoding="utf-8")).get("store_country", "us")).lower()
        if len(country) == 2 and country.isalpha():
            return country
    return "us"
