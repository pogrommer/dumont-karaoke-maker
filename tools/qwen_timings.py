"""Convert Qwen word times to the timing editor format; no model dependencies."""
import copy
import math
import re
import uuid


def normalized(text):
    return "".join(c.casefold() for c in text if c.isalnum())


def corrections_from_qwen(data):
    segments = []
    duration = float(data["duration"])
    previous = 0.0
    for chunk in data["segments"]:
        raw = chunk["text"]
        items = chunk.get("words", [])
        if raw.strip() and not items:
            raise ValueError("В черновике нет таймингов слов; повторите распознавание Qwen")
        # Restore punctuation from the untouched ASR text when tokenizer spellings match.
        positions = [i for i, c in enumerate(raw) if c.isalnum() for _ in c.casefold()]
        if normalized(raw) != "".join(normalized(w["text"]) for w in items):
            raise ValueError("Текст выравнивателя отличается от распознавания")
        offset = 0
        words = []
        for i, item in enumerate(items):
            count = len(normalized(item["text"]))
            if not count:
                raise ValueError("Пустой токен выравнивателя")
            begin = 0 if i == 0 else positions[offset]
            offset += count
            end = positions[offset] if offset < len(positions) else len(raw)
            text = raw[begin:end].strip()
            start, finish = float(item["start_time"]), float(item["end_time"])
            if not all(math.isfinite(x) for x in (start, finish)) or not (0 <= start <= finish <= duration + .05):
                raise ValueError("Недопустимые границы слова Qwen")
            if start < previous - .05:
                raise ValueError("Тайминги Qwen идут не по порядку")
            previous = start
            word = dict(id=uuid.uuid4().hex, text=text, start_time=start, end_time=finish,
                        confidence=None, created_during_correction=False, singer=None)
            if words and (len(words) >= 8 or start - words[-1]["end_time"] > .8):
                segments.append(make_segment(words))
                words = []
            words.append(word)
            if re.search(r"[.!?][\"'’)]*$", text):
                segments.append(make_segment(words))
                words = []
        if words:
            segments.append(make_segment(words))
    if not segments:
        raise ValueError("Qwen не распознал слов")
    return dict(original_segments=copy.deepcopy(segments), corrected_segments=segments,
                resized_segments=copy.deepcopy(segments), corrections=[], corrections_made=0,
                confidence=0.0, reference_lyrics={}, anchor_sequences=[], gap_sequences=[],
                metadata=dict(correction_type="qwen_forced_alignment", model=data["model"],
                              aligner=data["aligner"], total_words=sum(len(s["words"]) for s in segments),
                              timings_verified=False,
                              zero_duration_words=sum(w["end_time"] == w["start_time"]
                                                      for s in segments for w in s["words"])), correction_steps=[], word_id_map={}, segment_id_map={})


def make_segment(words):
    return dict(id=uuid.uuid4().hex, text=" ".join(w["text"] for w in words), words=words,
                start_time=words[0]["start_time"], end_time=max(w["end_time"] for w in words), singer=None)
