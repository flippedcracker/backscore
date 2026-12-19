#!/usr/bin/env bash
# Run BackScore locally with auto-reload: ./scripts/dev.sh
#
# Uses a generated sample library in .dev/ unless MEDIA_DIR / TV_DIR are set,
# e.g. to SMB shares mounted from the server:
#   MEDIA_DIR=/Volumes/Movies TV_DIR=/Volumes/television ./scripts/dev.sh
# Signed-in features without Authelia: DEV_LOGIN_USER=alice ./scripts/dev.sh
set -euo pipefail
cd "$(dirname "$0")/.."

command -v ffmpeg >/dev/null || { echo "ffmpeg is needed: brew install ffmpeg" >&2; exit 1; }
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt

if [ -z "${MEDIA_DIR:-}" ] && [ -z "${TV_DIR:-}" ]; then
  [ -d .dev/media ] || .venv/bin/python scripts/sample-library.py .dev
  export MEDIA_DIR=.dev/media TV_DIR=.dev/tv
fi
export CACHE_DIR="${CACHE_DIR:-.dev/cache}" DATA_DIR="${DATA_DIR:-.dev/data}"
export MEDIA_DIR="${MEDIA_DIR:-.dev/media}" TV_DIR="${TV_DIR:-.dev/tv}"
if [ -n "${DEV_LOGIN_USER:-}" ]; then export AUTH_MODE=authelia; fi

PORT="${PORT:-8080}"
echo "BackScore on http://localhost:$PORT  (media: $MEDIA_DIR, tv: $TV_DIR)"
exec .venv/bin/uvicorn app.main:app --reload --reload-dir app --host 127.0.0.1 --port "$PORT"
