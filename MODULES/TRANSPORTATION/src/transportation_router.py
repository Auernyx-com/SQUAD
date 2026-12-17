"""
transportation_router.py
SQUAD BAT — Transportation Division module entry point.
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

from Transportation_v0_1 import VetTransportProfile, route_transportation  # type: ignore
from local_resources import find_local_resources, format_local_resource_line  # type: ignore


VALID_TRANSPORT_NEEDS = {"va_appointment", "adaptive_vehicle", "rural", "daily_transit", "crisis", "relocation"}


@dataclass(frozen=True)
class TransportationResult:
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

    needs = payload.get("transport_needs", [])
    if needs and not isinstance(needs, list):
        errors.append("transport_needs must be a list of strings.")
    else:
        for n in (needs or []):
            if n not in VALID_TRANSPORT_NEEDS:
                errors.append(f"Invalid transport_need '{n}'. Valid: {sorted(VALID_TRANSPORT_NEEDS)}")

    rating = payload.get("disability_rating")
    if rating is not None:
        try:
            r = int(rating)
            if not (0 <= r <= 100):
                errors.append("disability_rating must be 0–100.")
        except (ValueError, TypeError):
            errors.append("disability_rating must be a number.")

    return errors


def _build_profile(payload: Dict[str, Any]) -> VetTransportProfile:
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

    return VetTransportProfile(
        transport_needs=_list("transport_needs"),
        has_sc_disability=_bool("has_sc_disability"),
        disability_rating=_int_or_none("disability_rating"),
        enrolled_va_healthcare=_bool("enrolled_va_healthcare"),
        is_rural=_bool("is_rural"),
        # C24 (do-not-guess): missing answers stay None, never True.
        has_vehicle=None if payload.get("has_vehicle") is None else bool(payload.get("has_vehicle")),
        can_drive=None if payload.get("can_drive") is None else bool(payload.get("can_drive")),
        needs_adaptive_vehicle=_bool("needs_adaptive_vehicle"),
        state=payload.get("state", ""),
        county=payload.get("county", ""),
    )


def _local_resource_tags(flags: List[str]) -> List[str]:
    """Service tags to search for, driven by the flags route_transportation()
    already computed. "transportation" is an exact match in the controlled
    vocabulary -- unlike most Divisions, no approximation needed here."""
    tags = ["transportation"]

    if "crisis_transport_track" in flags:
        # Confirmed by reading Track 6 directly: crisis_transport_track
        # points straight at the Veterans Crisis Line (988/838255) -- this
        # is genuinely a self-harm/crisis situation, not just "urgent," so
        # it earns the same crisis-widened mental_health search every other
        # Division's crisis path uses, not a made-up transport-specific tag.
        tags.append("mental_health")

    if "adaptive_vehicle_track" in flags:
        tags.append("prosthetics")

    return tags


def _is_crisis(flags: List[str]) -> bool:
    return "crisis_transport_track" in flags


def run(payload: Dict[str, Any]) -> TransportationResult:
    """
    Module entrypoint. No required fields — every veteran gets a path.
    """
    audit: Dict[str, Any] = {
        "module": "TRANSPORTATION",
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
        return TransportationResult(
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
        routing = route_transportation(profile)
    except Exception as exc:
        return TransportationResult(
            status="FAILED_CLOSED",
            primary_path=None,
            secondary_options=[],
            flags=["routing_exception"],
            next_action="Call 211 for local transport resources or contact your VA social worker.",
            key_resources=["211.org", "DAV — dav.org/find-a-chapter"],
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

    return TransportationResult(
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
