#!/usr/bin/env bash
# ARIS Meta-Optimize: Event Logger (v2)
# Reads Claude Code hook JSON (or local replay payload) from stdin, preserves
# tool/skill identity AND failure status, separates outcome/verdict/workflow
# dimensions, minimizes local payloads by default, and disables global raw
# logging by default (opt-in anonymized summary via ARIS_META_GLOBAL_MODE=summary).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/event_store.py" log "$@"
