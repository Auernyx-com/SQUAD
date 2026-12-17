"""
tests/test_alteration_gate_workflow.py

Coverage for two round-7 (2026-09-07) independent-audit findings in
.github/workflows/squad-alteration-gate.yml:

1. THE SCRIPT-INJECTION BUG (high). github.event.pull_request.head.ref --
   the PR's source branch name, fully controlled by whoever opens the PR --
   was spliced directly into `run:` bash blocks via `${{ }}`. GitHub Actions
   performs this substitution as a raw text splice into the step script
   BEFORE bash ever runs, so wrapping the expression in double quotes does
   not protect against it: a branch name containing a `"` followed by shell
   metacharacters (e.g. a `$(...)` command substitution) breaks out of the
   quotes and executes as a real shell command. Reproduced the mechanism
   directly with a crafted payload during the audit. Fixed by passing the
   value through `env:` instead (GitHub Actions sets env vars as real
   environment variable values, never spliced into the script text) and
   referencing it in bash as `"$HEAD_REF"` / `"$BASE_REF"`.

   This test can't spin up a real Actions runner, so it asserts against the
   workflow file's own source text: the vulnerable literal splice patterns
   must be gone, and the env-var indirection must be in place at every spot
   that used to be vulnerable.

2. THE MERE-REQUEST-COUNTS-AS-AUTHORIZATION BUG (medium). The
   auto-authorize job's allowlist check treated being *assigned* to a PR or
   merely *requested* as a reviewer (neither implies the person did
   anything) the same as an actual approval -- an outside actor could
   request review from the one allowlisted login and get `is_allowed=True`
   with zero real involvement from that person. Fixed by dropping
   assignee/requested-reviewer logins from the authorization chain, leaving
   only actual approvals and self-authorship by an allowlisted login.
"""
from __future__ import annotations

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "squad-alteration-gate.yml"


class ScriptInjectionFixTest(unittest.TestCase):
    def setUp(self):
        self.content = WORKFLOW.read_text(encoding="utf-8")

    def test_head_ref_no_longer_spliced_directly_into_run_blocks(self):
        vulnerable_snippets = [
            'git fetch origin "${{ github.event.pull_request.head.ref }}"',
            'git checkout "${{ github.event.pull_request.head.ref }}"',
            'git reset --hard "origin/${{ github.event.pull_request.head.ref }}"',
            'git fetch origin "${{ github.base_ref }}"',
        ]
        for snippet in vulnerable_snippets:
            with self.subTest(snippet=snippet):
                self.assertNotIn(snippet, self.content)

    def test_head_ref_and_base_ref_now_flow_through_env(self):
        required_snippets = [
            'HEAD_REF: ${{ github.event.pull_request.head.ref }}',
            'BASE_REF: ${{ github.base_ref }}',
            'git fetch origin "$HEAD_REF"',
            'git checkout "$HEAD_REF"',
            'git reset --hard "origin/$HEAD_REF"',
            'git fetch origin "$BASE_REF"',
        ]
        for snippet in required_snippets:
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.content)

    def test_checkout_pr_head_branch_step_declares_env(self):
        # The two run: steps that use $HEAD_REF must each declare it via
        # env: immediately above -- not just have the string floating
        # somewhere else in the file.
        self.assertIn(
            'env:\n          HEAD_REF: ${{ github.event.pull_request.head.ref }}\n        run: |\n'
            '          git fetch origin "$HEAD_REF"\n          git checkout "$HEAD_REF"',
            self.content,
        )
        self.assertIn(
            'env:\n          HEAD_REF: ${{ github.event.pull_request.head.ref }}\n        run: |\n'
            '          git fetch origin "$HEAD_REF"\n          git reset --hard "origin/$HEAD_REF"',
            self.content,
        )


