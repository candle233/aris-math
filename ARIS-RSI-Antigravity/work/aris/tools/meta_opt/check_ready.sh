#!/usr/bin/env bash
# ARIS Meta-Optimize: Readiness Check (v2)
# Called by SessionEnd hook (or local replay).
#
# - Usage reminder triggers at >=5 EXPLICIT SUCCESSFUL skill invocations since
#   last optimization (failures enter diagnostics instead of usage reminders;
#   legacy unknown outcomes are never backfilled as successes).
# - Complete workflow runs are accounted strictly from independent completion
#   evidence (reported as unknown when absent).
# - Model-delta reminder stays independent of invocation volume.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/event_store.py" check-ready "$@"
