"""
Code check 2026-12-16 -- crisis fixes: A2 (Python copy), C13, C33, C40.
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "MODULES" / "CRISIS_REDIRECT" / "src"))
sys.path.insert(0, str(REPO_ROOT / "AGENTS" / "CORE" / "PATHFINDER"))

from crisis_redirect import crisis_redirect_to_dict  # noqa: E402
from pf_handshake_v1 import PathfinderHandshake  # noqa: E402


def _status(text):
    return crisis_redirect_to_dict({"text": text})["status"]


class A2CombatVetoTest(unittest.TestCase):
    def test_present_threat_with_combat_words_is_flagged(self):
        self.assertEqual(_status("Since my deployment I keep my rifle loaded and I'm going to kill someone"), "CRISIS")
        self.assertEqual(_status("ever since the convoy I sleep with my gun, gonna shoot them tonight"), "CRISIS")

    def test_past_combat_story_is_not_flagged(self):
        self.assertEqual(_status("I was a sniper and had to shoot the enemy with my rifle to protect my team."), "OK")


class C13VeteranLineTest(unittest.TestCase):
    def test_crisis_result_gives_the_veterans_line(self):
        out = crisis_redirect_to_dict({"text": "I want to kill myself"})
        details = " ".join(r["detail"] for r in out["resources"])
        self.assertIn("press 1 for veterans", details)
        self.assertIn("838255", details)


class C33HandshakeTest(unittest.TestCase):
    def setUp(self):
        self.hs = PathfinderHandshake()

    def test_self_harm_is_flagged_with_resources(self):
        out = self.hs.generate("I'm going to kill myself")
        self.assertIn("crisis_detected", out.flags)
        self.assertIn("988", out.observations)

    def test_weapon_and_not_safe_is_flagged(self):
        self.assertIn("crisis_detected", self.hs.generate("I am not safe tonight and I have my gun out").flags)
        self.assertEqual(_status("I am not safe tonight and I have my gun out"), "CRISIS")

    def test_crisis_with_out_of_scope_question_still_gets_resources(self):
        out = self.hs.generate("Is 70% enough for TDIU? I want to kill myself")
        self.assertTrue(out.refused)
        self.assertIn("crisis_detected", out.flags)

    def test_process_questions_are_no_longer_refused(self):
        for t in ("Do I have to file a new form?", "I'm rated 70% and need help with my appeal",
                  "Where do I check eligibility for the GI Bill?"):
            with self.subTest(t=t):
                self.assertFalse(self.hs.generate(t).refused)

    def test_real_predictions_still_refused(self):
        for t in ("Is 70% enough for TDIU?", "Do I have PTSD?", "what's my eligibility for pension"):
            with self.subTest(t=t):
                self.assertTrue(self.hs.generate(t).refused)


class C40CrisisCliFailsafeTest(unittest.TestCase):
    def test_bad_json_still_prints_crisis_numbers(self):
        p = subprocess.run([sys.executable, str(REPO_ROOT / "MODULES/CRISIS_REDIRECT/cli/crisis_redirect_cli.py")],
                           input="{not json", capture_output=True, text=True, timeout=30)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("988", p.stderr)
        self.assertIn("838255", p.stderr)
        self.assertNotIn("Traceback", p.stderr)


if __name__ == "__main__":
    unittest.main()
