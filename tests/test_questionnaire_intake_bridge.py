"""
tests/test_questionnaire_intake_bridge.py

Coverage for AGENTS/CORE/PATHFINDER/questionnaire_intake_bridge_v1.py — the
translator between the real wyerd-squad questionnaire's `intake` object and
a valid coordinator intake. See that module's own docstring for the full
list of real vocabulary mismatches this bridge exists to fix (discharge,
era, disability_rating, income, housing_status, need->domains, urgency).

Every test here uses the *actual* value strings the questionnaire sends
(tool/index.html), not the coordinator's own vocabulary — that's the whole
point: proving the bridge correctly translates real frontend output, not
values already in the shape the coordinator wants.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import _test_receipts_isolation  # noqa: F401,E402 — sets SQUAD_BAT_RECEIPTS_DIR before any coordinator run

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "AGENTS" / "CORE" / "PATHFINDER"))

import questionnaire_intake_bridge_v1 as bridge  # noqa: E402
import pf_coordinator_v1 as coordinator  # noqa: E402


class DischargeMappingTest(unittest.TestCase):
    def test_clean_mappings(self):
        self.assertEqual(bridge._map_discharge("honorable"), "honorable")
        self.assertEqual(bridge._map_discharge("general_uhc"), "general")
        self.assertEqual(bridge._map_discharge("oth"), "other_than_honorable")
        self.assertEqual(bridge._map_discharge("dishonorable"), "dishonorable")
        self.assertEqual(bridge._map_discharge("unknown"), "unknown")

    def test_missing_or_empty_defaults_to_unknown(self):
        self.assertEqual(bridge._map_discharge(None), "unknown")
        self.assertEqual(bridge._map_discharge(""), "unknown")

    def test_medical_is_a_separation_type_not_a_character(self):
        # Code check 2026-12-16, C4: "medical" used to pass through and every
        # router rejected it. The character of discharge is unknown from that
        # answer; separation_type carries "medical" for the coordinator's
        # MEDICAL_RETIREMENT_VA_DISPUTE check.
        self.assertEqual(bridge._map_discharge("medical"), "unknown")
        intake = bridge.build_coordinator_intake({"discharge": "medical"}, case_id="CASE_TEST_C4")
        self.assertEqual(intake["separation_type"], "medical")


class EraMappingTest(unittest.TestCase):
    def test_post_911_underscore_drift_is_fixed(self):
        self.assertEqual(bridge._map_era(["post_911"]), "post_9_11")

    def test_exact_matches_pass_through(self):
        self.assertEqual(bridge._map_era(["gulf_war"]), "gulf_war")
        self.assertEqual(bridge._map_era(["vietnam"]), "vietnam")
        self.assertEqual(bridge._map_era(["korea"]), "korea")

    def test_multi_select_picks_the_highest_priority_present_value(self):
        # post_911 (index 0 in priority) must win over vietnam even though
        # vietnam appears first in the input list.
        self.assertEqual(bridge._map_era(["vietnam", "post_911"]), "post_9_11")

    def test_unmappable_era_falls_back_to_unknown_not_a_guess(self):
        # "wwii" used to be the example here, from before any router had a
        # WWII bucket. Both era-reading routers accept it since C18, and the
        # fuzz test 2026-12-17 (FZ8) mapped it, so it is no longer unmappable.
        self.assertEqual(bridge._map_era(["wwii"]), "wwii")
        self.assertEqual(bridge._map_era(["made_up_era"]), "unknown")
        self.assertEqual(bridge._map_era([]), "unknown")
        self.assertEqual(bridge._map_era(None), "unknown")

    def test_transitioning_sets_a_flag_not_an_era_value(self):
        self.assertTrue(bridge._era_includes_transitioning(["transitioning"]))
        self.assertFalse(bridge._era_includes_transitioning(["vietnam"]))
        # "transitioning" alone has no VALID_ERA equivalent — era falls back
        # to unknown, but the flag is still set correctly.
        self.assertEqual(bridge._map_era(["transitioning"]), "unknown")


class DisabilityRatingMappingTest(unittest.TestCase):
    """The router logic gates a real recommendation on `rating >= 10`
    (AGENTS/LOGIC/VaBenefits_v0_1.py). Every mapped value here must never
    cross that threshold falsely for the selected range."""

    def test_ranges_map_to_their_conservative_lower_bound(self):
        self.assertEqual(bridge._map_disability_rating("0_20"), 0)
        self.assertEqual(bridge._map_disability_rating("30_60"), 30)
        self.assertEqual(bridge._map_disability_rating("70_90"), 70)

    def test_0_20_never_falsely_crosses_the_10_percent_threshold(self):
        # This is the actual property that matters, not just the number 0.
        self.assertLess(bridge._map_disability_rating("0_20"), 10)

    def test_exact_values(self):
        self.assertEqual(bridge._map_disability_rating("none"), 0)
        self.assertEqual(bridge._map_disability_rating("100"), 100)
        # Code check 2026-12-16, C10: TDIU is paid at the 100% rate but the
        # schedular rating is lower and unknown -- never claimed as 100.
        self.assertIsNone(bridge._map_disability_rating("tdiu"))
        self.assertEqual(bridge._map_disability_rating("denied"), 0)

    def test_pending_is_none_not_zero(self):
        # "pending" means genuinely unknown, not a confirmed 0% rating —
        # these are different facts and must not be conflated.
        self.assertIsNone(bridge._map_disability_rating("pending"))

    def test_missing_is_none(self):
        self.assertIsNone(bridge._map_disability_rating(None))


class IncomeMappingTest(unittest.TestCase):
    """The router logic gates a pension recommendation on
    `income_monthly < 2000`. Every mapped value must never claim the
    veteran is below that threshold when they might not be."""

    def test_ranges_map_to_their_conservative_upper_bound(self):
        self.assertEqual(bridge._map_income("under_500"), 499)
        self.assertEqual(bridge._map_income("500_1000"), 1000)
        self.assertEqual(bridge._map_income("1000_2000"), 2000)

    def test_1000_2000_never_falsely_claims_below_the_2000_threshold(self):
        self.assertGreaterEqual(bridge._map_income("1000_2000"), 2000)

    def test_over_2000_clears_the_threshold(self):
        self.assertGreaterEqual(bridge._map_income("over_2000"), 2000)

    def test_none_bucket_is_zero(self):
        self.assertEqual(bridge._map_income("none"), 0)


class HousingStatusMappingTest(unittest.TestCase):
    def test_mappings(self):
        self.assertEqual(bridge._map_housing_status("unsheltered"), "unhoused")
        self.assertEqual(bridge._map_housing_status("car"), "unhoused")
        self.assertEqual(bridge._map_housing_status("shelter"), "unhoused")
        self.assertEqual(bridge._map_housing_status("couch"), "unstable")
        self.assertEqual(bridge._map_housing_status("unstable_housed"), "at_risk")
        self.assertEqual(bridge._map_housing_status("stable"), "stable")

    def test_missing_is_unknown(self):
        self.assertEqual(bridge._map_housing_status(None), "unknown")


class VaStatusMappingTest(unittest.TestCase):
    def test_never_and_contacted_only_map_to_not_enrolled(self):
        self.assertEqual(bridge._map_va_status("never", None), "not_enrolled")
        self.assertEqual(bridge._map_va_status("contacted_only", None), "not_enrolled")

    def test_healthcare_only_and_claim_active_map_to_enrolled_no_rating(self):
        self.assertEqual(bridge._map_va_status("healthcare_only", None), "enrolled_no_rating")
        self.assertEqual(bridge._map_va_status("claim_active", None), "enrolled_no_rating")

    def test_receiving_comp_cross_references_disability_rating(self):
        self.assertEqual(bridge._map_va_status("receiving_comp", "30_60"), "has_rating")
        # Code check 2026-12-16, C10: the questionnaire never asks whether a
        # rating is Permanent & Total, so P&T is never claimed from it.
        self.assertEqual(bridge._map_va_status("receiving_comp", "100"), "has_rating")
        self.assertEqual(bridge._map_va_status("receiving_comp", "tdiu"), "has_rating")

    def test_missing_is_not_guessed(self):
        # Code check 2026-12-16, C24: blank/unknown used to become
        # "not_enrolled" (a guess). Now None -> field left out -> Medical asks.
        self.assertIsNone(bridge._map_va_status(None, None))
        self.assertIsNone(bridge._map_va_status("", None))
        self.assertIsNone(bridge._map_va_status("something_new", None))


class RecentDenialMappingTest(unittest.TestCase):
    def test_denied_is_true(self):
        self.assertTrue(bridge._is_recent_denial("denied"))

    def test_everything_else_is_false(self):
        for v in ("never", "contacted_only", "healthcare_only", "claim_active", "receiving_comp", None):
            with self.subTest(v=v):
                self.assertFalse(bridge._is_recent_denial(v))

    def test_denied_reaches_the_real_appeals_track_end_to_end(self):
        # (the fix) va_history == "denied" maps to va_status
        # "enrolled_no_rating" -- correct, since a denied veteran has no
        # confirmed rating -- but MedDisability_v0_1.py's Track 3 (and its
        # 1-year appeal-deadline warning) was gated on va_status alone, so
        # it could never fire for a denied veteran without this flag.
        intake = bridge.build_coordinator_intake(
            {"discharge": "honorable", "need": ["claims"], "va_history": "denied"},
            case_id="CASE_TEST_RECENT_DENIAL",
        )
        self.assertTrue(intake["recent_denial"])
        self.assertEqual(intake["va_status"], "enrolled_no_rating")
        result = coordinator.run_coordinator(intake)
        med_result = next(r for r in result["division_results"] if r["domain"] == "CLAIMS")
        self.assertEqual(med_result["status"], "COMPLETED")
        self.assertIn("appeals_track", med_result["flags"])

    def test_never_enrolled_does_not_falsely_trigger_appeals_track(self):
        intake = bridge.build_coordinator_intake(
            {"discharge": "honorable", "need": ["claims"], "va_history": "never"},
            case_id="CASE_TEST_NOT_DENIED",
        )
        self.assertFalse(intake["recent_denial"])
        result = coordinator.run_coordinator(intake)
        med_result = next(r for r in result["division_results"] if r["domain"] == "CLAIMS")
        self.assertNotIn("appeals_track", med_result["flags"])


class NeedToDomainMappingTest(unittest.TestCase):
    def test_maps_each_need_to_its_domain(self):
        domains = bridge._map_needs_to_domains(["housing", "claims", "benefits"])
        self.assertEqual(domains, ["HOUSING", "CLAIMS", "BENEFITS"])

    def test_crisis_is_not_included_as_a_domain(self):
        domains = bridge._map_needs_to_domains(["housing", "crisis"])
        self.assertEqual(domains, ["HOUSING"])
        self.assertTrue(bridge._needs_flag_crisis(["housing", "crisis"]))

    def test_crisis_only_flags_crisis_and_produces_no_domains(self):
        self.assertEqual(bridge._map_needs_to_domains(["crisis"]), [])
        self.assertTrue(bridge._needs_flag_crisis(["crisis"]))


class LocationNormalizationTest(unittest.TestCase):
    def test_lowercase_two_letter_state_is_uppercased(self):
        self.assertEqual(bridge._normalize_state("co"), "CO")

    def test_full_state_name_is_rejected_not_guessed(self):
        # "Colorado" is not a valid 2-letter code — must not silently guess
        # an abbreviation; empty string signals "we don't have a usable state".
        self.assertEqual(bridge._normalize_state("Colorado"), "")

    def test_missing_state_is_empty(self):
        self.assertEqual(bridge._normalize_state(None), "")
        self.assertEqual(bridge._normalize_state(""), "")


class BuildCoordinatorIntakeEndToEndTest(unittest.TestCase):
    """The real regression tests: build an intake from real questionnaire
    values and run it through the actual coordinator, not a stub."""

    def test_oth_veteran_low_rating_unstable_housing_urgent_completes_across_domains(self):
        # The exact population Fail-Closed Design Law #4 names — verifies
        # they get real routing, not a validation failure.
        questionnaire_intake = {
            "service_status": "veteran",
            "discharge": "oth",
            "era": ["post_911"],
            "need": ["housing", "claims", "benefits"],
            "housing_status": "unstable_housed",
            "va_history": "never",
            "disability_rating": "0_20",
            "income": "under_500",
            "location": {"state": "co", "county": "Mesa"},
            "urgency": "tonight",
        }
        intake = bridge.build_coordinator_intake(questionnaire_intake, case_id="CASE_TEST_OTH")
        result = coordinator.run_coordinator(intake)
        by_domain = {r["domain"]: r["status"] for r in result["division_results"]}

        self.assertEqual(by_domain.get("HOUSING"), "COMPLETED")
        self.assertEqual(by_domain.get("BENEFITS"), "COMPLETED")
        self.assertEqual(by_domain.get("CLAIMS"), "COMPLETED")
        self.assertEqual(result["coordinator_status"], "WITHIN_TOLERANCE")

    def test_crisis_only_need_flags_crisis_and_surfaces_a_domain_gap_not_a_crash(self):
        questionnaire_intake = {
            "service_status": "veteran",
            "discharge": "honorable",
            "need": ["crisis"],
            "location": {"state": "CO", "county": "Mesa"},
            "urgency": "tonight",
        }
        intake = bridge.build_coordinator_intake(questionnaire_intake, case_id="CASE_TEST_CRISIS")
        self.assertTrue(intake["crisis"]["flagged"])
        result = coordinator.run_coordinator(intake)
        self.assertTrue(result["crisis_response"]["flagged"])
        self.assertTrue(any(g["domain"] == "CRISIS" for g in result["gaps"]))

    def test_medical_discharge_with_full_disability_rating_maps_va_status_correctly(self):
        questionnaire_intake = {
            "service_status": "veteran",
            "discharge": "medical",
            "need": ["medical"],
            "va_history": "receiving_comp",
            "disability_rating": "100",
            "location": {"state": "CO", "county": "Mesa"},
        }
        intake = bridge.build_coordinator_intake(questionnaire_intake, case_id="CASE_TEST_MED100")
        self.assertEqual(intake["va_status"], "has_rating")
        self.assertEqual(intake["disability_rating"], 100)
        # Code check 2026-12-16, C4: a medically retired veteran now routes
        # (discharge character "unknown", with an honest note) instead of
        # NEEDS_INPUT asking a question the questionnaire cannot answer.
        result = coordinator.run_coordinator(intake)
        med_result = next(r for r in result["division_results"] if r["domain"] == "MEDICAL")
        self.assertEqual(med_result["status"], "COMPLETED")

    def test_business_only_minimal_intake_completes(self):
        questionnaire_intake = {
            "service_status": "veteran",
            "discharge": "honorable",
            "need": ["business"],
            "location": {"state": "CO", "county": "Mesa"},
        }
        intake = bridge.build_coordinator_intake(questionnaire_intake, case_id="CASE_TEST_BIZ")
        result = coordinator.run_coordinator(intake)
        biz_result = next(r for r in result["division_results"] if r["domain"] == "BUSINESS")
        self.assertEqual(biz_result["status"], "COMPLETED")

    def test_garbage_state_input_does_not_crash_and_surfaces_no_location_edge_case(self):
        questionnaire_intake = {
            "service_status": "veteran",
            "discharge": "honorable",
            "need": ["benefits"],
            "location": {"state": "Colorado", "county": ""},
        }
        intake = bridge.build_coordinator_intake(questionnaire_intake, case_id="CASE_TEST_BADSTATE")
        self.assertEqual(intake["state"], "")
        result = coordinator.run_coordinator(intake)
        self.assertIn("NO_LOCATION", [e["id"] for e in result["edge_cases"]])

    def test_empty_questionnaire_intake_does_not_crash(self):
        # Everything omitted — the bridge must degrade to safe defaults, not raise.
        intake = bridge.build_coordinator_intake({}, case_id="CASE_TEST_EMPTY")
        result = coordinator.run_coordinator(intake)
        self.assertIn(result["coordinator_status"], ("CONTROLLED", "WITHIN_TOLERANCE"))

    def test_receipt_ref_is_set_even_when_the_receipt_lives_outside_repo_root(self):
        # (the fix) run_coordinator's receipt_ref computation used
        # receipt_path.relative_to(REPO_ROOT) unconditionally — found by
        # this test suite's own receipts-isolation setup (which points
        # SQUAD_BAT_RECEIPTS_DIR at a tmp directory outside the repo,
        # verified as the actual test-process environment here) raising
        # ValueError on every single coordinator run. Fixed to fall back to
        # the absolute path rather than crash the whole run over a
        # bookkeeping field.
        intake = bridge.build_coordinator_intake({}, case_id="CASE_TEST_RECEIPT_REF")
        result = coordinator.run_coordinator(intake)
        self.assertTrue(result["receipt_ref"])

    def test_va_facility_issues_passes_through_and_reaches_the_real_edge_case(self):
        # (the fix) va_facility_issues was never forwarded by this bridge at
        # all -- not mapped, not mentioned even in this module's own "known
        # limitations" list. pf_coordinator_v1.py's real, already-built
        # VA_FACILITY_OBSTRUCTION edge case (and MODULES/LEGAL/src/
        # legal_router.py's own obstruction check) both read
        # intake["va_facility_issues"] directly and already expect exactly
        # the questionnaire's own values -- no translation needed, just a
        # missing line. Confirmed via git stash before writing this fix:
        # the same input produced only ["NO_LOCATION"] pre-fix, with
        # "va_facility_issues" absent from the built intake dict entirely.
        questionnaire_intake = {
            "service_status": "veteran",
            "discharge": "honorable",
            "need": ["legal"],
            "va_facility_issues": "obstruction",
        }
        intake = bridge.build_coordinator_intake(questionnaire_intake, case_id="CASE_TEST_VA_FACILITY")
        self.assertEqual(intake["va_facility_issues"], "obstruction")
        result = coordinator.run_coordinator(intake)
        self.assertIn("VA_FACILITY_OBSTRUCTION", [e["id"] for e in result["edge_cases"]])

    def test_va_facility_issues_no_does_not_trigger_the_edge_case(self):
        questionnaire_intake = {
            "service_status": "veteran",
            "discharge": "honorable",
            "need": ["legal"],
            "va_facility_issues": "no",
        }
        intake = bridge.build_coordinator_intake(questionnaire_intake, case_id="CASE_TEST_VA_FACILITY_NO")
        self.assertEqual(intake["va_facility_issues"], "no")
        result = coordinator.run_coordinator(intake)
        self.assertNotIn("VA_FACILITY_OBSTRUCTION", [e["id"] for e in result["edge_cases"]])

    def test_va_facility_issues_missing_defaults_to_empty_string_not_crash(self):
        intake = bridge.build_coordinator_intake({}, case_id="CASE_TEST_VA_FACILITY_MISSING")
        self.assertEqual(intake["va_facility_issues"], "")

    def test_need_branches_forwards_the_one_real_overlap_employment(self):
        # (the fix) va_benefits_router.py reads need_branches directly with
        # no translation; this bridge never populated it at all, so every
        # one of VaBenefits_v0_1.py's Tracks that gates on need_branches
        # (with no other fallback) was unreachable from real intake.
        # "employment" is the one value the questionnaire's own "need"
        # vocabulary shares with VaBenefits' need_branches vocabulary.
        intake = bridge.build_coordinator_intake(
            {"discharge": "honorable", "need": ["employment"], "service_status": "veteran"},
            case_id="CASE_TEST_NEED_BRANCHES_EMPLOYMENT",
        )
        self.assertEqual(intake["need_branches"], ["employment"])
        result = coordinator.run_coordinator(intake)
        va_result = next(r for r in result["division_results"] if r["domain"] == "EMPLOYMENT")
        self.assertEqual(va_result["status"], "COMPLETED")
        self.assertIn("employment_track", va_result["flags"])

    def test_need_branches_does_not_invent_values_with_no_real_overlap(self):
        intake = bridge.build_coordinator_intake(
            {"discharge": "honorable", "need": ["benefits", "housing", "legal"]},
            case_id="CASE_TEST_NEED_BRANCHES_NO_OVERLAP",
        )
        self.assertEqual(intake["need_branches"], [])

    def test_is_survivor_or_dependent_true_reaches_the_real_survivor_track(self):
        # (the fix) VaBenefits Track 5 has a real fallback
        # (profile.is_survivor_or_dependent) independent of need_branches,
        # but the bridge never set that flag at all -- the questionnaire's
        # own service_status option "surviving_family" means exactly this.
        intake = bridge.build_coordinator_intake(
            {"discharge": "honorable", "need": ["benefits"], "service_status": "surviving_family"},
            case_id="CASE_TEST_SURVIVOR",
        )
        self.assertTrue(intake["is_survivor_or_dependent"])
        result = coordinator.run_coordinator(intake)
        va_result = next(r for r in result["division_results"] if r["domain"] == "BENEFITS")
        self.assertEqual(va_result["status"], "COMPLETED")
        self.assertIn("survivor_dependent_track", va_result["flags"])

    def test_is_survivor_or_dependent_false_for_ordinary_veteran(self):
        intake = bridge.build_coordinator_intake(
            {"discharge": "honorable", "need": ["benefits"], "service_status": "veteran"},
            case_id="CASE_TEST_NOT_SURVIVOR",
        )
        self.assertFalse(intake["is_survivor_or_dependent"])


class HasDeniedClaimMappingTest(unittest.TestCase):
    """Independent-audit finding (2026-09-06), round 2: `legal_needs` is
    never set by this bridge at all (confirmed: zero references to it
    anywhere in this file), so a veteran routed to LEGAL only ever got the
    generic NVLSP/211 fallback -- none of Legal_v0_1.py's tracks that key
    off `legal_needs` could fire from real intake.

    On closer inspection, several of those tracks (discharge_upgrade,
    va_appeal, mst, civilian_legal) also accept an alternate, non-
    `legal_needs` trigger -- but only `has_denied_claim` (unlocking
    va_appeal's real guidance, including the 1-year appeal-deadline note)
    has a raw signal this bridge can actually derive: the questionnaire's
    own `va_history` field already distinguishes "denied" from every other
    status, and this exact signal already drives `recent_denial` for
    MedDisability. `has_mst`/`civilian_issue` have NO real signal
    anywhere in the current wyerd-squad questionnaire to derive from
    (confirmed: no MST or civilian-legal-issue question exists in
    tool/index.html's STEPS) -- that's a frontend content gap, not a
    bridge bug, left undone here rather than invented.

    `legal_needs` itself (as a direct multi-select list) remains
    unpopulated for the same reason -- no legal-specific follow-up
    question exists in the real questionnaire to translate.
    """

    def test_denied_veteran_sets_has_denied_claim(self):
        intake = bridge.build_coordinator_intake(
            {"discharge": "honorable", "need": ["legal"], "va_history": "denied"},
            case_id="CASE_TEST_LEGAL_DENIED",
        )
        self.assertTrue(intake["has_denied_claim"])

    def test_not_denied_veteran_does_not_set_has_denied_claim(self):
        intake = bridge.build_coordinator_intake(
            {"discharge": "honorable", "need": ["legal"], "va_history": "never"},
            case_id="CASE_TEST_LEGAL_NOT_DENIED",
        )
        self.assertFalse(intake["has_denied_claim"])

    def test_missing_va_history_does_not_set_has_denied_claim(self):
        intake = bridge.build_coordinator_intake(
            {"discharge": "honorable", "need": ["legal"]},
            case_id="CASE_TEST_LEGAL_NO_HISTORY",
        )
        self.assertFalse(intake["has_denied_claim"])

    def test_denied_veteran_reaches_the_real_va_appeal_track_end_to_end(self):
        intake = bridge.build_coordinator_intake(
            {"discharge": "honorable", "need": ["legal"], "va_history": "denied"},
            case_id="CASE_TEST_LEGAL_APPEAL_E2E",
        )
        result = coordinator.run_coordinator(intake)
        legal_result = next(r for r in result["division_results"] if r["domain"] == "LEGAL")
        self.assertIn("appeals_lane_not_selected", legal_result["flags"])
        self.assertEqual(legal_result["result_summary"], "VA Appeals — Three Lanes Available")


if __name__ == "__main__":
    unittest.main()
