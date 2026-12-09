#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export DUMONT_DEVICE="${DUMONT_DEVICE:-cpu}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:--1}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-6}"
exec .venv/bin/uvicorn server:app --app-dir webapp --host 127.0.0.1 --port "${PORT:-8000}" --no-access-log
