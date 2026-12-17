"""
toxic_exposure_router.py
SQUAD BAT — Toxic Exposure Division module entry point.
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

from ToxicExposure_v0_1 import ToxicExposureProfile, route_toxic_exposure  # type: ignore
from local_resources import find_local_resources, format_local_resource_line  # type: ignore

# Code check 2026-12-16, C12: phone numbers come from MODULES/_shared/contacts.py only.
import os as _os_cc
import sys as _sys_cc
_CC_SHARED = _os_cc.path.normpath(_os_cc.path.join(_os_cc.path.dirname(__file__), '..', '..', '_shared'))
if _CC_SHARED not in _sys_cc.path:
    _sys_cc.path.insert(0, _CC_SHARED)
import contacts as _cc  # type: ignore  # noqa: E402

# No dedicated "toxic exposure" tag exists in the controlled vocabulary --
# this Division's real-world need is filing/refiling a claim (PACT Act,
# Agent Orange, Gulf War, etc.), which is exactly what claims_assistance
# and benefits_navigation cover. "specialty_care" added for the medical
# follow-up (registry exam, condition-specific care) every track
# recommends alongside the claim itself.
_LOCAL_RESOURCE_TAGS = ["claims_assistance", "benefits_navigation", "specialty_care"]


VALID_EXPOSURE_TYPES = {
    "burn_pit", "agent_orange", "camp_lejeune",
    "gulf_war_syndrome", "radiation", "pfas", "unknown"
}
VALID_ERA = {
    "post_9_11", "gulf_war", "vietnam", "korea",
    "cold_war", "wwii", "unknown"
}
VALID_CONDITIONS = {
    "respiratory", "cancer", "neurological", "gi", "chronic_fatigue",
    "skin", "cardiac", "reproductive", "undiagnosed", "none_yet"
}
VALID_DISCHARGE = {"honorable", "general", "other_than_honorable", "dishonorable", "unknown"}


@dataclass(frozen=True)
class ToxicExposureResult:
    status: str
    primary_path: Optional[str]
    secondary_options: List[str]
    flags: List[str]
    next_action: Optional[str]
    key_resources: List[str]
    key_forms: List[str]
    notes: List[str]
    presumptive_conditions: List[str]
    questions: List[str]
    audit: Dict[str, Any]


def _validate(payload: Dict[str, Any]) -> List[str]:
    errors = []

    for field_name, valid_set in [
        ("exposure_types", VALID_EXPOSURE_TYPES),
        ("conditions", VALID_CONDITIONS),
    ]:
        vals = payload.get(field_name, [])
        if vals and not isinstance(vals, list):
            errors.append(f"{field_name} must be a list.")
        else:
            for v in (vals or []):
                if v not in valid_set:
                    errors.append(f"Invalid {field_name} value '{v}'. Valid: {sorted(valid_set)}")

    # era and discharge may arrive as lists (multi-select intake) — normalize to first value
    era_raw = payload.get("era", "")
    era = (era_raw[0] if era_raw else "") if isinstance(era_raw, list) else era_raw  # C25
    if era and era not in VALID_ERA:
        errors.append(f"Invalid era '{era}'. Valid: {sorted(VALID_ERA)}")

    discharge_raw = payload.get("discharge", "")
    discharge = (discharge_raw[0] if discharge_raw else "") if isinstance(discharge_raw, list) else discharge_raw  # C25: [] crashed
    if discharge and discharge not in VALID_DISCHARGE:
        errors.append(f"Invalid discharge '{discharge}'. Valid: {sorted(VALID_DISCHARGE)}")

    return errors


def _build_profile(payload: Dict[str, Any]) -> ToxicExposureProfile:
    def _bool(key: str) -> bool:
        return bool(payload.get(key, False))

    def _list(key: str) -> List[str]:
        val = payload.get(key, [])
        return val if isinstance(val, list) else []

    def _str_or_first(key: str, default: str = "") -> str:
        val = payload.get(key, default)
        return (val[0] if val else default) if isinstance(val, list) else (val or default)  # C25: [] crashed

    return ToxicExposureProfile(
        exposure_types=_list("exposure_types"),
        era=_str_or_first("era", "unknown"),
        locations_served=_list("locations_served"),
        conditions=_list("conditions"),
        camp_lejeune=_bool("camp_lejeune"),
        is_lejeune_family_member=_bool("is_lejeune_family_member"),
        has_existing_claim=_bool("has_existing_claim"),
        was_previously_denied=_bool("was_previously_denied"),
        enrolled_va_healthcare=_bool("enrolled_va_healthcare"),
        discharge=_str_or_first("discharge", "unknown"),
        state=payload.get("state", ""),
        county=payload.get("county", ""),
    )


def run(payload: Dict[str, Any]) -> ToxicExposureResult:
    """
    Module entrypoint. No required fields — every veteran gets a path.
    """
    audit: Dict[str, Any] = {
        "module": "TOXIC_EXPOSURE",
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
        return ToxicExposureResult(
            status="NEEDS_INPUT",
            primary_path=None,
            secondary_options=[],
            flags=["validation_error"],
            next_action=None,
            key_resources=[],
            key_forms=[],
            notes=[],
            presumptive_conditions=[],
            questions=errors,
            audit={**audit, "errors": errors},
        )

    try:
        if _early_exc is not None:
            raise _early_exc
        profile = _build_profile(payload)
        routing = route_toxic_exposure(profile)
    except Exception as exc:
        return ToxicExposureResult(
            status="FAILED_CLOSED",
            primary_path=None,
            secondary_options=[],
            flags=["routing_exception"],
            next_action=f"Call {_cc.VA_MAIN_LINE} and ask about PACT Act eligibility and the Burn Pit Registry.",
            key_resources=[
                "PACT Act — va.gov/pact-act-information",
                "Burn Pits 360 — burnpits360.org",
            ],
            key_forms=[],
            # Code check 2026-12-16, C26: the raw exception text used to be
            # shown to the veteran here; it stays in the audit only.
            notes=["Pathfinder hit an internal error while routing this area. The contact above can help you directly."],
            presumptive_conditions=[],
            questions=[],
            audit={**audit, "exception": f"{type(exc).__name__}: {exc}"[:300]},
        )

    key_resources = list(routing.get("key_resources", []))
    local = find_local_resources(
        state=profile.state,
        county=profile.county,
        service_tags=_LOCAL_RESOURCE_TAGS,
    )
    key_resources.extend(format_local_resource_line(r) for r in local)

    return ToxicExposureResult(
        status="OK",
        primary_path=routing.get("primary_path"),
        secondary_options=routing.get("secondary_options", []),
        flags=routing.get("flags", []),
        next_action=routing.get("next_action"),
        key_resources=key_resources,
        key_forms=routing.get("key_forms", []),
        notes=routing.get("notes", []),
        presumptive_conditions=routing.get("presumptive_conditions", []),
        questions=[],
        audit=audit,
    )
