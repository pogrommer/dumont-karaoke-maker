"""Line anchor validation and text substitution, without ML imports."""
import math
import re


def parse_lrc(text):
    entries = []
    for raw in text.splitlines():
        words = re.sub(r"\[[^]]*\]", "", raw).strip()
        for mm, ss in re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", raw):
            value = int(mm) * 60 + float(ss)
            if not math.isfinite(value):
                raise ValueError("Некорректное время строки")
            entries.append((value, words))
    return sorted(entries, key=lambda x: x[0])


def normalized(word):
    return "".join(c.casefold() for c in word if c.isalnum())


def with_sheet(entries, text):
    from difflib import SequenceMatcher
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    sung = [words for _, words in entries if words]
    original = [word for line in sung for word in line.split()]
    current = [word for line in lines for word in line.split()]
    matcher = SequenceMatcher(None, [normalized(w) for w in original], [normalized(w) for w in current], autojunk=False)
    if not original or not current or matcher.ratio() < .45:
        raise ValueError(f"Не удалось сопоставить строки: в тексте {len(lines)}, в импорте {len(sung)}. Текст и импортированные тайминги сохранены; проверьте, что это одна версия песни.")
    # Map imported word boundaries to edited text; insertions belong to the next span.
    candidates = [[] for _ in range(len(original)+1)]
    for tag,i1,i2,j1,j2 in matcher.get_opcodes():
        if i1 == i2:
            candidates[i1].append(j1)
        else:
            for i in range(i1,i2+1):
                candidates[i].append(j1 + round((i-i1)*(j2-j1)/(i2-i1)))
    boundaries = [min(values) for values in candidates]
    boundaries[0], boundaries[-1] = 0, len(current)
    result, offset = [], 0
    for time, words in entries:
        if words:
            end = offset + len(words.split())
            result.append((time, " ".join(current[boundaries[offset]:boundaries[end]])))
            offset = end
        else:
            result.append((time, ""))
    if [w for _,line in result for w in line.split()] != current:
        raise ValueError("Не удалось сопоставить якоря с правками текста. Исходные данные сохранены.")
    return result


def regroup_segments(segments, text):
    import uuid
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    words = [word for segment in segments for word in segment["words"]]
    expected = [word for line in lines for word in line.split()]
    if [word["text"] for word in words] != expected:
        raise ValueError("Выравниватель изменил текст; результат не сохранён")
    result, offset = [], 0
    for line in lines:
        size = len(line.split()); part = words[offset:offset+size]; offset += size
        result.append(dict(id=uuid.uuid4().hex, text=line, words=part,
                           start_time=part[0]["start_time"], end_time=max(w["end_time"] for w in part), singer=None))
    return result
