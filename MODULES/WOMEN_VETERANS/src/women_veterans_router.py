"""
women_veterans_router.py
SQUAD BAT — Women Veterans Division module entry point.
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

from WomenVeterans_v0_1 import WomenVetProfile, route_women_veterans  # type: ignore
from local_resources import find_local_resources, format_local_resource_line  # type: ignore

# Code check 2026-12-16, C12: phone numbers come from MODULES/_shared/contacts.py only.
import os as _os_cc
import sys as _sys_cc
_CC_SHARED = _os_cc.path.normpath(_os_cc.path.join(_os_cc.path.dirname(__file__), '..', '..', '_shared'))
if _CC_SHARED not in _sys_cc.path:
    _sys_cc.path.insert(0, _CC_SHARED)
import contacts as _cc  # type: ignore  # noqa: E402


VALID_NEEDS = {
    "healthcare", "maternity", "mst", "mental_health", "reproductive_health",
    "housing", "childcare", "peer_support", "benefits_help"
}
VALID_DISCHARGE = {"honorable", "general", "other_than_honorable", "dishonorable", "unknown"}

# Found via a top-down audit: this router validated and read a field named
# "housing_situation" against {"stable","at_risk","homeless","unknown"} --
# but questionnaire_intake_bridge_v1.py (the actual real-intake path) has
# never sent that field name at all. It sends "housing_status", with values
# unhoused/unstable/at_risk/stable/unknown (see that module's own
# _map_housing_status) -- every other division's router (housing_router.py
# included) already reads exactly that field/vocabulary. Confirmed directly:
# on real bridge-built intake, payload.get("housing_situation", "") is always
# "" (key never present), so _validate()'s housing check silently no-opped
# and _build_profile() always fell back to housing_situation="unknown" --
# regardless of what the veteran actually answered. WomenVeterans_v0_1.py's
# own Track 6 (Housing/Homeless), specifically reordered ahead of Track 1 in
# an earlier fix because a housing crisis must take priority, keys directly
# off profile.housing_situation in ("homeless", "at_risk") -- unreachable
# from real intake data for as long as this mismatch existed. No existing
# test caught this because tests/test_women_veterans.py constructs
# WomenVetProfile directly, bypassing this router (and its field-name bug)
# entirely.
VALID_HOUSING_STATUS = {"unhoused", "unstable", "at_risk", "stable", "unknown"}

# Translates the bridge's shared vocabulary into WomenVeterans_v0_1.py's own
# internal one (which predates the bridge and was never reconciled with it).
# "unhoused" -> "homeless" is a direct semantic match. "unstable" has no
# exact equivalent in the internal vocabulary; "at_risk" is the closest
# available bucket -- same kind of documented approximation the bridge
# itself already makes for other fields, not a silent guess.
_HOUSING_STATUS_TO_INTERNAL = {
    "unhoused": "homeless",
    "unstable": "at_risk",
    "at_risk": "at_risk",
    "stable": "stable",
    "unknown": "unknown",
}


def _map_housing_status(raw: str) -> str:
    return _HOUSING_STATUS_TO_INTERNAL.get(raw, "unknown")


# Found immediately after the fix above shipped, while auditing
# women_veterans_cli.py in the same pass: that standalone interactive CLI
# (a real, separate caller of this router, not going through the bridge at
# all) sets "housing_situation" directly in WomenVeterans_v0_1.py's own
# native vocabulary (stable/at_risk/homeless/unknown) -- which is exactly
# the field/vocabulary this router read BEFORE the fix above. Reading only
# "housing_status" now (the bridge's field) silently broke the CLI's own
# housing question: confirmed directly, women_veterans_cli.py
# '{"needs": ["housing"], "housing_situation": "homeless"}' produced
# flags=["housing_track", "womens_healthcare_track"] with no
# "homeless_urgent" -- the exact bug the previous fix was supposed to close,
# reintroduced for a different caller. Both are legitimate: the bridge
# needs translation, the CLI's native vocabulary needs none. housing_status
# takes precedence if a caller somehow sends both.
VALID_HOUSING_SITUATION_NATIVE = {"stable", "at_risk", "homeless", "unknown"}


def _resolve_housing_status(payload: Dict[str, Any]) -> str:
    if "housing_status" in payload:
        return _map_housing_status(payload.get("housing_status") or "unknown")
    raw = payload.get("housing_situation")
    if raw in VALID_HOUSING_SITUATION_NATIVE:
        return raw
    return "unknown"


@dataclass(frozen=True)
class WomenVeteransResult:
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

    needs = payload.get("needs", [])
    if needs and not isinstance(needs, list):
        errors.append("needs must be a list of strings.")
    else:
        for n in (needs or []):
            if n not in VALID_NEEDS:
                errors.append(f"Invalid need '{n}'. Valid: {sorted(VALID_NEEDS)}")

    discharge_raw = payload.get("discharge", "")
    discharge = (discharge_raw[0] if discharge_raw else "") if isinstance(discharge_raw, list) else discharge_raw  # C25: [] crashed
    if discharge and discharge not in VALID_DISCHARGE:
        errors.append(f"Invalid discharge '{discharge}'. Valid: {sorted(VALID_DISCHARGE)}")

    if "housing_status" in payload:
        housing = payload.get("housing_status") or ""
        if housing and housing not in VALID_HOUSING_STATUS:
            errors.append(f"Invalid housing_status '{housing}'. Valid: {sorted(VALID_HOUSING_STATUS)}")
    elif "housing_situation" in payload:
        housing = payload.get("housing_situation") or ""
        if housing and housing not in VALID_HOUSING_SITUATION_NATIVE:
            errors.append(f"Invalid housing_situation '{housing}'. Valid: {sorted(VALID_HOUSING_SITUATION_NATIVE)}")

    rating = payload.get("disability_rating")
    if rating is not None:
        try:
            r = int(rating)
            if not (0 <= r <= 100):
                errors.append("disability_rating must be 0–100.")
        except (ValueError, TypeError):
            errors.append("disability_rating must be a number.")

    return errors


def _build_profile(payload: Dict[str, Any]) -> WomenVetProfile:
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

    return WomenVetProfile(
        needs=_list("needs"),
        enrolled_va_healthcare=_bool("enrolled_va_healthcare"),
        is_pregnant=_bool("is_pregnant"),
        has_young_children=_bool("has_young_children"),
        has_mst=_bool("has_mst"),
        has_ptsd=_bool("has_ptsd"),
        has_depression_anxiety=_bool("has_depression_anxiety"),
        housing_situation=_resolve_housing_status(payload),
        disability_rating=_int_or_none("disability_rating"),
        discharge=(lambda v: (v[0] if v else "unknown") if isinstance(v, list) else v)(payload.get("discharge", "unknown")),  # C25
        state=payload.get("state", ""),
        county=payload.get("county", ""),
    )


def _local_resource_tags(flags: List[str]) -> List[str]:
    """Service tags to search for, driven by the flags route_women_veterans()
    already computed."""
    tags: List[str] = []

    if any(f in flags for f in ("housing_track", "homeless_urgent")):
        tags.extend(["housing_support", "homelessness_prevention", "emergency_shelter"])

    if "womens_healthcare_track" in flags or "maternity_track" in flags or "reproductive_health_track" in flags:
        tags.append("primary_care")

    if "mst_track" in flags:
        tags.append("mst_counseling")

    if any(f in flags for f in ("mental_health_track", "ptsd_track")):
        tags.append("mental_health")

    if "childcare_track" in flags:
        tags.append("family_support")

    if "peer_support_track" in flags:
        tags.extend(["mental_health_peer_support", "social_connection"])

    if "benefits_help_track" in flags:
        tags.extend(["benefits_navigation", "claims_assistance"])

    # Every veteran gets at least a general starting point, matching every
    # other Division's baseline-tag convention.
    if not tags:
        tags.append("resource_referral")

    return tags


def _is_crisis(flags: List[str]) -> bool:
    # No dedicated self-harm signal exists on WomenVetProfile -- homeless_urgent
    # is the closest available "this is urgent" signal this Division has,
    # matching Housing's own treatment of chronic homelessness as urgent.
    return "homeless_urgent" in flags


def run(payload: Dict[str, Any]) -> WomenVeteransResult:
    audit: Dict[str, Any] = {
        "module": "WOMEN_VETERANS",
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
        return WomenVeteransResult(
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
        routing = route_women_veterans(profile)
    except Exception as exc:
        return WomenVeteransResult(
            status="FAILED_CLOSED",
            primary_path=None,
            secondary_options=[],
            flags=["routing_exception"],
            next_action=f"Call the Women Veterans Call Center: {_cc.WOMEN_VETERANS_CALL_CENTER}.",
            key_resources=[f"Women Veterans Call Center — {_cc.WOMEN_VETERANS_CALL_CENTER}"],
            key_forms=[],
            # Code check 2026-12-16, C26: the raw exception text used to be
            # shown to the veteran here; it stays in the audit only.
            notes=["Pathfinder hit an internal error while routing this area. The contact above can help you directly."],
            questions=[],
            audit={**audit, "exception": f"{type(exc).__name__}: {exc}"[:300]},
        )

    result_flags = routing.get("flags", [])
    key_resources = list(routing.get("key_resources", []))
    local = find_local_resources(
        state=profile.state,
        county=profile.county,
        service_tags=_local_resource_tags(result_flags),
        crisis_or_self_harm=_is_crisis(result_flags),
    )
    key_resources.extend(format_local_resource_line(r) for r in local)

    return WomenVeteransResult(
        status="OK",
        primary_path=routing.get("primary_path"),
        secondary_options=routing.get("secondary_options", []),
        flags=result_flags,
        next_action=routing.get("next_action"),
        key_resources=key_resources,
        key_forms=routing.get("key_forms", []),
        notes=routing.get("notes", []),
        questions=[],
        audit=audit,
    )
