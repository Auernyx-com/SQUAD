"""
Code check 2026-12-16 -- questionnaire bridge fixes, run end to end through
the real coordinator and division routers.
C2, C3, C10, C18, C19, C20, C24/C39, A4.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import _test_receipts_isolation  # noqa: F401 -- sets SQUAD_BAT_RECEIPTS_DIR before any coordinator run

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "AGENTS" / "CORE" / "PATHFINDER"))

import questionnaire_intake_bridge_v1 as bridge  # noqa: E402
import pf_coordinator_v1 as coordinator  # noqa: E402


def _run(q):
    intake = bridge.build_coordinator_intake(q, case_id="CASE_TEST_CC1216")
    return intake, coordinator.run_coordinator(intake)


def _division(result, domain):
    return next(r for r in result["division_results"] if r["domain"] == domain)


def _text(div):
    return repr(div)


class BridgeC3MalformedValuesTest(unittest.TestCase):
    def test_non_string_values_do_not_crash(self):
        q = {
            "discharge": ["honorable"],
            "disability_rating": ["70_90"],
            "income": {"x": 1},
            "va_history": 5,
            "housing_status": ["car"],
            "urgency": ["tonight"],
            "service_status": {"a": 1},
            "va_facility_issues": ["obstruction"],
            "need": ["housing", {"bad": 1}, 7, None],
            "era": ["vietnam", 3],
            "location": {"state": 8, "county": ["Mesa"]},
        }
        intake = bridge.build_coordinator_intake(q, case_id="CASE_TEST_C3")
        self.assertIsNone(intake["disability_rating"])
        self.assertIsNone(intake["income_monthly"])
        self.assertNotIn("va_status", intake)
        self.assertEqual(intake["state"], "")
        self.assertEqual(intake["county"], "")
        self.assertEqual(intake["domains"], ["HOUSING"])
        self.assertEqual(intake["era"], "vietnam")
        self.assertEqual(intake["service_status"], "not_sure")

    def test_non_dict_intake_does_not_crash(self):
        for bad in (None, [], "x", 5):
            intake = bridge.build_coordinator_intake(bad, case_id="CASE_TEST_C3B")
            self.assertEqual(intake["domains"], ["UNKNOWN"])


class BridgeC10RatingTest(unittest.TestCase):
    def test_tdiu_is_not_claimed_as_100_or_pt(self):
        intake = bridge.build_coordinator_intake(
            {"va_history": "receiving_comp", "disability_rating": "tdiu"}, case_id="CASE_TEST_C10")
        self.assertIsNone(intake["disability_rating"])
        self.assertEqual(intake["va_status"], "has_rating")

    def test_100_is_not_claimed_as_permanent_and_total(self):
        intake = bridge.build_coordinator_intake(
            {"va_history": "receiving_comp", "disability_rating": "100"}, case_id="CASE_TEST_C10B")
        self.assertEqual(intake["va_status"], "has_rating")
        self.assertEqual(intake["disability_rating"], 100)


class BridgeC18ColdWarTest(unittest.TestCase):
    def test_cold_war_toxic_exposure_routes(self):
        _, result = _run({"discharge": "honorable", "era": ["cold_war"],
                          "need": ["toxic_exposure", "benefits"],
                          "va_history": "never", "location": {"state": "CO", "county": "Mesa"}})
        toxic = _division(result, "TOXIC_EXPOSURE")
        self.assertNotIn("Invalid era", _text(toxic))
        self.assertNotEqual(toxic["status"], "NEEDS_INPUT")
        benefits = _division(result, "BENEFITS")
        self.assertNotIn("Invalid era", _text(benefits))


class BridgeC19C2EnrolledAndDeniedTest(unittest.TestCase):
    def test_denied_sets_was_previously_denied(self):
        intake = bridge.build_coordinator_intake({"va_history": "denied"}, case_id="CASE_TEST_C19")
        self.assertTrue(intake["was_previously_denied"])
        intake = bridge.build_coordinator_intake({"va_history": "never"}, case_id="CASE_TEST_C19B")
        self.assertFalse(intake["was_previously_denied"])

    def test_enrolled_veteran_is_not_told_to_enroll(self):
        _, result = _run({"discharge": "honorable", "era": ["post_911"], "need": ["toxic_exposure"],
                          "va_history": "healthcare_only", "location": {"state": "CO", "county": "Mesa"}})
        toxic = _division(result, "TOXIC_EXPOSURE")
        self.assertNotIn("Enroll in VA health care first", _text(toxic))

    def test_only_healthcare_only_sets_enrolled(self):
        for v, want in (("healthcare_only", True), ("receiving_comp", False), ("claim_active", False),
                        ("never", False), (None, False)):
            intake = bridge.build_coordinator_intake({"va_history": v}, case_id="CASE_TEST_C2")
            self.assertIs(intake["enrolled_va_healthcare"], want, v)


class BridgeC20ServiceConnectedTest(unittest.TestCase):
    def test_rated_veteran_gets_sdvosb(self):
        _, result = _run({"discharge": "honorable", "era": ["post_911"], "need": ["business"],
                          "va_history": "receiving_comp", "disability_rating": "70_90",
                          "location": {"state": "CO", "county": "Mesa"}})
        biz = _text(_division(result, "BUSINESS"))
        self.assertIn("Service-Disabled Veteran-Owned", biz)
        self.assertIn("sdvosb_eligible", biz)

    def test_no_rating_does_not_set_service_connected(self):
        for v in ("none", "pending", "denied", None):
            intake = bridge.build_coordinator_intake({"disability_rating": v}, case_id="CASE_TEST_C20")
            self.assertFalse(intake["service_connected_disability"], v)


class BridgeC24DoNotGuessTest(unittest.TestCase):
    def test_blank_va_history_is_asked_not_assumed(self):
        intake, result = _run({"discharge": "honorable", "need": ["medical"],
                               "location": {"state": "CO", "county": "Mesa"}})
        self.assertNotIn("va_status", intake)
        self.assertEqual(_division(result, "MEDICAL")["status"], "NEEDS_INPUT")

    def test_unroutable_needs_are_reported(self):
        intake = bridge.build_coordinator_intake({"need": ["housing", "spaceflight"]}, case_id="CASE_TEST_C24")
        self.assertEqual(intake["bridge_unmapped_needs"], ["spaceflight"])


class BridgeA4TonightIsCrisisTest(unittest.TestCase):
    def test_tonight_flags_crisis_and_still_routes(self):
        intake, result = _run({"discharge": "honorable", "need": ["housing"], "urgency": "tonight",
                               "housing_status": "car", "location": {"state": "CO", "county": "Mesa"}})
        self.assertTrue(intake["crisis"]["flagged"])
        self.assertEqual(intake["domains"], ["HOUSING"])
        self.assertTrue(result["crisis_response"]["flagged"])

    def test_other_urgency_does_not_flag(self):
        for u in ("days", "weeks", "planning", None):
            intake = bridge.build_coordinator_intake({"need": ["housing"], "urgency": u}, case_id="CASE_TEST_A4")
            self.assertFalse(intake["crisis"]["flagged"], u)


if __name__ == "__main__":
    unittest.main()
