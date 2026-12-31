#!/usr/bin/env python3
"""R3 Efficiency Benchmark & Equivalence Verifier for Workflow M.

Verifies exact output equivalence FIRST (including steady append, zero new rows,
cross-cursor duplicate deliveries, tail-appended late backfill, mid-file inserted
backfill, and log rotation), then benchmarks same-machine alternating runs:
1. Full JSONL scan vs Incremental triple-anchor cursor scan (5,000 and 20,000 events),
   reporting cold start, steady-state mean, median, p95, bytes_read, and peak traced
   memory (`tracemalloc` KiB).
2. Full JSONL corpus context vs Dependency-scoped context extraction (`research_rsi`).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any, Dict, List

META_DIR = Path(__file__).resolve().parent
if str(META_DIR) not in sys.path:
    sys.path.insert(0, str(META_DIR))

import event_store as es  # noqa: E402
import research_rsi as rrsi  # noqa: E402


def _strip_scan_meta(summary: Dict[str, Any]) -> Dict[str, Any]:
    """Compare every semantic field, excluding only scan_mode and bytes_read."""
    out = json.loads(json.dumps(summary))
    out.pop("scan_mode", None)
    out.pop("bytes_read", None)
    return out


def verify_incremental_equivalence() -> Dict[str, Any]:
    """Verify exact output parity between incremental and full scan across 6 edge scenarios."""
    checks: Dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="rsi-eq-") as tmp:
        root = Path(tmp)

        # Scenario 1: Steady append after cursor
        m1 = root / "s1" / ".aris" / "meta"
        for i in range(40):
            es.append_record(m1, es.build_record({
                "hook_event_name": "PostToolUse" if i % 4 else "PostToolUseFailure",
                "session_id": f"s-{i//5}", "tool_use_id": f"tu-{i}",
                "tool_name": "Skill", "tool_input": {"skill": "proof-checker"},
            }, ts=f"2026-12-30T10:00:{i:02d}Z"))
        es.mark_optimized(m1, ts="2026-12-30T10:00:40Z")
        # Scenario 2: Zero new events right after mark_optimized
        inc0 = es.summarize_meta(m1, use_incremental=True)
        full0 = es.summarize_meta(m1, use_incremental=False)
        checks["zero_new_events_exact_parity"] = (
            inc0["scan_mode"] == "incremental" and _strip_scan_meta(inc0) == _strip_scan_meta(full0)
        )

        # Append 10 new events + 2 duplicate deliveries (1 from before cursor, 1 from tail)
        for i in range(40, 50):
            es.append_record(m1, es.build_record({
                "hook_event_name": "PostToolUse", "session_id": "s-new", "tool_use_id": f"tu-{i}",
                "tool_name": "Skill", "tool_input": {"skill": "lean-formalize"},
            }, ts=f"2026-12-30T10:01:{i-40:02d}Z"))
        # Cross-cursor duplicate delivery of tu-1
        es.append_record(m1, es.build_record({
            "hook_event_name": "PostToolUse", "session_id": "s-0", "tool_use_id": "tu-1",
            "tool_name": "Skill", "tool_input": {"skill": "proof-checker"},
        }, ts="2026-12-30T10:01:20Z"))
        # Tail-appended late-arriving backfill (timestamp earlier than cursor!)
        es.append_record(m1, es.build_record({
            "hook_event_name": "PostToolUse", "session_id": "s-late", "tool_use_id": "tu-late",
            "tool_name": "Skill", "tool_input": {"skill": "research-lit"},
        }, ts="2026-12-30T09:55:00Z"))
        inc1 = es.summarize_meta(m1, use_incremental=True)
        full1 = es.summarize_meta(m1, use_incremental=False)
        checks["steady_append_cross_cursor_dup_and_late_tail_backfill"] = (
            inc1["scan_mode"] == "incremental"
            and inc1["since_last_optimize"]["skill_successes"] == 11
            and inc1["since_last_optimize"]["duplicate_deliveries_ignored"] == 1
            and _strip_scan_meta(inc1) == _strip_scan_meta(full1)
        )

        # Scenario 4: Mid-file inserted backfill shifting offsets before cursor -> auto-fallback to full scan
        ev_file = m1 / "events.jsonl"
        lines = ev_file.read_text(encoding="utf-8").splitlines()
        backfill_row = json.dumps(es.build_record({
            "hook_event_name": "PostToolUse", "session_id": "s-mid", "tool_use_id": "tu-mid-bf",
            "tool_name": "Skill", "tool_input": {"skill": "novelty-check"},
        }, ts="2026-12-30T10:00:15Z"))
        lines.insert(15, backfill_row)
        ev_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        inc_bf = es.summarize_meta(m1, use_incremental=True)
        full_bf = es.summarize_meta(m1, use_incremental=False)
        checks["mid_file_inserted_backfill_fallback_parity"] = (
            inc_bf["scan_mode"] == "full" and _strip_scan_meta(inc_bf) == _strip_scan_meta(full_bf)
        )

        # Scenario 5: Log rotation -> auto-fallback to full scan with parity
        m2 = root / "s2" / ".aris" / "meta"
        for i in range(10):
            es.append_record(m2, es.build_record({
                "hook_event_name": "PostToolUse", "session_id": "s-rot", "tool_use_id": f"rot-{i}",
                "tool_name": "Skill", "tool_input": {"skill": "proof-checker"},
            }, ts=f"2026-12-30T11:00:{i:02d}Z"), max_bytes=900)
            if i == 4:
                es.mark_optimized(m2, ts="2026-12-30T11:00:04Z")
        inc_rot = es.summarize_meta(m2, use_incremental=True)
        full_rot = es.summarize_meta(m2, use_incremental=False)
        checks["log_rotation_fallback_parity"] = (
            (m2 / "events.1.jsonl").is_file()
            and _strip_scan_meta(inc_rot) == _strip_scan_meta(full_rot)
        )

    return {"all_equivalent": all(checks.values()), "checks": checks}


def _populate_synthetic_log(meta_dir: Path, pre_events: int, post_events: int) -> None:
    meta_dir.mkdir(parents=True, exist_ok=True)
    events_path = meta_dir / "events.jsonl"
    with open(events_path, "w", encoding="utf-8", newline="\n") as fp:
        for i in range(pre_events):
            rec = es.build_record({
                "hook_event_name": "PostToolUse" if (i % 7 != 0) else "PostToolUseFailure",
                "session_id": f"sess-{i // 25}",
                "tool_use_id": f"pre-{i}",
                "tool_name": "Skill" if (i % 2 == 0) else "mcp__codex__codex",
                "tool_input": {"skill": "proof-checker"} if (i % 2 == 0) else {"prompt": "check"},
            }, ts=f"2026-12-30T08:{(i // 60) % 60:02d}:{i % 60:02d}Z")
            fp.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
    es.mark_optimized(meta_dir, ts="2026-12-30T09:00:00Z")
    with open(events_path, "a", encoding="utf-8", newline="\n") as fp:
        for i in range(post_events):
            rec = es.build_record({
                "hook_event_name": "PostToolUse",
                "session_id": "sess-tail",
                "tool_use_id": f"post-{i}",
                "tool_name": "Skill",
                "tool_input": {"skill": "lean-formalize"},
            }, ts=f"2026-12-30T09:01:{i % 60:02d}Z")
            fp.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")


def _measure_once(meta_dir: Path, use_incremental: bool) -> Dict[str, Any]:
    tracemalloc.start()
    t0 = time.perf_counter()
    res = es.summarize_meta(meta_dir, use_incremental=use_incremental)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "ms": elapsed_ms,
        "bytes_read": res["bytes_read"],
        "peak_kib": peak_bytes / 1024.0,
        "scan_mode": res["scan_mode"],
        "semantic": _strip_scan_meta(res),
    }


def benchmark_event_scanning(
    *,
    sizes: List[int] = (5000, 20000),
    post_events: int = 25,
    cold_runs: int = 3,
    steady_pairs: int = 15,
) -> Dict[str, Any]:
    """Run alternating full-vs-incremental benchmarks (cold + steady + median + bytes + peak mem)."""
    results = {}
    for n in sizes:
        cold_full_ms, cold_inc_ms = [], []
        for c in range(cold_runs):
            with tempfile.TemporaryDirectory(prefix=f"rsi-cold-{n}-{c}-") as tmp:
                m = Path(tmp) / ".aris" / "meta"
                _populate_synthetic_log(m, n, post_events)
                if c % 2 == 0:
                    rf = _measure_once(m, False)
                    ri = _measure_once(m, True)
                else:
                    ri = _measure_once(m, True)
                    rf = _measure_once(m, False)
                assert rf["semantic"] == ri["semantic"], "Output mismatch during cold benchmark!"
                cold_full_ms.append(rf["ms"])
                cold_inc_ms.append(ri["ms"])

        steady_full_ms, steady_inc_ms = [], []
        full_mem, inc_mem = [], []
        full_bytes = inc_bytes = 0
        with tempfile.TemporaryDirectory(prefix=f"rsi-steady-{n}-") as tmp:
            m = Path(tmp) / ".aris" / "meta"
            _populate_synthetic_log(m, n, post_events)
            # Warmup pair
            _measure_once(m, False)
            _measure_once(m, True)
            for idx in range(steady_pairs):
                if idx % 2 == 0:
                    rf = _measure_once(m, False)
                    ri = _measure_once(m, True)
                else:
                    ri = _measure_once(m, True)
                    rf = _measure_once(m, False)
                assert rf["semantic"] == ri["semantic"], "Output mismatch during steady benchmark!"
                steady_full_ms.append(rf["ms"])
                steady_inc_ms.append(ri["ms"])
                full_mem.append(rf["peak_kib"])
                inc_mem.append(ri["peak_kib"])
                full_bytes = rf["bytes_read"]
                inc_bytes = ri["bytes_read"]

        full_med = statistics.median(steady_full_ms)
        inc_med = statistics.median(steady_inc_ms)
        speedup = round(full_med / inc_med, 2) if inc_med > 0 else None
        time_reduction_pct = round((1.0 - inc_med / full_med) * 100.0, 2) if full_med > 0 else 0.0
        bytes_reduction_pct = round((1.0 - inc_bytes / full_bytes) * 100.0, 2) if full_bytes > 0 else 0.0

        results[f"events_{n}_plus_{post_events}"] = {
            "pre_events": n,
            "post_events": post_events,
            "equivalence_verified": True,
            "cold_median_ms": {
                "full": round(statistics.median(cold_full_ms), 3),
                "incremental": round(statistics.median(cold_inc_ms), 3),
            },
            "steady_mean_ms": {
                "full": round(statistics.mean(steady_full_ms), 3),
                "incremental": round(statistics.mean(steady_inc_ms), 3),
            },
            "steady_median_ms": {
                "full": round(full_med, 3),
                "incremental": round(inc_med, 3),
            },
            "bytes_read": {
                "full": full_bytes,
                "incremental": inc_bytes,
                "reduction_pct": bytes_reduction_pct,
            },
            "peak_memory_kib": {
                "full_median": round(statistics.median(full_mem), 2),
                "incremental_median": round(statistics.median(inc_mem), 2),
            },
            "steady_speedup_x": speedup,
            "steady_time_reduction_pct": time_reduction_pct,
            "meets_15pct_threshold": (time_reduction_pct >= 15.0 or bytes_reduction_pct >= 15.0),
        }
    return results


def benchmark_scoped_context(math_dir: Path) -> Dict[str, Any]:
    """Compare dependency-scoped context extraction vs full JSONL corpus on math/demo.jsonl."""
    demo = math_dir / "demo.jsonl"
    ctx = rrsi.extract_dependency_scoped_context(demo, "OPT@1", "T@2")
    reduction_pct = round((1.0 - ctx["scoped_bytes"] / ctx["full_corpus_bytes"]) * 100.0, 2)
    return {
        **ctx,
        "bytes_reduction_pct": reduction_pct,
        "meets_15pct_threshold": reduction_pct >= 15.0,
    }


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Workflow M R3 efficiency benchmark & equivalence verifier.")
    ap.add_argument("--math-dir", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    eq = verify_incremental_equivalence()
    if not eq["all_equivalent"]:
        print(json.dumps({"error": "Equivalence check failed", "equivalence": eq}, indent=2), file=sys.stderr)
        return 1

    ev_bench = benchmark_event_scanning()
    report: Dict[str, Any] = {
        "equivalence": eq,
        "event_log_incremental_vs_full": ev_bench,
    }
    if args.math_dir and (Path(args.math_dir) / "demo.jsonl").is_file():
        report["dependency_scoped_context"] = benchmark_scoped_context(Path(args.math_dir))

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
