#!/usr/bin/env python3
"""Tests for R3 incremental event-log equivalence and efficiency improvement."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

CANDIDATE = Path(__file__).resolve().parents[1]
TOOLS_META = CANDIDATE / "tools" / "meta_opt"
sys.path.insert(0, str(TOOLS_META))

import bench_efficiency as be  # noqa: E402


class EfficiencyAndEquivalenceTests(unittest.TestCase):
    def test_incremental_equivalence_across_append_dup_backfill_and_rotation(self):
        eq = be.verify_incremental_equivalence()
        self.assertTrue(eq["all_equivalent"], eq)

    def test_incremental_measurably_beats_full_scan_on_large_log(self):
        bench = be.benchmark_event_scanning(sizes=[5000], post_events=20, cold_runs=1, steady_pairs=5)
        row = bench["events_5000_plus_20"]
        self.assertTrue(row["equivalence_verified"])
        self.assertTrue(row["meets_15pct_threshold"], row)
        self.assertLess(row["bytes_read"]["incremental"], row["bytes_read"]["full"])
        self.assertLess(row["steady_median_ms"]["incremental"], row["steady_median_ms"]["full"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
