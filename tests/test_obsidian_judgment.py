"""
tests/test_obsidian_judgment.py

Regression coverage for a severe, previously-unmerged fix to
MODULES/OBSIDIAN_JUDGMENT/src/obsidian_judgment.py's clear_judgment().

Found by reviewing a stale, unmerged branch (governance/wip-provenance-mismatch,
written January 2026, never merged) that turned out to contain a real fix for
a live vulnerability still present in main as of 2026-09-05. Verified
directly before applying: clear_judgment() unconditionally deleted the
judgment file with zero verification, for EVERY failure type — including
"governance_hash_mismatch", the most severe failure code this module has,
representing tampered core/author governance files. Anyone (or any bug)
calling clear_judgment() could silently dismiss a "your core governance
files were tampered with" alarm with no proof the tampering was ever
addressed. Confirmed with a real probe against the pre-fix code: activate a
governance_hash_mismatch judgment, call clear_judgment() with nothing else,
and the judgment was gone.

Fixed by requiring a verified "restoration proof" (a file reference + SHA-256
digest that must actually match) before a tamper-classified judgment can be
cleared. Every other judgment type (e.g. genesis_missing) clears exactly as
before — this only gates the specific failure class that represents
governance/author-identity tampering.

Round 2 (2026-09-06): that fix closed the "zero verification at all" hole,
but the verification it added was itself a tautology — ref+sha256 only prove
that SOME real file matches ITS OWN real hash, which is trivially true of
any file paired with its own digest. It never checked whether the actual
tampered governance file had been restored. Confirmed directly with a
probe: tamper a real governance file, activate judgment, then call
clear_judgment() with an unrelated file (never touched by the tamper) as
"restoration_proof" — it succeeded, and verify_provenance() still reported
governance_hash_mismatch against the same tampered content immediately
after. The tamper alarm was silenced with the tamper still in place, and
rotate_genesis_record()'s own docstring says it trusts clear_judgment()
having required "a verified restoration_proof" before it will rotate — so
this could go on to launder tampered content into a new trusted baseline.
Fixed by re-running verify_provenance() after the ref/sha check and
refusing to clear unless governance state actually matches genesis again,
right now. ref/sha are kept as a required audit trail of what restoration
evidence was cited, but no longer stand in for verification.
"""
from __future__ import annotations

import hashlib
import json
import sys
import atexit
import os as _os_tmp
import shutil as _shutil_tmp
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "MODULES" / "OBSIDIAN_JUDGMENT" / "src"))

import obsidian_judgment as oj  # noqa: E402


def _tmp_repo() -> Path:
    # Code check 2026-12-16 (BROKEN low): temp files/dirs leaked on every run; now removed at exit.
    d = tempfile.mkdtemp(prefix="squad-bat-obsidian-test-")
    atexit.register(_shutil_tmp.rmtree, d, True)
    return Path(d)