class AssigneeAndRequestedReviewerNoLongerAuthorizeTest(unittest.TestCase):
    def setUp(self):
        self.content = WORKFLOW.read_text(encoding="utf-8")

    def test_authorization_chain_excludes_assignees_and_requested_reviewers(self):
        self.assertNotIn(
            "for login in assignee_logins + reviewer_logins + approved_reviewer_logins + [actor]:",
            self.content,
        )
        self.assertIn(
            "for login in approved_reviewer_logins + [actor]:",
            self.content,
        )

    def test_assignees_and_requested_reviewers_still_parsed_for_logging_only(self):
        # They should still be fetched/printed for visibility -- just not
        # used to compute is_allowed.
        self.assertIn('assignee_logins = parse_logins("ASSIGNEES_JSON")', self.content)
        self.assertIn('reviewer_logins = parse_logins("REVIEWERS_JSON")', self.content)


class RecordCommitProvenancePlumbingTest(unittest.TestCase):
    """Round 8 (2026-09-07, critical): tools/ci_gate.py's validate_auth_record()
    used to accept any well-formed authorization record with an allowlisted
    authorizedBy, with no check that it was actually produced by this
    workflow. The real fix lives in tests/test_ci_gate_auth_record_
    provenance.py (which exercises ci_gate.py directly); this file only
    checks that the workflow actually wires the trust signal through --
    auto-authorize exposes a job output populated from its own live
    is_allowed check, and gate passes it to ci_gate.py as an env var.
    """

    def setUp(self):
        self.content = WORKFLOW.read_text(encoding="utf-8")

    def test_auto_authorize_exposes_is_allowed_and_record_commit_sha_as_job_outputs(self):
        self.assertIn("is_allowed: ${{ steps.check-allowlist.outputs.is_allowed }}", self.content)
        self.assertIn(
            "record_commit_sha: ${{ steps.record-commit.outputs.record_commit_sha }}",
            self.content,
        )

    def test_record_commit_step_only_runs_when_currently_allowed(self):
        self.assertIn("id: record-commit", self.content)
        self.assertIn(
            "if: steps.check-allowlist.outputs.is_allowed == 'true'",
            self.content,
        )
        # The step itself derives the SHA from git history, not from
        # anything in the record file or the PR diff content.
        self.assertIn('git log -1 --format=%H -- "$RECORD_FILE"', self.content)

    def test_gate_job_forwards_the_trusted_sha_to_ci_gate(self):
        self.assertIn(
            "SQUAD_RECORD_COMMIT_SHA: ${{ needs.auto-authorize.outputs.record_commit_sha }}",
            self.content,
        )


