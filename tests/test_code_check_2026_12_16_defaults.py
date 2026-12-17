"""
Code check 2026-12-16, C24 (do-not-guess): defaults that assumed the answer
that suits the system -- Business owns_51_percent / controls_operations
True and business_stage "idea" (startup track for everyone); Transportation
has_vehicle / can_drive True; Medical CLI blank va_status -> "not_enrolled".
Unanswered now means unknown, said out loud.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "MODULES" / "BUSINESS_OPPORTUNITY" / "src"))
sys.path.insert(0, str(REPO_ROOT / "MODULES" / "TRANSPORTATION" / "src"))

import business_opportunity_router as biz  # noqa: E402
import transportation_router as trans  # noqa: E402


class C24BusinessDefaultsTest(unittest.TestCase):
    def test_unanswered_ownership_is_not_assumed(self):
        profile = biz._build_profile({"discharge": "honorable"})
        self.assertIsNone(profile.owns_51_percent)
        self.assertIsNone(profile.controls_operations)
        self.assertEqual(profile.business_stage, "")

    def test_unanswered_ownership_says_confirm(self):
        result = biz.run({"discharge": "honorable", "need_branches": ["certification"]})
        joined = " ".join(result.notes)
        self.assertIn("You did not say whether you do", joined)

    def test_existing_business_is_not_sent_to_startup_track_by_default(self):
        result = biz.run({"discharge": "honorable", "need_branches": ["contracting"]})
        self.assertNotIn("Veteran Startup Resources", result.primary_path or "")
        self.assertIn("still an idea, a new business, or an existing one", " ".join(result.notes))

    def test_answered_no_still_blocks_certs(self):
        result = biz.run({"discharge": "honorable", "need_branches": ["certification"], "owns_51_percent": False})
        self.assertIn("Restructuring ownership", " ".join(result.notes))


class C24TransportationDefaultsTest(unittest.TestCase):
    def test_unanswered_vehicle_and_driving_stay_unknown(self):
        profile = trans._build_profile({"transport_needs": ["va_appointment"]})
        self.assertIsNone(profile.has_vehicle)
        self.assertIsNone(profile.can_drive)

    def test_answered_cannot_drive_still_flags_special_mode(self):
        result = trans.run({"transport_needs": ["va_appointment"], "enrolled_va_healthcare": True,
                            "service_connected_disability": True, "disability_rating": 40, "can_drive": False})
        self.assertIn("special_mode_candidate", result.flags)


class C24CliDefaultsTest(unittest.TestCase):
    def test_clis_no_longer_default_blank_answers(self):
        med = (REPO_ROOT / "MODULES/MEDICAL_DISABILITY/cli/med_disability_cli.py").read_text()
        self.assertNotIn('va_map.get(va, "not_enrolled")', med)
        bcli = (REPO_ROOT / "MODULES/BUSINESS_OPPORTUNITY/cli/business_opportunity_cli.py").read_text()
        self.assertNotIn(".get(stage,'idea')", bcli)
        self.assertNotIn("default y", bcli)


if __name__ == "__main__":
    unittest.main()