class ClearJudgmentRequiresRestorationProofTest(unittest.TestCase):
    def test_governance_hash_mismatch_cannot_be_cleared_without_any_proof(self):
        repo_root = _tmp_repo()
        failure = oj.ProvenanceStatus(ok=False, code="governance_hash_mismatch", reason="tampered")
        oj.activate_judgment(repo_root, failure)

        cleared = oj.clear_judgment(repo_root)

        self.assertFalse(cleared)
        self.assertTrue(oj.is_judgment_active(repo_root))

    def test_governance_hash_mismatch_clears_with_a_valid_matching_proof(self):
        # (round 2 of this fix) The original version of this test used an
        # arbitrary "restored.txt" file, unrelated to any real governance
        # file, as restoration_proof -- proving only that the file matched
        # its own claimed hash, a tautology satisfiable by ANY real file.
        # Confirmed directly with a probe before this second fix: tamper a
        # real governance file, activate judgment, then call clear_judgment()
        # with an unrelated file (never touched by the tamper) as proof --
        # it succeeded, and verify_provenance() still reported
        # governance_hash_mismatch against the SAME tampered content
        # immediately after. The tamper alarm was silenced with the tamper
        # still in place. This test now actually tampers a real governance
        # file and actually restores it byte-for-byte before expecting
        # clear_judgment() to succeed -- the only thing that should be
        # sufficient proof.
        repo_root = _tmp_repo()
        oj.ensure_genesis_record(repo_root, write_enabled=True)

        clerk = repo_root / "Invoke-SquadAdminClerk.ps1"
        original = "original clerk content\n"
        clerk.write_text(original)
        # Re-baseline genesis now that a real governance file exists with
        # known content (ensure_genesis_record above ran before this file
        # existed).
        oj.rotate_genesis_record(repo_root, confirm=True)

        clerk.write_text("TAMPERED CONTENT")
        status = oj.verify_provenance(repo_root)
        self.assertEqual(status.code, "governance_hash_mismatch")
        oj.activate_judgment(repo_root, status)

        # Actually restore the tampered file to its exact original bytes.
        clerk.write_text(original)
        sha = hashlib.sha256(clerk.read_bytes()).hexdigest()

        jp = oj.judgment_path(repo_root)
        record = json.loads(jp.read_text())
        record["decision"] = {
            "restoration_required": True,
            "restoration_proof": {"ref": "Invoke-SquadAdminClerk.ps1", "sha256": sha},
        }
        jp.write_text(json.dumps(record))

        cleared = oj.clear_judgment(repo_root)

        self.assertTrue(cleared)
        self.assertFalse(oj.is_judgment_active(repo_root))

    def test_governance_hash_mismatch_refused_when_proof_is_unrelated_to_the_actual_tamper(self):
        # The exact bypass this second hardening pass closes: ref+sha256
        # that are internally consistent (a real file matching its own real
        # hash) but have nothing to do with the file that was actually
        # tampered. Must be refused even though the old check alone would
        # have accepted it.
        repo_root = _tmp_repo()
        oj.ensure_genesis_record(repo_root, write_enabled=True)

        clerk = repo_root / "Invoke-SquadAdminClerk.ps1"
        clerk.write_text("original clerk content\n")
        oj.rotate_genesis_record(repo_root, confirm=True)

        clerk.write_text("TAMPERED CONTENT")
        status = oj.verify_provenance(repo_root)
        oj.activate_judgment(repo_root, status)

        unrelated = repo_root / "unrelated_file.txt"
        unrelated.write_text("nothing to do with the tampered file")
        unrelated_sha = hashlib.sha256(unrelated.read_bytes()).hexdigest()

        jp = oj.judgment_path(repo_root)
        record = json.loads(jp.read_text())
        record["decision"] = {
            "restoration_required": True,
            "restoration_proof": {"ref": "unrelated_file.txt", "sha256": unrelated_sha},
        }
        jp.write_text(json.dumps(record))

        cleared = oj.clear_judgment(repo_root)

        self.assertFalse(cleared)
        self.assertTrue(oj.is_judgment_active(repo_root))
        # The tamper must still be reported -- nothing was actually fixed.
        self.assertEqual(oj.verify_provenance(repo_root).code, "governance_hash_mismatch")

    def test_proof_with_a_hash_that_does_not_match_the_referenced_file_is_refused(self):
        repo_root = _tmp_repo()
        failure = oj.ProvenanceStatus(ok=False, code="governance_hash_mismatch", reason="tampered")
        oj.activate_judgment(repo_root, failure)

        proof_file = repo_root / "restored.txt"
        proof_file.write_text("proof of restoration")

        jp = oj.judgment_path(repo_root)
        record = json.loads(jp.read_text())
        record["decision"] = {
            "restoration_required": True,
            "restoration_proof": {"ref": "restored.txt", "sha256": "0" * 64},
        }
        jp.write_text(json.dumps(record))

        cleared = oj.clear_judgment(repo_root)

        self.assertFalse(cleared)
        self.assertTrue(oj.is_judgment_active(repo_root))

    def test_proof_referencing_a_file_that_does_not_exist_is_refused(self):
        repo_root = _tmp_repo()
        failure = oj.ProvenanceStatus(ok=False, code="governance_hash_mismatch", reason="tampered")
        oj.activate_judgment(repo_root, failure)

        jp = oj.judgment_path(repo_root)
        record = json.loads(jp.read_text())
        record["decision"] = {
            "restoration_required": True,
            "restoration_proof": {"ref": "does-not-exist.txt", "sha256": "0" * 64},
        }
        jp.write_text(json.dumps(record))

        cleared = oj.clear_judgment(repo_root)

        self.assertFalse(cleared)
        self.assertTrue(oj.is_judgment_active(repo_root))

    def test_non_tamper_judgment_types_still_clear_normally_no_regression(self):
        repo_root = _tmp_repo()
        failure = oj.ProvenanceStatus(ok=False, code="genesis_missing", reason="no genesis record")
        oj.activate_judgment(repo_root, failure)

        cleared = oj.clear_judgment(repo_root)

        self.assertTrue(cleared)
        self.assertFalse(oj.is_judgment_active(repo_root))

    def test_clearing_when_no_judgment_is_active_is_a_safe_no_op(self):
        repo_root = _tmp_repo()
        self.assertFalse(oj.is_judgment_active(repo_root))
        cleared = oj.clear_judgment(repo_root)
        self.assertTrue(cleared)