class RecordFoundByPrDiffTest(unittest.TestCase):
    """2026-12-17, ported from auernyx-agent-mk2 PR #208. auto-authorize
    pushed the record as github-actions[bot]; GitHub starts no check runs for
    that push (PR #80's bot commit b741f05 had 0 jobs), so the required `test`
    check never reported and every PR sat BLOCKED until a human pushed a
    commit. tools/open-pr.sh now commits the record in the author's first
    push, named by branch (the PR number doesn't exist yet), so the trusted-
    record step must find the record by what the PR adds, not by a
    -pr-<N> file name. Trust still comes only from the live is_allowed check.
    """

    def setUp(self):
        self.content = WORKFLOW.read_text(encoding="utf-8")
        start = self.content.index("- name: Determine trusted record commit")
        end = self.content.index("- name: Comment on PR", start)
        self.step = self.content[start:end]

    def test_old_pr_number_lookup_is_gone(self):
        self.assertNotIn('records/*-pr-"${PR_NUMBER}".json', self.content)

    def test_step_looks_at_what_the_pr_adds(self):
        self.assertIn(
            'git diff --name-only --diff-filter=AM "${BASE_SHA}...HEAD"', self.step
        )
        self.assertIn("BASE_SHA: ${{ github.event.pull_request.base.sha }}", self.step)

    def test_step_vouches_for_exactly_one_record_or_none(self):
        self.assertIn('if [ "$COUNT" -ne 1 ]', self.step)

    def test_vouching_stays_behind_the_live_is_allowed_check(self):
        self.assertIn(
            "if: steps.check-allowlist.outputs.is_allowed == 'true'",
            self.step.splitlines()[2],
        )

    def test_step_shell_against_a_real_git_repo(self):
        """Run the step's own shell (from the workflow file) in a throwaway
        repo: one added record -> its commit is vouched; zero or two added
        records -> nothing vouched."""
        import os
        import shutil
        import subprocess
        import tempfile

        if shutil.which("git") is None or shutil.which("bash") is None:
            self.skipTest("git/bash not available")
        lines = self.step.split("run: |\n", 1)[1].splitlines()
        script = "\n".join(l[10:] if l.startswith(" " * 10) else l for l in lines)

        rec_dir = "governance/alteration-program/authorization/records"

        def git(repo, *args):
            return subprocess.run(
                ["git", "-C", repo, *args], check=True, capture_output=True, text=True
            ).stdout.strip()

        def run_case(record_names):
            with tempfile.TemporaryDirectory() as repo:
                git(repo, "init", "-q", "-b", "main")
                git(repo, "config", "user.email", "t@example.invalid")
                git(repo, "config", "user.name", "t")
                os.makedirs(os.path.join(repo, rec_dir))
                Path(repo, rec_dir, "2026-12-01-pr-1.json").write_text("{}\n")
                git(repo, "add", ".")
                git(repo, "commit", "-q", "-m", "base")
                base = git(repo, "rev-parse", "HEAD")
                git(repo, "switch", "-q", "-c", "feature")
                Path(repo, "work.txt").write_text("work\n")
                git(repo, "add", ".")
                git(repo, "commit", "-q", "-m", "work")
                for name in record_names:
                    Path(repo, rec_dir, name).write_text("{}\n")
                git(repo, "add", ".")
                git(repo, "commit", "-q", "--allow-empty", "-m", "records")
                record_commit = git(repo, "rev-parse", "HEAD")
                Path(repo, "more.txt").write_text("more\n")
                git(repo, "add", ".")
                git(repo, "commit", "-q", "-m", "later work")
                out_file = os.path.join(repo, ".gh_output")
                Path(out_file).write_text("")
                env = dict(os.environ, BASE_SHA=base, PR_NUMBER="99", GITHUB_OUTPUT=out_file)
                subprocess.run(["bash", "-e", "-c", script], cwd=repo, env=env, check=True,
                               capture_output=True, text=True)
                return Path(out_file).read_text(), record_commit

        out, record_commit = run_case(["2026-12-17-branch-fix-x.json"])
        self.assertEqual(out.strip(), f"record_commit_sha={record_commit}")

        out, _ = run_case([])
        self.assertEqual(out.strip(), "")

        out, _ = run_case(["2026-12-17-branch-a.json", "2026-12-17-branch-b.json"])
        self.assertEqual(out.strip(), "")


class OpenPrScriptTest(unittest.TestCase):
    """tools/open-pr.sh: the author commits the record in the PR's first
    push, so the bot pushes nothing and every required check runs."""

    def setUp(self):
        self.script = (REPO_ROOT / "tools" / "open-pr.sh").read_text(encoding="utf-8")

    def test_script_is_executable(self):
        import os
        self.assertTrue(os.access(REPO_ROOT / "tools" / "open-pr.sh", os.X_OK))

    def test_writes_into_the_gate_record_dir(self):
        self.assertIn('RECORD_DIR="governance/alteration-program/authorization/records"', self.script)

    def test_refuses_logins_not_on_the_main_branch_allowlist(self):
        self.assertIn("authorizedLogins", self.script)
        self.assertIn('git show "origin/main:${ALLOWLIST}"', self.script)

    def test_uses_utc_date(self):
        # ci_gate.py rejects a future authorizedAt; the runner is UTC.
        self.assertIn("date -u +%F", self.script)

    def test_record_commit_has_no_skip_ci_marker(self):
        import re
        commit_lines = "\n".join(l for l in self.script.splitlines() if "git commit" in l)
        self.assertIsNone(re.search(r"skip[ -]?ci", commit_lines, re.I))

    def test_refuses_to_run_on_main(self):
        self.assertIn('"$BRANCH" = "main"', self.script)

    def test_record_has_the_fields_ci_gate_requires(self):
        for field in ('"authorizedBy"', '"authorizedAt"', '"reason"'):
            with self.subTest(field=field):
                self.assertIn(field, self.script)

    def test_no_dependabot_backfill_in_squad(self):
        self.assertNotIn("backfill-dependabot", self.script)


if __name__ == "__main__":
    unittest.main()
