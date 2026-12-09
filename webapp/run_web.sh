#!/usr/bin/env bash
# Start the local pipeline site: http://127.0.0.1:8000
# Keep this running in its own terminal: jobs live inside it, and /tmp in WSL dies with
# a one-off wsl.exe call, so it must not be started from one.
cd "$(dirname "$0")/.." || exit 1
fuser -k 8000/tcp 2>/dev/null
exec .venv/bin/uvicorn server:app --app-dir webapp --host 127.0.0.1 --port 8000 --no-access-log
