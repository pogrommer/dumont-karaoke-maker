#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
uv venv .venv-qwen-asr --python .venv/bin/python --allow-existing
.venv-qwen-asr/bin/python - <<'PY'
import sysconfig, subprocess
from pathlib import Path
base = subprocess.check_output(['.venv/bin/python', '-c',
    "import sysconfig; print(sysconfig.get_paths()['purelib'])"], text=True).strip()
(Path(sysconfig.get_paths()['purelib']) / 'karaoke-runtime.pth').write_text(base + chr(10))
PY
uv pip install --python .venv-qwen-asr/bin/python --excludes tools/qwen-runtime-excludes.txt 'qwen-asr==0.0.6' 
.venv-qwen-asr/bin/python - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download('Qwen/Qwen3-ASR-1.7B', local_dir='models/qwen3-asr-1.7b',
                  allow_patterns=['*.json', '*.safetensors', '*.txt', '*.jinja', '*.model'])
snapshot_download('Qwen/Qwen3-ForcedAligner-0.6B', local_dir='models/qwen3-forced-aligner-0.6b',
                  allow_patterns=['*.json', '*.safetensors', '*.txt', '*.jinja', '*.model'])
PY
