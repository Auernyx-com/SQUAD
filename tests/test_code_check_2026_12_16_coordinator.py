"""
Code check 2026-12-16 -- coordinator fixes C5, C6, C7, C8, C16.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import _test_receipts_isolation  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "AGENTS" / "CORE" / "PATHFINDER"))

import pf_coordinator_v1 as coord  # noqa: E402


class C5C6DivisionStatusTest(unittest.TestCase):
    def _div(self, tmp, body):
        p = Path(tmp) / "fake_div.py"
        p.write_text(body, encoding="utf-8")
        return {"division_id": "fake-division", "domain": "LEGAL", "entry": str(p)}

    def test_throwing_division_is_failed_not_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            div = self._div(tmp, "def run(intake):\n    raise ValueError('boom')\n")
            r = coord.invoke_division(div, {"discharge": "honorable"})
        self.assertEqual(r["status"], "FAILED")
        self.assertIn("ValueError", r["error"])
        self.assertNotIn("boom", r["result_summary"])  # internal text kept out of the veteran-facing summary

    def test_needs_input_without_summary_does_not_say_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            div = self._div(tmp, "def run(intake):\n    return {'status': 'NEEDS_INPUT', 'questions': ['What state?']}\n")
            r = coord.invoke_division(div, {})
        self.assertEqual(r["status"], "NEEDS_INPUT")
        self.assertNotIn("completed", r["result_summary"].lower())

    def test_missing_entry_is_failed(self):
        r = coord.invoke_division({"division_id": "x", "domain": "LEGAL", "entry": "no/such/file.py"}, {})
        self.assertEqual(r["status"], "FAILED")

    def test_unconfigured_entry_is_still_skipped(self):
        r = coord.invoke_division({"division_id": "x", "domain": "LEGAL", "entry": ""}, {})
        self.assertEqual(r["status"], "SKIPPED")


class C7SynthesisConfidenceTest(unittest.TestCase):
    def test_one_completed_three_needs_input_is_not_high(self):
        results = [{"domain": "HOUSING", "status": "COMPLETED", "confidence": 100}] + [
            {"domain": d, "status": "NEEDS_INPUT", "confidence": 45} for d in ("MEDICAL", "LEGAL", "CLAIMS")]
        syn = coord.synthesize(results, [], [])
        self.assertLess(syn["confidence"], 80)
        self.assertNotIn("High", syn["confidence_label"])
        self.assertIn("Partial", syn["confidence_label"])

    def test_all_completed_can_still_be_high(self):
        results = [{"domain": "HOUSING", "status": "COMPLETED", "confidence": 100}]
        self.assertIn("High", coord.synthesize(results, [], [])["confidence_label"])


class C8StopReceiptsTest(unittest.TestCase):
    def _receipts(self):
        d = Path(os.environ["SQUAD_BAT_RECEIPTS_DIR"])
        return set(d.glob("COORD_*.json")) if d.exists() else set()

    def test_fail_closed_writes_a_receipt(self):
        before = self._receipts()
        with self.assertRaises(SystemExit) as cm:
            coord.run_coordinator({"schema": "not-a-real-schema"})
        self.assertIn("FAIL-CLOSED", str(cm.exception))
        new = self._receipts() - before
        self.assertEqual(len(new), 1)
        rec = json.loads(next(iter(new)).read_text())
        self.assertEqual(rec["coordinator_status"], "FAILED_CLOSED")

    def test_missing_config_is_setup_error_not_fail_closed(self):
        before = self._receipts()
        with mock.patch.object(coord, "REPO_ROOT", Path(tempfile.gettempdir()) / "squad-no-such-root"):
            with self.assertRaises(SystemExit) as cm:
                coord.load_division_registry()
        self.assertIn("SETUP_ERROR", str(cm.exception))
        self.assertNotIn("FAIL-CLOSED", str(cm.exception))
        new = self._receipts() - before
        self.assertEqual(len(new), 1)
        self.assertEqual(json.loads(next(iter(new)).read_text())["coordinator_status"], "SETUP_ERROR")


class C16ReceiptPathTest(unittest.TestCase):
    def test_case_id_cannot_escape_receipts_dir(self):
        d = Path(os.environ["SQUAD_BAT_RECEIPTS_DIR"]).resolve()
        p = coord.write_receipt({"case_id": "../../evil", "timestamp": "2026-12-16T00:00:00Z"})
        self.assertEqual(p.resolve().parent, d)
        self.assertNotIn("..", p.name)


if __name__ == "__main__":
    unittest.main()
