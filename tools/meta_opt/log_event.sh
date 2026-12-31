#!/usr/bin/env bash
# Keep the hook payload on stdin. Prompts and tool arguments must never enter
# the process environment or command line (and can exceed exec's size limit).
set -euo pipefail
umask 077
exec python3 "$(dirname "$0")/log_event.py" "${CLAUDE_PROJECT_DIR:-.}" "$HOME"