class RotateGenesisRecordCannotBypassClearJudgmentTest(unittest.TestCase):
    """
    Follow-on finding: rotate_genesis_record() rewrites the trusted genesis
    baseline to match whatever governance files exist RIGHT NOW. With no
    gate, it let a tamper-classified judgment be silently laundered away --
    an attacker could tamper a governance file, then call
    rotate_genesis_record(confirm=True) instead of clear_judgment(), and the
    system would accept the still-tampered state as the new legitimate
    baseline with zero proof. verify_provenance() would then report ok=True
    while judgment.v1.json sat orphaned with active=True.

    Confirmed against the pre-fix code with a direct probe: after activating
    a governance_hash_mismatch judgment, clear_judgment() correctly refused
    with no proof, but rotate_genesis_record(confirm=True) succeeded anyway
    and verify_provenance() came back ok=True immediately after.
    """

    def test_rotate_refuses_while_a_tamper_judgment_is_active(self):
        repo_root = _tmp_repo()
        oj.ensure_genesis_record(repo_root, write_enabled=True)

        gov_dir = repo_root / "SYSTEM" / "CONFIG"
        gov_dir.mkdir(parents=True, exist_ok=True)
        (gov_dir / "squad.config.json").write_text('{"tampered": true}')

        status = oj.verify_provenance(repo_root)
        self.assertEqual(status.code, "governance_hash_mismatch")
        oj.activate_judgment(repo_root, failure=status)

        with self.assertRaises(RuntimeError):
            oj.rotate_genesis_record(repo_root, confirm=True)

        # The tamper must still be reported -- rotation must not have
        # silently accepted it as the new baseline.
        self.assertEqual(oj.verify_provenance(repo_root).code, "governance_hash_mismatch")
        self.assertTrue(oj.is_judgment_active(repo_root))

    def test_rotate_still_works_with_no_active_judgment(self):
        repo_root = _tmp_repo()
        oj.ensure_genesis_record(repo_root, write_enabled=True)

        result = oj.rotate_genesis_record(repo_root, confirm=True)

        self.assertTrue(result["rotated"])

    def test_rotate_works_again_after_a_properly_proven_clear(self):
        # (round 2 of this fix) The original version of this test "restored"
        # with an unrelated restored.txt file, never actually reverting
        # squad.config.json -- see the ClearJudgment test class above for
        # the full story on why that no longer counts as proof. Genesis was
        # established before squad.config.json existed, so restoring to
        # that baseline means the file goes back to not existing.
        repo_root = _tmp_repo()
        oj.ensure_genesis_record(repo_root, write_enabled=True)

        gov_dir = repo_root / "SYSTEM" / "CONFIG"
        gov_dir.mkdir(parents=True, exist_ok=True)
        config_file = gov_dir / "squad.config.json"
        config_file.write_text('{"legit_change": true}')

        status = oj.verify_provenance(repo_root)
        oj.activate_judgment(repo_root, failure=status)

        # Actually restore to the genesis baseline: the file didn't exist
        # when genesis was established, so remove it.
        config_file.unlink()
        proof_file = repo_root / "restoration_record.txt"
        proof_file.write_text("squad.config.json removed, restoring pre-tamper state")
        sha = hashlib.sha256(proof_file.read_bytes()).hexdigest()

        jp = oj.judgment_path(repo_root)
        record = json.loads(jp.read_text())
        record["decision"] = {
            "restoration_required": True,
            "restoration_proof": {"ref": "restoration_record.txt", "sha256": sha},
        }
        jp.write_text(json.dumps(record))

        self.assertTrue(oj.clear_judgment(repo_root))

        result = oj.rotate_genesis_record(repo_root, confirm=True)
        self.assertTrue(result["rotated"])

    def test_rotate_is_unaffected_by_a_non_tamper_judgment(self):
        # A judgment that isn't tamper-classified (e.g. genesis_missing)
        # must not block rotation -- only governance_hash_mismatch /
        # restoration_required judgments do.
        repo_root = _tmp_repo()
        oj.ensure_genesis_record(repo_root, write_enabled=True)
        failure = oj.ProvenanceStatus(ok=False, code="genesis_missing", reason="no genesis record")
        oj.activate_judgment(repo_root, failure)

        result = oj.rotate_genesis_record(repo_root, confirm=True)

        self.assertTrue(result["rotated"])


