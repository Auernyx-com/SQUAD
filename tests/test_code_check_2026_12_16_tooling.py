"""
Code check 2026-12-16 -- governance / tooling fixes:
C15 (judgment unreadable = no judgment; clear deleted the file),
C32 (classify_changes missed governed paths; git errors parsed as files),
C34 (ledger resume after a newer append broke the chain),
C35 (silent HEAD self-heal; receipt filename path traversal),
C36 (branch CLI always exit 0),
C38 (fail-open checks: malformed judgment, missing module/data/scope),
C41 (validators: 0 files = pass; division config never checked),
C42 (state shard generator: "walk-in eligible", false fallback note, set order).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools" / "ygg"))
sys.path.insert(0, str(REPO_ROOT / "tools" / "qa"))
sys.path.insert(0, str(REPO_ROOT / "MODULES" / "OBSIDIAN_JUDGMENT" / "src"))

import classify_changes as cc  # noqa: E402
import ledger_v1 as lg  # noqa: E402
import obsidian_judgment as oj  # noqa: E402


def _tmp(test: unittest.TestCase, prefix: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    test.addCleanup(shutil.rmtree, d, True)
    return d


def _env(event_id: str, digest: str) -> dict:
    return {"canonical_event_id": event_id, "canonical_payload_digest": digest,
            "parser_version": "p1", "branch_id": "b1"}


def _decision() -> dict:
    return {"decision": "advisory", "reason_codes": [], "evidence_refs": [],
            "receipt": {"received_payload_digest": "x", "recomputed_payload_digest": "x", "match": True}}


def _run(*args: str, cwd: Path | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=str(cwd or REPO_ROOT), input=stdin,
                          capture_output=True, text=True, timeout=60)


class C15C38JudgmentFailClosedTest(unittest.TestCase):
    def test_unreadable_judgment_file_counts_as_active(self):
        root = _tmp(self, "c15-")
        oj.provenance_dir(root).mkdir(parents=True)
        oj.judgment_path(root).write_text("{not json", encoding="utf-8")
        self.assertTrue(oj.is_judgment_active(root))
        self.assertFalse(oj.clear_judgment(root))  # needs proof, none given
        self.assertTrue(oj.judgment_path(root).is_file())

    def test_malformed_failure_shape_requires_restoration_proof(self):
        self.assertTrue(oj._restoration_required({"active": True, "failure": "tampered"}))

    def test_cleared_judgment_is_archived_not_deleted(self):
        root = _tmp(self, "c15-")
        oj.activate_judgment(root, oj.ProvenanceStatus(ok=False, code="genesis_missing", reason="new repo"))
        self.assertTrue(oj.clear_judgment(root))
        self.assertFalse(oj.judgment_path(root).exists())
        kept = list(oj.provenance_dir(root).glob("judgment.v1.cleared-*.json"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(json.loads(kept[0].read_text())["failure"]["code"], "genesis_missing")


class C38FailOpenChecksTest(unittest.TestCase):
    def test_obsidian_check_fails_when_module_missing(self):
        r = _run("tools/qa/check_obsidian_judgment.py", "--root", str(_tmp(self, "c38-")))
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("module_missing", r.stdout)

    def test_module_validator_fails_with_no_data(self):
        r = _run("MODULES/RESOURCES_NONPROFITS/VALIDATION/validate_registry.py", "--module-root", str(_tmp(self, "c38-")))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL", r.stdout)

    def test_registry_validator_fails_with_no_scope(self):
        r = _run("tools/qa/validate_nonprofit_registry.py", "--root", str(_tmp(self, "c38-")))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAIL", r.stdout)

    def test_ci_requires_genesis(self):
        wf = (REPO_ROOT / ".github/workflows/ci-tests.yml").read_text()
        self.assertIn("check_obsidian_judgment.py --require-genesis", wf)
        self.assertIn("VALIDATION/validate_registry.py", wf)


class C32ClassifyChangesTest(unittest.TestCase):
    def test_governance_paths_are_governed(self):
        for p in ("governance/alteration-program/authorization/allowlist.json",
                  "SYSTEM/META/PROVENANCE/genesis.v1.json",
                  ".github/workflows/squad-alteration-gate.yml",
                  "config/divisions.json"):
            self.assertEqual(cc._risk_group(cc._category_for_path(p)), "governed", p)
        self.assertEqual(cc._risk_group(cc._category_for_path("MODULES/VA_BENEFITS/src/x.py")), "agents")

    def test_git_error_stops_instead_of_parsing_as_files(self):
        with self.assertRaises(SystemExit):
            cc._run_git(["status", "--porcelain=v1"], _tmp(self, "c32-"))


class C34C35LedgerTest(unittest.TestCase):
    def test_resumed_orphan_receipt_is_rebuilt_on_the_real_tail(self):
        canon = _tmp(self, "c34-")
        paths = lg.ReceiptPaths(canon_root=canon)
        lg.append_receipt(canon_root=canon, envelope=_env("e1", "d1"), decision_obj=_decision(), input_source="t", agent_version="a@1")
        # e2: receipt written, then crash before INDEX / digest / HEAD.
        head_before = paths.head_file.read_text()
        index_before = paths.index_file.read_text()
        digest_before = paths.digest_index_file.read_text()
        lg.append_receipt(canon_root=canon, envelope=_env("e2", "d2"), decision_obj=_decision(), input_source="t", agent_version="a@1")
        paths.head_file.write_text(head_before)
        paths.index_file.write_text(index_before)
        paths.digest_index_file.write_text(digest_before)
        # A newer receipt lands first, then e2 is retried.
        lg.append_receipt(canon_root=canon, envelope=_env("e3", "d3"), decision_obj=_decision(), input_source="t", agent_version="a@1")
        lg.append_receipt(canon_root=canon, envelope=_env("e2", "d2"), decision_obj=_decision(), input_source="t", agent_version="a@1")
        result = lg.verify_chain(canon)
        self.assertTrue(result.ok, result)
        self.assertEqual(result.entries_checked, 3)
        repairs = [json.loads(x) for x in paths.repairs_file.read_text().splitlines()]
        self.assertEqual(repairs[-1]["kind"], "orphaned_receipt_rebuilt")
        self.assertEqual(len(list(paths.receipts_dir.glob("*.orphaned-*"))), 1)

    def test_head_fast_forward_is_recorded(self):
        canon = _tmp(self, "c35-")
        paths = lg.ReceiptPaths(canon_root=canon)
        r1 = lg.append_receipt(canon_root=canon, envelope=_env("h1", "x1"), decision_obj=_decision(), input_source="t", agent_version="a@1")
        lg.append_receipt(canon_root=canon, envelope=_env("h2", "x2"), decision_obj=_decision(), input_source="t", agent_version="a@1")
        paths.head_file.write_text(r1["receipt_hash"] + "\n")
        lg.assert_ledger_head_consistent(paths)
        self.assertIn("head_fast_forward", paths.repairs_file.read_text())

    def test_receipt_filename_cannot_escape_receipts_dir(self):
        name = lg.receipt_filename(canonical_event_id="../../etc/x", agent_receipt_id="ab12")
        self.assertNotIn("/", name)
        self.assertNotIn("..", name)
        self.assertEqual(lg.receipt_filename(canonical_event_id="evt_1", agent_receipt_id="ab12"), "RCT_evt_1_ab12.json")


class C36BranchCliExitCodeTest(unittest.TestCase):
    def test_insufficient_context_is_not_exit_zero(self):
        r = _run("tools/ygg/auernyx_branch_cli.py", "--input", "-", stdin="{}")
        out = json.loads(r.stdout)
        self.assertEqual(out["decision"], "insufficient_context")
        self.assertEqual(r.returncode, 3)

    def test_powershell_wrapper_checks_exit_code(self):
        ps = (REPO_ROOT / "consumers/divisions/lib/DivisionInvoke.ps1").read_text()
        self.assertIn("$cliExit = $LASTEXITCODE", ps)
        self.assertNotIn("ConvertFrom-Json -ErrorAction SilentlyContinue\n    return [pscustomobject]@{ enabled = $true; reason = 'ok'", ps)


class C41ValidatorsTest(unittest.TestCase):
    def test_zero_contract_files_fails(self):
        r = _run("tools/qa/validate_pathfinder_contracts.py", "--root", str(_tmp(self, "c41-")))
        self.assertEqual(r.returncode, 1)
        self.assertIn("0 contract files scanned", r.stdout)

    def test_division_config_is_checked_and_passes_today(self):
        src = (REPO_ROOT / "tools/qa/validate_module_registries.py").read_text()
        self.assertIn("config/divisions.json", src)
        r = _run("tools/qa/validate_module_registries.py")
        self.assertEqual(r.returncode, 0, r.stdout)


class C42StateShardsTest(unittest.TestCase):
    def test_no_shard_says_walk_in_eligible_or_fallback(self):
        data = REPO_ROOT / "MODULES/RESOURCES_NONPROFITS/DATA"
        for f in data.rglob("*.json"):
            text = json.dumps(json.loads(f.read_text(encoding="utf-8")), ensure_ascii=False).lower()
            self.assertNotIn("walk-in eligible", text, f)
            self.assertNotIn("is the fallback when no regional shard", text, f)

    def test_generator_is_deterministic_and_honest(self):
        src = (REPO_ROOT / "tools/generate_state_shards.py").read_text(encoding="utf-8")
        self.assertNotIn("walk-in eligible", src)
        self.assertNotIn("set(city", src)
        self.assertIn("encoding='utf-8'", src)


if __name__ == "__main__":
    unittest.main()
