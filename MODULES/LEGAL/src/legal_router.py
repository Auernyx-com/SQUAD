"""
legal_router.py
SQUAD BAT — Legal Division module entry point.

Wraps Legal_v0_1.py routing logic with standard module interface.
"""

from __future__ import annotations

import sys
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

_LOGIC_PATH = os.path.join(os.path.dirname(__file__), '..', '..', '..', 'AGENTS', 'LOGIC')
if _LOGIC_PATH not in sys.path:
    sys.path.insert(0, _LOGIC_PATH)

_SHARED_PATH = os.path.join(os.path.dirname(__file__), '..', '..', '_shared')
if _SHARED_PATH not in sys.path:
    sys.path.insert(0, _SHARED_PATH)

from Legal_v0_1 import VetLegalProfile, route_legal  # type: ignore
from local_resources import find_local_resources, format_local_resource_line  # type: ignore


VALID_LEGAL_NEEDS = {
    "discharge_upgrade", "va_appeal", "mst", "civilian_legal",
    "records_correction", "predatory_lending", "benefits_denial",
    "medical_retirement_dispute", "veterans_treatment_court", "criminal_defense",
    "va_facility_issues",
}
VALID_DISCHARGE = {
    "honorable", "general", "other_than_honorable", "dishonorable",
    "unknown", "medical", "entry_level", "bcd",
}
VALID_APPEALS_LANE = {"none", "hlr", "supplemental", "bva", "cavc", "unknown"}
VALID_CIVILIAN_ISSUE = {"housing", "employment", "family", "consumer", "criminal_record", "dv", "other", ""}


@dataclass(frozen=True)
class LegalResult:
    status: str
    primary_path: Optional[str]
    secondary_options: List[str]
    flags: List[str]
    next_action: Optional[str]
    key_resources: List[str]
    key_forms: List[str]
    notes: List[str]
    questions: List[str]
    audit: Dict[str, Any]


def _validate(payload: Dict[str, Any]) -> List[str]:
    errors = []

    needs = payload.get("legal_needs", [])
    if needs and not isinstance(needs, list):
        errors.append("legal_needs must be a list of strings.")
    else:
        for n in (needs or []):
            if n not in VALID_LEGAL_NEEDS:
                errors.append(f"Invalid legal_need '{n}'. Valid: {sorted(VALID_LEGAL_NEEDS)}")

    discharge_raw = payload.get("discharge", "")
    discharge = (discharge_raw[0] if discharge_raw else "") if isinstance(discharge_raw, list) else discharge_raw  # C25: [] crashed
    if discharge and discharge not in VALID_DISCHARGE:
        errors.append(f"Invalid discharge '{discharge}'. Valid: {sorted(VALID_DISCHARGE)}")

    lane = payload.get("appeals_lane", "")
    if lane and lane not in VALID_APPEALS_LANE:
        errors.append(f"Invalid appeals_lane '{lane}'. Valid: {sorted(VALID_APPEALS_LANE)}")

    issue = payload.get("civilian_issue", "")
    if issue and issue not in VALID_CIVILIAN_ISSUE:
        errors.append(f"Invalid civilian_issue '{issue}'. Valid: {sorted(VALID_CIVILIAN_ISSUE)}")

    years = payload.get("years_since_discharge")
    if years is not None:
        try:
            int(years)
        except (ValueError, TypeError):
            errors.append("years_since_discharge must be a number.")

    return errors


def _build_profile(payload: Dict[str, Any]) -> VetLegalProfile:
    def _bool(key: str) -> bool:
        return bool(payload.get(key, False))

    def _list(key: str) -> List[str]:
        val = payload.get(key, [])
        return val if isinstance(val, list) else []

    def _int_or_none(key: str) -> Optional[int]:
        val = payload.get(key)
        if val is None:
            return None
        try:
            return int(val)
        except (ValueError, TypeError):
            return None

    def _str_or_first(key: str, default: str = "") -> str:
        val = payload.get(key, default)
        return (val[0] if val else default) if isinstance(val, list) else (val or default)  # C25: [] crashed

    # va_facility_issues comes from the intake as a single-select string value.
    # Any value other than 'no' or empty means obstruction routing is required.
    _va_facility_raw = payload.get("va_facility_issues", "") or ""
    _va_facility_obstruction = (
        _bool("va_facility_obstruction") or
        _va_facility_raw in ("complaints", "obstruction", "distrust")
    )

    return VetLegalProfile(
        legal_needs=_list("legal_needs"),
        discharge=_str_or_first("discharge", "unknown"),
        medical_discharge_type=payload.get("medical_discharge_type", "unknown"),
        years_since_discharge=_int_or_none("years_since_discharge"),
        branch=_str_or_first("branch", "unknown"),
        has_denied_claim=_bool("has_denied_claim"),
        medical_retirement_va_dispute=_bool("medical_retirement_va_dispute"),
        has_extensive_military_medical_records=_bool("has_extensive_military_medical_records"),
        appeals_lane=payload.get("appeals_lane", "none"),
        has_mst=_bool("has_mst"),
        active_criminal_case=_bool("active_criminal_case"),
        criminal_case_type=payload.get("criminal_case_type", ""),
        claiming_self_defense=_bool("claiming_self_defense"),
        civilian_issue=payload.get("civilian_issue", ""),
        has_ucmj_history=_bool("has_ucmj_history"),
        is_chronically_homeless=_bool("is_chronically_homeless"),
        va_facility_obstruction=_va_facility_obstruction,
        state=payload.get("state", ""),
        county=payload.get("county", ""),
    )


