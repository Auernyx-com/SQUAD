"""
Code check 2026-12-16 -- B list: benefit facts checked against official
pages (sources and quotes are in the master list, session 4 + 5 notes).
B1, B2, B3, B4, B5, B6, B7, B8, B9, B10, B11, B12, B13, B16.
Each test was run against the old code and fails there.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import _test_receipts_isolation  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parents[1]
for sub in ("AGENTS/LOGIC", "AGENTS/CORE/PATHFINDER", "MODULES/_shared"):
    sys.path.insert(0, str(REPO_ROOT / sub))

import BusinessOpportunity_v0_1 as biz  # noqa: E402
import Legal_v0_1 as legal  # noqa: E402
import MedDisability_v0_1 as med  # noqa: E402
import ToxicExposure_v0_1 as tox  # noqa: E402
import VaBenefits_v0_1 as vab  # noqa: E402
import WomenVeterans_v0_1 as wv  # noqa: E402
import contacts  # noqa: E402


def _t(result) -> str:
    return repr(result)


class B1B4VgliSdviTest(unittest.TestCase):
    def _life(self, months):
        return vab.route_va_benefits(vab.VaBenefitsProfile(
            discharge="honorable", need_branches=["life_insurance"], months_since_separation=months))

    def test_window_is_1_year_120_days(self):
        self.assertIn("1 year and 120 days", _t(self._life(3)))

    def test_month_13_is_still_open(self):
        # Old code said "window has passed" at month 13; it is open until 1y+120d.
        self.assertIn("vgli_window_open", self._life(13)["flags"])

    def test_edge_months_do_not_claim_open_or_closed(self):
        flags = self._life(16)["flags"]
        self.assertIn("vgli_window_edge", flags)
        self.assertNotIn("vgli_window_closed", flags)

    def test_sdvi_is_never_offered_as_open(self):
        for months in (20, None):
            text = _t(self._life(months))
            self.assertNotIn("apply within 2 years", text)
            self.assertNotIn("S-DVI available", text)
            self.assertIn("December 31, 2022", text)


class B2KoreaDmzTest(unittest.TestCase):
    def test_korean_war_era_alone_gets_pointer_not_presumption(self):
        r = tox.route_toxic_exposure(tox.ToxicExposureProfile(era="korea", discharge="honorable"))
        self.assertNotIn("agent_orange_track", r["flags"])
        self.assertIn("September 1, 1967", _t(r))

    def test_dmz_location_gets_the_track_with_correct_dates(self):
        r = tox.route_toxic_exposure(tox.ToxicExposureProfile(
            era="cold_war", locations_served=["korea"], discharge="honorable"))
        self.assertIn("agent_orange_track", r["flags"])
        self.assertIn("September 1, 1967 and August 31, 1971", _t(r))


class B3TdiuTest(unittest.TestCase):
    def _r(self, rating):
        return med.route_med_disability(med.VetMedProfile(
            va_status="has_rating", discharge="honorable", disability_rating=rating, unemployable=True))

    def test_full_rule_stated(self):
        self.assertIn("at least one at 40% or more and a combined rating of 70% or more", _t(self._r(80)))

    def test_combined_60_says_which_route_fits(self):
        self.assertIn("only if one condition alone is rated 60%", _t(self._r(60)))


class B5GiBillDischargeTest(unittest.TestCase):
    def test_general_discharge_gets_gi_bill_check(self):
        r = vab.route_va_benefits(vab.VaBenefitsProfile(
            discharge="general", era="post_9_11", need_branches=["education"]))
        self.assertIn("gi_bill_discharge_check", r["flags"])
        self.assertNotIn("General discharge qualifies", _t(r))

    def test_oth_note_does_not_say_general_qualifies_for_gi_bill(self):
        q = vab.check_qualification("other_than_honorable")
        self.assertNotIn("honorable or general", q["notes"])


class B6B8ToxicTest(unittest.TestCase):
    def test_clja_closed_family(self):
        r = tox.route_toxic_exposure(tox.ToxicExposureProfile(
            is_lejeune_family_member=True, discharge="honorable"))
        text = _t(r)
        self.assertIn("August 10, 2024", text)
        self.assertNotIn("can file a tort claim", text)
        self.assertIn(contacts.VA_CAMP_LEJEUNE_FAMILY_PROGRAM, text)

    def test_clja_closed_veteran(self):
        r = tox.route_toxic_exposure(tox.ToxicExposureProfile(camp_lejeune=True, discharge="honorable"))
        text = _t(r)
        self.assertNotIn("you may also sue", text)
        self.assertIn("August 10, 2024", text)

    def test_unverified_lejeune_number_gone(self):
        self.assertFalse(hasattr(contacts, "VA_CAMP_LEJEUNE"))
        r = tox.route_toxic_exposure(tox.ToxicExposureProfile(camp_lejeune=True, discharge="honorable"))
        self.assertNotIn("606-8198", _t(r))

    def test_pact_lists_match_va_gov(self):
        self.assertIn("Brain cancer", tox.PACT_CANCERS)
        self.assertNotIn("Bladder cancer", tox.PACT_CANCERS)  # Agent Orange item, not PACT burn pit
        self.assertIn("Sarcoidosis", tox.PACT_ILLNESSES)
        self.assertIn("lebanon", tox.PACT_ACT_LOCATIONS)
        self.assertNotIn("turkey", tox.PACT_ACT_LOCATIONS)

    def test_no_fake_registry_form(self):
        r = tox.route_toxic_exposure(tox.ToxicExposureProfile(era="post_9_11", discharge="honorable"))
        self.assertNotIn("10-10EZRF", _t(r))

    def test_thailand_pact_wording(self):
        r = tox.route_toxic_exposure(tox.ToxicExposureProfile(
            era="vietnam", locations_served=["thailand"], discharge="honorable"))
        self.assertIn("January 9, 1962 through June 30, 1976", _t(r))


class B7OthCareTest(unittest.TestCase):
    def test_no_two_year_window(self):
        q = med.check_qualification("other_than_honorable")
        self.assertNotIn("2-year", _t(q))
        self.assertIn("no time limit", _t(q))


class B9DollarsTest(unittest.TestCase):
    def test_current_amounts(self):
        r = vab.route_va_benefits(vab.VaBenefitsProfile(
            discharge="honorable", need_branches=["adaptive_housing", "burial"], disability_rating=100))
        text = _t(r)
        for new in ("$133,042", "$26,654", "$2,000", "$1,032"):
            self.assertIn(new, text)
        for old in ("$109,986", "$22,036", "$796"):
            self.assertNotIn(old, text)


class B10LegalTest(unittest.TestCase):
    def test_no_mst_presumption_claim(self):
        lr = legal.route_legal(legal.VetLegalProfile(legal_needs=["mst"], discharge="honorable"))
        wr = wv.route_women_veterans(wv.WomenVetProfile(needs=["mst"], discharge="honorable"))
        for r in (lr, wr):
            self.assertNotIn("presumes", _t(r))
            self.assertIn("indirect evidence", _t(r))

    def test_fee_rule(self):
        r = legal.route_legal(legal.VetLegalProfile(legal_needs=["predatory_lending"], discharge="honorable"))
        text = _t(r)
        self.assertNotIn("final decision. Period", text)
        self.assertIn("21-22a", text)

    def test_cemetery_rule(self):
        r = vab.route_va_benefits(vab.VaBenefitsProfile(discharge="honorable", need_branches=["burial"]))
        self.assertNotIn("honorable or general for national cemetery", _t(r))
        self.assertIn("not dishonorable", _t(r))


class B11B12MedTest(unittest.TestCase):
    def test_dependents_not_called_dic(self):
        r = med.route_med_disability(med.VetMedProfile(
            va_status="has_rating", discharge="honorable", disability_rating=50, has_dependents=True))
        self.assertNotIn("Dependency and Indemnity Compensation (DIC) allowance", _t(r))

    def test_smc_not_gated_at_100(self):
        r = med.route_med_disability(med.VetMedProfile(
            va_status="has_rating", discharge="honorable", disability_rating=60, caregiver_need=True))
        self.assertIn("smc_eval_recommended", r["flags"])
        self.assertIn("A 100% rating is not required", _t(r))

    def test_intent_to_file_offered(self):
        r = med.route_med_disability(med.VetMedProfile(
            va_status="enrolled_no_rating", discharge="honorable", disability_rating=None))
        self.assertIn("Intent to File", _t(r))


class B13GsaTest(unittest.TestCase):
    def test_no_veteran_priority_claim(self):
        r = biz.route_business_opportunity(biz.BusinessOpportunityProfile(
            discharge="honorable", need_branches=["surplus_access"]))
        text = _t(r)
        self.assertNotIn("priority bidding", text)
        self.assertNotIn("Priority Access", text)
        self.assertNotIn("get priority", text)


if __name__ == "__main__":
    unittest.main()
