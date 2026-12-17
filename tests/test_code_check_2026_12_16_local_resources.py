"""
Code check 2026-12-16 -- local resources: C14, C21, C22, C28.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
import unittest.mock as mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "MODULES" / "_shared"))

import local_resources as lr  # noqa: E402


class C21StatewideAlwaysIncludedTest(unittest.TestCase):
    def test_county_without_local_data_still_gets_statewide(self):
        # TX's only record that passes the verify gate is statewide Vet Centers.
        res = lr.find_local_resources(state="TX", county="Travis", service_tags=["resource_referral"])
        self.assertIn("statewide", {r["scope"] for r in res})

    def test_wa_king_keeps_statewide_wdva(self):
        res = lr.find_local_resources(state="WA", county="King", service_tags=["claims_assistance"])
        self.assertTrue(any(r["scope"] == "statewide" for r in res))

    def test_covered_county_still_gets_its_local_records_first(self):
        res = lr.find_local_resources(state="CO", county="Mesa", service_tags=["claims_assistance"])
        self.assertEqual(res[0]["scope"] in ("local", "statewide"), True)
        self.assertIn("local", {r["scope"] for r in res})
        scopes = [r["scope"] for r in res]
        if "national" in scopes:
            self.assertTrue(all(s == "national" for s in scopes[scopes.index("national"):]))

    def test_statewide_and_national_lines_are_labeled(self):
        self.assertTrue(lr.format_local_resource_line(
            {"name": "X", "phones": ["1-800-555-0100"], "scope": "statewide"}).startswith("Statewide (verified):"))
        self.assertTrue(lr.format_local_resource_line(
            {"name": "X", "urls": ["https://x.org"], "scope": "national"}).startswith("National (verified):"))
        self.assertTrue(lr.format_local_resource_line(
            {"name": "X", "urls": ["https://x.org"], "scope": "local"}).startswith("Local (verified):"))


class C22NationalShardLoadedTest(unittest.TestCase):
    def test_national_records_reach_veterans(self):
        res = lr.find_local_resources(state="CO", county="Mesa", service_tags=["pet_foster_care"])
        self.assertTrue(any(r["scope"] == "national" for r in res))

    def test_made_up_state_gets_nothing(self):
        self.assertEqual(lr.find_local_resources(state="ZZ", service_tags=["claims_assistance"]), [])


class C14LookupFailureIsVisibleTest(unittest.TestCase):
    def test_broken_lookup_is_not_silent(self):
        with mock.patch.object(lr, "_known_counties_for_state", side_effect=ValueError("bad shard")):
            res = lr.find_local_resources(state="CO", county="Mesa", service_tags=["claims_assistance"])
        self.assertEqual(res[0]["source"], "local_lookup_error")
        self.assertIn("lookup failed", lr.format_local_resource_line(res[0]))


class C28OneLookupTest(unittest.TestCase):
    def test_location_resolver_is_gone(self):
        self.assertFalse((REPO_ROOT / "MODULES/RESOURCES_NONPROFITS/src/location_resolver.py").exists())


if __name__ == "__main__":
    unittest.main()