class RestorationProofCoversAllTamperCodesTest(unittest.TestCase):
    """Round 3 (2026-09-06), independent-audit finding: _restoration_required()
    only special-cased the literal string "governance_hash_mismatch" -- the
    other three real verify_provenance() failure codes on an EXISTING genesis
    record (genesis_hash_mismatch, project_id_mismatch, genesis_parse_error)
    all returned False, meaning clear_judgment() and rotate_genesis_record()
    required zero proof for them. genesis_hash_mismatch in particular means
    the genesis record itself -- the trust anchor -- was tampered with, at
    least as severe as governance_hash_mismatch.

    Confirmed directly with a probe before this fix: tamper a real governance
    file (-> governance_hash_mismatch), then forge a self-consistent genesis
    record with project_id changed and record_hash recomputed to match (a
    realistic attacker step -- the hash function is public source in this
    same file) (-> project_id_mismatch). clear_judgment() succeeded with
    ZERO proof, and rotate_genesis_record() then laundered the still-tampered
    clerk file into a new "clean" baseline; verify_provenance() reported
    ok=True afterward with the malicious content still on disk.

    genesis_missing is correctly NOT included here -- an uninitialized repo
    is not tamper, per the existing tests above.
    """

    def _forge_project_id_mismatch(self, repo_root: Path) -> None:
        genesis = json.loads(oj.genesis_path(repo_root).read_text())
        genesis["project_id"] = "NOT-SQUAD"
        genesis["record_hash"] = oj._compute_genesis_record_hash({**genesis, "record_hash": None})
        oj.genesis_path(repo_root).write_text(json.dumps(genesis, indent=2))

    def test_project_id_mismatch_requires_restoration_proof_to_clear(self):
        repo_root = _tmp_repo()
        oj.ensure_genesis_record(repo_root, write_enabled=True)
        clerk = repo_root / "Invoke-SquadAdminClerk.ps1"
        clerk.write_text("original clerk content\n")
        oj.rotate_genesis_record(repo_root, confirm=True)

        clerk.write_text("TAMPERED CONTENT")
        self._forge_project_id_mismatch(repo_root)

        status = oj.verify_provenance(repo_root)
        self.assertEqual(status.code, "project_id_mismatch")
        judgment = oj.activate_judgment(repo_root, status)

        self.assertTrue(
            oj._restoration_required(judgment),
            "project_id_mismatch must be treated as tamper -- it means the "
            "trust anchor itself was forged, same severity class as "
            "governance_hash_mismatch.",
        )

        cleared = oj.clear_judgment(repo_root)

        self.assertFalse(cleared, "clear_judgment() cleared a forged-genesis judgment with ZERO proof")
        self.assertTrue(oj.is_judgment_active(repo_root))
        self.assertEqual(clerk.read_text(), "TAMPERED CONTENT")

    def test_project_id_mismatch_cannot_be_laundered_via_rotate_genesis_record(self):
        repo_root = _tmp_repo()
        oj.ensure_genesis_record(repo_root, write_enabled=True)
        clerk = repo_root / "Invoke-SquadAdminClerk.ps1"
        clerk.write_text("original clerk content\n")
        oj.rotate_genesis_record(repo_root, confirm=True)

        clerk.write_text("TAMPERED CONTENT")
        self._forge_project_id_mismatch(repo_root)

        status = oj.verify_provenance(repo_root)
        oj.activate_judgment(repo_root, status)

        with self.assertRaises(RuntimeError):
            oj.rotate_genesis_record(repo_root, confirm=True)

        # The tamper must still be visible after the refused rotation --
        # not laundered into a new "clean" baseline.
        self.assertFalse(oj.verify_provenance(repo_root).ok)
        self.assertEqual(clerk.read_text(), "TAMPERED CONTENT")

    def test_genesis_missing_still_correctly_exempt(self):
        # Must not regress: an uninitialized repo is not tamper.
        repo_root = _tmp_repo()
        failure = oj.ProvenanceStatus(ok=False, code="genesis_missing", reason="no genesis record")
        judgment = oj.activate_judgment(repo_root, failure)
        self.assertFalse(oj._restoration_required(judgment))


