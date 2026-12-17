"""
Code check 2026-12-16 -- division logic / router / CLI fixes:
C1, C4, C9, C11, C12, C17, C23, C25, C26.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

import _test_receipts_isolation  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parents[1]
for sub in ("AGENTS/LOGIC", "AGENTS/CORE/PATHFINDER", "MODULES/_shared"):
    sys.path.insert(0, str(REPO_ROOT / sub))

import questionnaire_intake_bridge_v1 as bridge  # noqa: E402
import pf_coordinator_v1 as coordinator  # noqa: E402
import MedDisability_v0_1 as med  # noqa: E402
import VaBenefits_v0_1 as vab  # noqa: E402
import ToxicExposure_v0_1 as tox  # noqa: E402
import Transportation_v0_1 as trn  # noqa: E402


def _division(q, domain):
    intake = bridge.build_coordinator_intake(q, case_id="CASE_TEST_RT")
    res = coordinator.run_coordinator(intake)
    return next(r for r in res["division_results"] if r["domain"] == domain)


class C1FirstTimeClaimTest(unittest.TestCase):
    def test_never_contacted_veteran_asking_for_claims_gets_claim_path(self):
        p = med.VetMedProfile(va_status="not_enrolled", discharge="honorable", disability_rating=None,
                              need_branches=["initial_claim"])
        r = med.route_med_disability(p)
        self.assertIn("21-526EZ", r["primary_path"])
        self.assertIn("10-10EZ", r["primary_path"])  # enrollment kept beside it
        self.assertIn("unrated_claim_candidate", r["flags"])

    def test_bridge_sends_initial_claim_only_for_unrated(self):
        def nb(h): return bridge.build_coordinator_intake({"need": ["claims"], "va_history": h}, "X")["need_branches"]
        self.assertIn("initial_claim", nb("never"))
        self.assertNotIn("initial_claim", nb("receiving_comp"))
        self.assertNotIn("initial_claim", nb("denied"))


class C9DishonorableAndUnknownTest(unittest.TestCase):
    def test_dishonorable_keeps_routing_to_non_va_help(self):
        for r in (med.route_med_disability(med.VetMedProfile(va_status="not_enrolled", discharge="dishonorable",
                                                               disability_rating=None, need_branches=[])),
                  vab.route_va_benefits(vab.VaBenefitsProfile(discharge="dishonorable"))):
            text = json.dumps(r)
            self.assertNotIn("no other VA process can move forward", text)
            self.assertNotIn("before any other step", text)
            self.assertIn("you do not have to wait", text)

    def test_unknown_discharge_does_not_claim_no_bar(self):
        for notes in (med.check_qualification("unknown")["notes"], vab.check_qualification("unknown")["notes"]):
            self.assertNotIn("does not bar access", notes)
            self.assertIn("DD-214", notes)


class C4MedicalDischargeTest(unittest.TestCase):
    def test_medical_retiree_routes(self):
        d = _division({"discharge": "medical", "need": ["medical"], "va_history": "healthcare_only",
                       "location": {"state": "CO", "county": "Mesa"}}, "MEDICAL")
        self.assertEqual(d["status"], "COMPLETED")


class C11PactLocationTest(unittest.TestCase):
    def _r(self, era, locs=()):
        return tox.route_toxic_exposure(tox.ToxicExposureProfile(
            discharge="honorable", era=era, exposure_types=["unknown"], locations_served=list(locs)))

    def test_era_alone_is_not_presumptive_headline(self):
        self.assertIn("check whether", self._r("post_9_11")["primary_path"])

    def test_named_location_gets_presumptive_headline(self):
        loc = sorted(tox.PACT_ACT_LOCATIONS)[0]
        self.assertIn("Presumptive Claim", self._r("post_9_11", [loc])["primary_path"])

    def test_gulf_war_branch_is_reachable(self):
        self.assertIn("Gulf War", self._r("gulf_war")["primary_path"])


class C12OneSourceForNumbersTest(unittest.TestCase):
    NUM = re.compile(r"1-\d{3}-[0-9A-Z]{3}-[0-9A-Z]{4}|\b\d{3}-\d{3}-\d{4}\b")

    def test_no_phone_numbers_outside_contacts_py(self):
        files = list((REPO_ROOT / "AGENTS" / "LOGIC").glob("*.py")) + \
            list((REPO_ROOT / "MODULES").glob("*/src/*.py")) + list((REPO_ROOT / "MODULES").glob("*/cli/*.py"))
        hits = []
        for f in files:
            if f.name in ("contacts.py",):
                continue
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if line.lstrip().startswith("#"):
                    continue
                if self.NUM.search(line):
                    hits.append(f"{f.relative_to(REPO_ROOT)}:{i}")
        self.assertEqual(hits, [])

    def test_one_label_for_1_800_342_9647(self):
        text = (REPO_ROOT / "AGENTS/LOGIC/Legal_v0_1.py").read_text() + (REPO_ROOT / "AGENTS/LOGIC/Housing_v0_1.py").read_text()
        self.assertNotIn("Servicemember Legal Center", text)


class C17SmallSlipsTest(unittest.TestCase):
    def test_low_rating_is_not_marked_travel_eligible(self):
        r = trn.route_transportation(trn.VetTransportProfile(
            transport_needs=["va_appointment"], disability_rating=10, has_sc_disability=True))
        self.assertNotIn("btsss_eligible", r["flags"])
        self.assertIn("btsss_check_recommended", r["flags"])

    def test_woven_url_and_label(self):
        text = (REPO_ROOT / "AGENTS/LOGIC/WomenVeterans_v0_1.py").read_text()
        self.assertNotIn("WOMEN VETERANS/ProgramOverview", text)
        self.assertNotIn("VA-run peer support", text)


CLIS = ["BUSINESS_OPPORTUNITY/cli/business_opportunity_cli.py", "LEGAL/cli/legal_cli.py",
        "MEDICAL_DISABILITY/cli/med_disability_cli.py", "TOXIC_EXPOSURE/cli/toxic_exposure_cli.py",
        "TRANSPORTATION/cli/transportation_cli.py", "VA_BENEFITS/cli/va_benefits_cli.py",
        "WOMEN_VETERANS/cli/women_veterans_cli.py"]


class C25C26CliAndRouterShapesTest(unittest.TestCase):
    def _cli(self, cli, payload):
        return subprocess.run([sys.executable, str(REPO_ROOT / "MODULES" / cli), payload, "--raw"],
                              capture_output=True, text=True, timeout=60)

    def test_no_traceback_and_exit_code_matches_status(self):
        for cli in CLIS:
            for payload in ("{}", "[1]", '{"discharge": []}'):
                with self.subTest(cli=cli, payload=payload):
                    p = self._cli(cli, payload)
                    self.assertNotIn("Traceback", p.stdout + p.stderr)
                    status = json.loads(p.stdout)["status"]
                    want = 0 if status == "OK" else 3 if status == "NEEDS_INPUT" else 1
                    self.assertEqual(p.returncode, want)

    def test_failed_result_does_not_show_exception_text_to_veteran(self):
        p = self._cli("LEGAL/cli/legal_cli.py", "[1]")
        out = json.loads(p.stdout)
        self.assertNotIn("payload must be", " ".join(out["notes"]))


class C23BusinessTryTest(unittest.TestCase):
    def test_business_routing_exception_is_contained(self):
        sys.path.insert(0, str(REPO_ROOT / "MODULES/BUSINESS_OPPORTUNITY/src"))
        import business_opportunity_router as b
        import unittest.mock as mock
        with mock.patch.object(b, "route_business_opportunity", side_effect=RuntimeError("x")):
            r = b.route({"discharge": "honorable"})
        self.assertEqual(r.status, "FAILED_CLOSED")
        self.assertIn("RuntimeError", r.audit["exception"])


if __name__ == "__main__":
    unittest.main()
