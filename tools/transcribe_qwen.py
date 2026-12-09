"""Local Qwen3-ASR draft with Qwen3-ForcedAligner word timestamps."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

LANGUAGES = dict(en="English", ru="Russian", mk="Macedonian", pl="Polish", cs="Czech",
                 de="German", fr="French", es="Spanish", it="Italian", zh="Chinese",
                 ja="Japanese", ko="Korean", pt="Portuguese", ar="Arabic", tr="Turkish",
                 nl="Dutch", sv="Swedish", da="Danish", fi="Finnish", el="Greek",
                 hu="Hungarian", ro="Romanian", id="Indonesian", hi="Hindi", th="Thai",
                 vi="Vietnamese", fa="Persian", ms="Malay", fil="Filipino", yue="Cantonese")
ALIGNER = Path(__file__).resolve().parents[1] / "models" / "qwen3-forced-aligner-0.6b"
TIMED_LANGUAGES = {"en", "ru", "zh", "yue", "de", "es", "fr", "it", "pt", "ko", "ja"}
MODEL = Path(__file__).resolve().parents[1] / "models" / "qwen3-asr-1.7b"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("audio")
    p.add_argument("--output", required=True)
    p.add_argument("--language", default="", choices=["", *LANGUAGES])
    p.add_argument("--device", default="cuda", choices=["cuda", "cpu"])
    args = p.parse_args()
    import numpy as np
    import torch
    # This audio-only worker must not import the main environment's optional vision stack.
    import transformers.utils.import_utils as transformer_imports
    transformer_imports._torchvision_available = False
    from qwen_asr import Qwen3ASRModel
    if args.device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA недоступна; выберите CPU или проверьте драйвер")
    if not (MODEL / "config.json").is_file():
        raise RuntimeError("Модель не скачана. Запустите tools/setup_qwen_asr.sh")
    with_timings = not args.language or args.language in TIMED_LANGUAGES
    if with_timings and not (ALIGNER / "config.json").is_file():
        raise RuntimeError("Выравниватель не скачан. Запустите tools/setup_qwen_asr.sh")
    started = time.monotonic()
    print(f"Qwen3-ASR 1.7B · {args.device} · {args.language or 'auto'}", flush=True)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", args.audio, "-vn", "-ac", "1",
                          "-ar", "16000", "-f", "f32le", "pipe:1"],
                         check=True, stdout=subprocess.PIPE).stdout
    audio = np.frombuffer(raw, dtype="<f4").copy()
    if not len(audio):
        raise RuntimeError("Пустая аудиодорожка")
    if args.device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    model = Qwen3ASRModel.from_pretrained(
        str(MODEL), dtype=torch.bfloat16 if args.device == "cuda" else torch.float32,
        device_map="cuda:0" if args.device == "cuda" else "cpu",
        attn_implementation="sdpa", max_inference_batch_size=1, max_new_tokens=512,
        forced_aligner=str(ALIGNER) if with_timings else None,
        forced_aligner_kwargs=dict(dtype=torch.bfloat16 if args.device == "cuda" else torch.float32,
                                   device_map="cuda:0" if args.device == "cuda" else "cpu",
                                   attn_implementation="sdpa"))
    segments = []
    start = 0
    sr = 16000
    # Prefer a quiet 100 ms boundary between 20 and 28 s; no overlap or text deduplication.
    # Silent chunks are skipped only when every sample is below -100 dBFS.
    while start < len(audio):
        end = min(start + 28 * sr, len(audio))
        if end < len(audio):
            lo = start + 20 * sr
            frames = audio[lo:end].reshape(-1, sr // 10)
            quiet = int(np.argmin(np.mean(frames.astype(np.float64) ** 2, axis=1)))
            end = lo + quiet * (sr // 10) + sr // 20
        chunk = audio[start:end]
        words = []
        if np.max(np.abs(chunk)) < 1e-5:
            text, language = "", args.language
        else:
            result = model.transcribe(audio=(chunk, sr), language=LANGUAGES.get(args.language),
                                      return_time_stamps=with_timings)[0]
            text, language = result.text.strip(), result.language
            for item in result.time_stamps or []:
                words.append(dict(text=item.text, start_time=round(start/sr + item.start_time, 3),
                                  end_time=round(start/sr + item.end_time, 3)))
            if with_timings and text and not words:
                raise RuntimeError("Qwen вернул текст без таймингов")
        segments.append(dict(start=round(start/sr,3), end=round(end/sr,3),
                             text=text, language=language, words=words))
        print(f"{100*end/len(audio):.0f}%| {start/sr:.1f}–{end/sr:.1f}s: {text}", flush=True)
        start = end
    data = dict(model="Qwen/Qwen3-ASR-1.7B", device=args.device,
                language=args.language or "auto", audio=str(Path(args.audio).resolve()),
                duration=len(audio)/sr, seconds=round(time.monotonic()-started,2),
                aligner="Qwen/Qwen3-ForcedAligner-0.6B" if with_timings else None,
                timestamp_unit="seconds, absolute audio time",
                text="\n".join(s["text"] for s in segments if s["text"]), segments=segments)
    if args.device == "cuda":
        data["gpu"] = torch.cuda.get_device_name()
        data["peak_vram_mb"] = round(torch.cuda.max_memory_allocated() / 2**20)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(output.suffix+".tmp")
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    os.replace(temp,output)
    print(f"Готово: {output} ({data['seconds']} с)",flush=True)


if __name__ == "__main__":
    main()