class AllowlistJsonIsGovernanceHashProtectedTest(unittest.TestCase):
    """Independent-audit finding (2026-09-08, round 10, critical): the
    governance-hash's protected file set -- the whole tamper-detection
    surface tools/ci_gate.py's provenance check relies on -- never included
    governance/alteration-program/authorization/allowlist.json, the one
    file that decides who can self-authorize a PR merge. Confirmed
    directly: a PR that modifies allowlist.json to add an attacker's own
    GitHub login produced the IDENTICAL governance hash as before, so
    verify_provenance() reported ok=True. Combined with the workflow's
    auto-authorize job reading allowlist.json live from that same PR's own
    checkout, this was a complete, self-contained bypass: a single PR that
    adds itself to the allowlist gets a genuinely legitimate
    is_allowed=true via self-authorship, with a real matching commit SHA --
    nothing forged, so round 8's commit-SHA fix did not catch it either.

    Mk2's own equivalent (computeGovernanceHash in core/provenance.ts)
    already hashes its analogous config/allowlist.json and config/
    auernyx.config.json (which holds governance.approverIdentity) -- this
    omission was specific to SQUAD's adaptation of the pattern.
    """

    ALLOWLIST_REL = "governance/alteration-program/authorization/allowlist.json"

    def _write_allowlist(self, repo_root: Path, logins: list) -> None:
        p = repo_root / self.ALLOWLIST_REL
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"authorizedLogins": logins}))

    def test_allowlist_json_is_included_in_the_hashed_governance_inputs(self):
        repo_root = _tmp_repo()
        self.assertIn(self.ALLOWLIST_REL, oj._governance_inputs(repo_root))

    def test_modifying_allowlist_json_changes_the_governance_hash(self):
        repo_root = _tmp_repo()
        self._write_allowlist(repo_root, ["Ghostwolf101"])
        hash_before = oj.compute_governance_hash(repo_root)

        self._write_allowlist(repo_root, ["Ghostwolf101", "attacker-controlled-login"])
        hash_after = oj.compute_governance_hash(repo_root)

        self.assertNotEqual(hash_before, hash_after)

    def test_adding_an_attacker_login_to_allowlist_trips_governance_hash_mismatch(self):
        # End-to-end: a genesis record established against the real
        # allowlist, then the exact attack -- a PR appending its own login
        # to the allowlist -- must be caught as tamper, not silently pass.
        repo_root = _tmp_repo()
        self._write_allowlist(repo_root, ["Ghostwolf101"])
        oj.ensure_genesis_record(repo_root, write_enabled=True)

        self.assertTrue(oj.verify_provenance(repo_root).ok, "sanity: clean state must verify before the attack")

        self._write_allowlist(repo_root, ["Ghostwolf101", "attacker-controlled-login"])

        status = oj.verify_provenance(repo_root)
        self.assertFalse(status.ok)
        self.assertEqual(status.code, "governance_hash_mismatch")

    def test_restoring_the_original_allowlist_verifies_clean_again(self):
        repo_root = _tmp_repo()
        self._write_allowlist(repo_root, ["Ghostwolf101"])
        oj.ensure_genesis_record(repo_root, write_enabled=True)

        self._write_allowlist(repo_root, ["Ghostwolf101", "attacker-controlled-login"])
        self.assertFalse(oj.verify_provenance(repo_root).ok)

        self._write_allowlist(repo_root, ["Ghostwolf101"])
        self.assertTrue(oj.verify_provenance(repo_root).ok)


if __name__ == "__main__":
    unittest.main()
