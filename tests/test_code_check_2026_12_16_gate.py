"""
Code check 2026-12-16, C31 (high): the allowlist was read from the PR's own
checkout, so a PR adding its author to allowlist.json + rotating genesis in
the same change passed the gate (confirmed on a throwaway clone, and the fix
re-checked the same way: old gate PASS, new gate FAIL).
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
import unittest.mock as mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import ci_gate  # noqa: E402

BASE = json.dumps({"authorizedLogins": ["Ghostwolf101"]})


class C31BaseBranchAllowlistTest(unittest.TestCase):
    def test_allowlist_comes_from_base_branch_when_base_ref_given(self):
        calls = []

        def fake_run(cmd, cwd=None):
            calls.append(cmd)
            return BASE
        with mock.patch.object(ci_gate, "run", side_effect=fake_run):
            data = ci_gate.load_allowlist("abc123")
        self.assertEqual(data["authorizedLogins"], ["Ghostwolf101"])
        self.assertIn("show", calls[0])
        self.assertTrue(calls[0][-1].startswith("abc123:"))

    def test_genesis_change_without_authorization_fails(self):
        with mock.patch.dict(os.environ, {"SQUAD_GENESIS_AUTHORIZED_BY": ""}):
            with self.assertRaises(SystemExit) as cm:
                ci_gate.assert_genesis_change_authorized([ci_gate.PREFIX + ci_gate.GENESIS_REL], "abc123")
        self.assertIn("genesis", str(cm.exception))

    def test_genesis_change_by_non_base_login_fails(self):
        with mock.patch.object(ci_gate, "run", return_value=BASE), \
             mock.patch.dict(os.environ, {"SQUAD_GENESIS_AUTHORIZED_BY": "attacker-login"}):
            with self.assertRaises(SystemExit):
                ci_gate.assert_genesis_change_authorized([ci_gate.PREFIX + ci_gate.GENESIS_REL], "abc123")

    def test_genesis_change_by_base_allowlisted_login_passes(self):
        with mock.patch.object(ci_gate, "run", return_value=BASE), \
             mock.patch.dict(os.environ, {"SQUAD_GENESIS_AUTHORIZED_BY": "Ghostwolf101"}):
            ci_gate.assert_genesis_change_authorized([ci_gate.PREFIX + ci_gate.GENESIS_REL], "abc123")

    def test_workflow_reads_allowlist_from_base(self):
        wf = (REPO_ROOT / ".github/workflows/squad-alteration-gate.yml").read_text()
        self.assertIn('f"origin/{os.environ[\'BASE_REF\']}:{allowlist_path}"', wf)
        self.assertNotIn("with open(allowlist_path", wf)
        self.assertIn("SQUAD_GENESIS_AUTHORIZED_BY: ${{ needs.auto-authorize.outputs.authorized_by }}", wf)


if __name__ == "__main__":
    unittest.main()
