"""
tests/test_division_order_2026_12_17.py

The coordinator used a thread pool and collected division results in the
order they finished. The same intake then gave a differently ordered
primary_path, next_actions and immediate_contacts from run to run (10 runs of
the 8-need intake below gave 9 different summaries). Divisions now run one at
a time, in the order the intake lists its domains. Same input, same output.

Made-up intake only.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import _test_receipts_isolation  # noqa: F401,E402 -- sets SQUAD_BAT_RECEIPTS_DIR before any coordinator run

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "AGENTS" / "CORE" / "PATHFINDER"))

import questionnaire_intake_bridge_v1 as bridge  # noqa: E402
import pf_coordinator_v1 as coordinator  # noqa: E402

ALL_EIGHT_NEEDS = {
    "service_status": "veteran",
    "discharge": "general_uhc",
    "era": ["vietnam"],
    "need": ["housing", "medical", "claims", "benefits", "toxic_exposure",
             "employment", "business", "legal"],
    "location": {"state": "tx"},
}

RUNS = 6


def _run():
    intake = bridge.build_coordinator_intake(ALL_EIGHT_NEEDS, case_id="CASE_TEST_ORDER")
    return intake, coordinator.run_coordinator(intake)


class DivisionOrderTest(unittest.TestCase):
    def test_same_intake_gives_the_same_summary_every_run(self):
        summaries = {json.dumps(_run()[1]["synthesis"], sort_keys=True) for _ in range(RUNS)}
        self.assertEqual(len(summaries), 1, f"{len(summaries)} different summaries in {RUNS} runs")

    def test_divisions_come_back_in_the_intake_order(self):
        for _ in range(RUNS):
            intake, result = _run()
            got = [r["domain"] for r in result["division_results"]]
            self.assertGreater(len(got), 1)
            wanted = [d for d in intake["domains"] if d in got]
            self.assertEqual(got, wanted)

    def test_no_thread_pool(self):
        # Cloudflare Python Workers can't start threads; run order must not
        # depend on them anywhere.
        self.assertFalse(hasattr(coordinator, "ThreadPoolExecutor"))
        self.assertFalse(hasattr(coordinator, "as_completed"))


if __name__ == "__main__":
    unittest.main()