def _local_resource_tags(flags: List[str]) -> List[str]:
    """Service tags to search for, driven by the flags route_legal()
    already computed."""
    tags = ["legal_referral", "legal_advocacy", "advocacy"]

    if any(f in flags for f in ("mst_track", "mst_discharge_upgrade")):
        tags.append("mst_counseling")

    if "family_legal_issue" in flags:
        tags.append("family_support")

    if "dv_criminal_case" in flags:
        tags.append("dv_advocacy")

    if any(f in flags for f in ("predatory_lending_track", "consumer_legal_issue")):
        tags.append("financial_counseling")

    if "va_facility_obstruction_track" in flags:
        tags.append("advocacy")

    return tags


def run(payload: Dict[str, Any]) -> LegalResult:
    """
    Module entrypoint. No required fields — every veteran gets a path.

    Optional fields:
        legal_needs (list), discharge (str), years_since_discharge (int),
        branch (str), has_denied_claim (bool), appeals_lane (str),
        has_mst (bool), civilian_issue (str), has_ucmj_history (bool),
        state (str), county (str)
    """
    audit: Dict[str, Any] = {
        "module": "LEGAL",
        "version": "0.1.0",
        "input_keys": sorted(payload.keys()) if isinstance(payload, dict) else [],
    }

    # Code check 2026-12-16, C25: a non-object payload ('[1]') or an empty
    # discharge list crashed with a traceback before the try below. An
    # unknown shape is Law 1 trigger 2 (unknown schema): it is raised inside
    # the routing try so it closes with this division's direct contact.
    _early_exc = None
    errors = None
    try:
        if not isinstance(payload, dict):
            raise TypeError("payload must be a JSON object")
        errors = _validate(payload)
    except Exception as exc:  # noqa: BLE001 -- re-raised in the routing try below
        _early_exc = exc
    if errors:
        return LegalResult(
            status="NEEDS_INPUT",
            primary_path=None,
            secondary_options=[],
            flags=["validation_error"],
            next_action=None,
            key_resources=[],
            key_forms=[],
            notes=[],
            questions=errors,
            audit={**audit, "errors": errors},
        )

    try:
        if _early_exc is not None:
            raise _early_exc
        profile = _build_profile(payload)
        routing = route_legal(profile)
    except Exception as exc:
        return LegalResult(
            status="FAILED_CLOSED",
            primary_path=None,
            secondary_options=[],
            flags=["routing_exception"],
            next_action="Contact NVLSP at nvlsp.org or call 211 for local legal aid.",
            key_resources=["NVLSP — nvlsp.org", "211.org"],
            key_forms=[],
            # Code check 2026-12-16, C26: the raw exception text used to be
            # shown to the veteran here; it stays in the audit only.
            notes=["Pathfinder hit an internal error while routing this area. The contact above can help you directly."],
            questions=[],
            audit={**audit, "exception": f"{type(exc).__name__}: {exc}"[:300]},
        )

    key_resources = list(routing.get("key_resources", []))
    local = find_local_resources(
        state=profile.state,
        county=profile.county,
        service_tags=_local_resource_tags(routing.get("flags", [])),
    )
    key_resources.extend(format_local_resource_line(r) for r in local)

    return LegalResult(
        status="OK",
        primary_path=routing.get("primary_path"),
        secondary_options=routing.get("secondary_options", []),
        flags=routing.get("flags", []),
        next_action=routing.get("next_action"),
        key_resources=key_resources,
        key_forms=routing.get("key_forms", []),
        notes=routing.get("notes", []),
        questions=[],
        audit=audit,
    )
