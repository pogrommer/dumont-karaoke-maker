#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
root="$(pwd -P)"
if [[ "$root" != "$HOME/karaoke-gen" ]]; then
  echo 'Клонируйте репозиторий в ~/karaoke-gen: этот путь используют инструменты.' >&2
  exit 1
fi
for cmd in uv ffmpeg ffprobe; do
  command -v "$cmd" >/dev/null || { echo "Не найден $cmd. См. README.md" >&2; exit 1; }
done
uv python install 3.12
uv venv --python 3.12 .venv --allow-existing
# RX 580 is intentionally a CPU installation, on both Linux and Windows/WSL.
uv pip install --python .venv/bin/python 'torch==2.11.0' 'torchaudio==2.11.0' --index-url https://download.pytorch.org/whl/cpu
uv pip install --python .venv/bin/python . 'openai-whisper==20250625' 'pyphen==0.17.2' 'cmudict==1.1.3' 'ass==1.0.3' 'librosa==0.11.0'
mkdir -p output input styles assets fonts
echo 'Установка завершена. Запуск: bash start.sh; адрес http://127.0.0.1:8000'
