"""
questionnaire_intake_bridge_v1.py
SQUAD BAT — translates a real wyerd-squad questionnaire submission
(tool/index.html's `intake` object, as sent to pathfinder-worker's /process)
into a valid Pathfinder Coordinator intake (pf_coordinator_v1.run_coordinator).

Why this exists
----------------
Found via a top-down review, verified directly against both codebases: the
questionnaire and the coordinator/division routers were built independently
and use completely incompatible vocabularies for almost every shared field.
None of this is in KNOWN_GAPS.md. Confirmed concretely, not assumed:

  - discharge: questionnaire sends general_uhc/oth/bcd/entry_level/medical;
    every division router's VALID_DISCHARGE only accepts
    honorable/general/other_than_honorable/dishonorable/unknown. A veteran
    selecting OTH or Bad Conduct Discharge — the population Fail-Closed
    Design Law #4 explicitly names as needing the most careful handling —
    would fail router validation outright without this bridge.
  - era: questionnaire sends a MULTI-select array including post_911 (no
    underscore); the router expects a SINGLE value post_9_11 (underscore).
  - disability_rating: questionnaire sends string range buckets (0_20,
    70_90, tdiu); the router requires an integer 0-100 used in real
    threshold checks (verified: AGENTS/LOGIC/VaBenefits_v0_1.py gates a VR&E
    recommendation on `rating >= 10`). A naive midpoint guess for "0_20"
    (e.g. 10) would cross that threshold and falsely recommend VR&E to a
    veteran who may actually be at 0%. Same pattern confirmed for
    income_monthly (a pension eligibility check gates on `< 2000`).
  - housing_status: questionnaire's granular options (unsheltered/car/
    shelter/couch/unstable_housed/stable) don't match the router's
    VALID_HOUSING_STATUS (unhoused/unstable/at_risk/stable/unknown) at all.
  - need (housing/medical/claims/...) needs mapping to the coordinator's
    domain vocabulary (HOUSING/MEDICAL/CLAIMS/...) — and "crisis" is a need
    option but not a routable domain; it maps to the coordinator's separate
    crisis.flagged mechanism instead.
  - urgency: questionnaire sends tonight/days/weeks/planning; the formal
    schema's constraints.urgency wants IMMEDIATE/HIGH/STANDARD, but the
    coordinator's OWN inline edge-case check reads a *different*, lowercase,
    non-namespaced `urgency` field ("high") — an inconsistency inside
    pf_coordinator_v1.py itself, not introduced here. Both forms are set so
    either code path sees a consistent signal.

Design principle for every range/bucket value below: when a threshold check
in the actual routing logic is directional (>= for disability_rating, < for
income), map to whichever bound of the selected range can NEVER falsely
claim the veteran clears (or misses) that threshold. Guessing a midpoint
would be exactly the kind of unverified inference this project's own
"never guess, never present a guess as fact" design law exists to prevent.

Known, documented limitations of this bridge (not silently smoothed over):
  - discharge values bcd, entry_level, and medical have no clean equivalent
    in the routers' VALID_DISCHARGE set. bcd and entry_level are mapped to
    the closest functional analog (documented below); medical is passed
    through UNCHANGED on purpose, because pf_coordinator_v1.py's own
    MEDICAL_RETIREMENT_VA_DISPUTE edge-case check already treats
    discharge == "medical" as a real, expected value — remapping it would
    break that check. A router seeing "medical" will correctly return
    NEEDS_INPUT (a real, human-reviewable question) rather than silently
    misroute; that is the intended behavior, not a fallback failure.
  - The questionnaire's "need" options have no transportation or
    women-veterans choice at all — those two Divisions (both wired and
    working) are currently unreachable from the real intake flow. This
    bridge cannot fix that; it's a frontend content gap, not a data-mapping
    one. Flagged separately, not addressed here.
  - This bridge is Python calling Python within this repo. It does not
    change what pathfinder-worker (a Cloudflare Worker — cannot execute
    Python at all) does in production today. See the accompanying commit
    message / project memory for that separate, larger gap.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Type-safe input helpers -- code check 2026-12-16, C3 + C39.
# C3: only discharge/location had isinstance guards; a list rating, an int
# state or a dict inside `need` crashed the bridge (TypeError /
# AttributeError). C39 (Justin's ruling: retire INTAKE_DO_NOT_GUESS and fold
# its rules in here): a value that is not a non-empty string is treated as
# NOT ANSWERED -- never coerced, never guessed.
# ---------------------------------------------------------------------------


def _str(v: Any) -> Optional[str]:
    if not isinstance(v, str):
        return None
    t = v.strip()
    return t or None


def _str_list(v: Any) -> List[str]:
    if not isinstance(v, list):
        return []
    return [t for t in (_str(x) for x in v) if t]


_FOUNDING_LAW_SHA256 = "dc0fcb428e24948c5471798bf3c0b77cafade1c68e1aecb39aa13eef264f2f87"
_INTAKE_SCHEMA = "squad-bat.coordinator-intake.v1"

# ---------------------------------------------------------------------------
# discharge
# ---------------------------------------------------------------------------

_DISCHARGE_MAP: Dict[str, str] = {
    "honorable": "honorable",
    "general_uhc": "general",
    "oth": "other_than_honorable",
    # No clean equivalent in VALID_DISCHARGE. BCD is punitive (court-martial)
    # but, per the questionnaire's own description, "not zero" access —
    # functionally closest to other_than_honorable's "significantly limits,
    # not zero" framing. Documented approximation, not an exact match.
    "bcd": "other_than_honorable",
    "dishonorable": "dishonorable",
    # Administrative, non-punitive separation under 180 days — closer to
    # "general" than to any punitive category. Documented approximation.
    "entry_level": "general",
    # Code check 2026-12-16, C4: "medical" is a SEPARATION TYPE, not a
    # character of discharge. Every router rejected it and asked "What type
    # of discharge?" with no way to say "medically retired, Honorable". The
    # character is unknown from this answer -> "unknown" (honest note in
    # each router), and separation_type="medical" is sent alongside so the
    # coordinator's MEDICAL_RETIREMENT_VA_DISPUTE check still sees it.
    "medical": "unknown",
    "unknown": "unknown",
}


def _map_discharge(raw: Optional[str]) -> str:
    # Independent-audit finding (2026-09-07, round 5, high): `if not raw`
    # only guards the falsy case -- a non-string, non-falsy value (e.g. a
    # list or dict from a malformed/hostile payload) crashed the dict
    # lookup below with an uncaught TypeError (unhashable type). MST's
    # sibling INTAKE_DO_NOT_GUESS module already fixes this exact pattern
    # with an isinstance check; applied the same way here.
    if not isinstance(raw, str) or not raw:
        return "unknown"
    return _DISCHARGE_MAP.get(raw, "unknown")


# ---------------------------------------------------------------------------
# era — questionnaire sends a multi-select array; router wants one value.
# ---------------------------------------------------------------------------

# Priority order: most specific / most consequential first (post-9/11 and
# Gulf War unlock PACT Act framing elsewhere in the routing logic).
_ERA_PRIORITY = ["post_911", "gulf_war", "vietnam", "korea", "cold_war", "wwii"]

_ERA_MAP: Dict[str, str] = {
    "post_911": "post_9_11",  # fixes the underscore drift
    "gulf_war": "gulf_war",
    "vietnam": "vietnam",
    "korea": "korea",
    # Code check 2026-12-16, C18: this used to send "peacetime", which the
    # Toxic Exposure router rejects ("Invalid era 'peacetime'") -- a Cold War
    # veteran asking about toxic exposure got NEEDS_INPUT. Toxic accepts
    # "cold_war"; the VA Benefits router now accepts it too and treats it as
    # peacetime service for its own (pension) logic.
    "cold_war": "cold_war",
    # Fuzz test 2026-12-17, FZ8: the questionnaire offers "wwii", but it
    # was missing here, so a WWII-only answer became "unknown". Both
    # routers that read era (Toxic Exposure, VA Benefits) accept "wwii".
    "wwii": "wwii",
}


def _map_era(raw_list: Any) -> str:
    raw_list = _str_list(raw_list)
    for candidate in _ERA_PRIORITY:
        if candidate in raw_list:
            return _ERA_MAP[candidate]
    return "unknown"


def _era_includes_transitioning(raw_list: Any) -> bool:
    return "transitioning" in _str_list(raw_list)


# ---------------------------------------------------------------------------
# disability_rating — range bucket -> integer, conservative (lower) bound.
# Router logic gates on `rating >= N`; using the lower bound of the selected
# range guarantees we never claim a threshold the veteran might not clear.
# ---------------------------------------------------------------------------

_DISABILITY_RATING_MAP: Dict[str, Optional[int]] = {
    "none": 0,
    "pending": None,  # no current rating — genuinely unknown, not zero
    "0_20": 0,
    "30_60": 30,
    "70_90": 70,
    "100": 100,
    # Code check 2026-12-16, C10: TDIU used to map to 100. TDIU is PAID at
    # the 100% rate, but the veteran's schedular rating is lower (that is
    # what TDIU is for), so 100 overclaimed every threshold. The real rating
    # is unknown from this answer -> None, never a guess.
    "tdiu": None,
    "denied": 0,
}


def _map_disability_rating(raw: Any) -> Optional[int]:
    raw = _str(raw)
    if not raw:
        return None
    return _DISABILITY_RATING_MAP.get(raw)


# ---------------------------------------------------------------------------
# income — range bucket -> integer, conservative (upper) bound.
# Router logic gates on `income_monthly < 2000` (pension check); using the
# upper bound of the selected range guarantees we never claim the veteran is
# below a threshold they might actually be above.
# ---------------------------------------------------------------------------

_INCOME_MAP: Dict[str, Optional[int]] = {
    "none": 0,
    "under_500": 499,
    "500_1000": 1000,
    "1000_2000": 2000,
    "over_2000": 2001,  # only needs to clearly clear the one known `< 2000` gate
}


def _map_income(raw: Any) -> Optional[int]:
    raw = _str(raw)
    if not raw:
        return None
    return _INCOME_MAP.get(raw)


# ---------------------------------------------------------------------------
# va_history -> va_status (Medical & Disability router's own required field —
# missed on the first pass through this bridge; caught by actually running a
# real intake through the coordinator and seeing MEDICAL/CLAIMS come back
# NEEDS_INPUT for a missing field that has no matching questionnaire
# question under its own name at all).
# ---------------------------------------------------------------------------

_VA_HISTORY_MAP: Dict[str, str] = {
    "never": "not_enrolled",
    "contacted_only": "not_enrolled",  # contacted but never enrolled — still not enrolled
    "healthcare_only": "enrolled_no_rating",
    "claim_active": "enrolled_no_rating",  # filed, no confirmed rating yet
    "denied": "enrolled_no_rating",  # engaged with VA, no current rating
    # receiving_comp needs disability_rating to disambiguate has_rating vs
    # 100_percent_PT — handled in _map_va_status, not this static table.
}


def _map_va_status(va_history_raw: Any, disability_rating_raw: Any) -> Optional[str]:
    """Returns None when the veteran did not answer (or sent an unknown
    value). Code check 2026-12-16, C24: blank/unknown used to become
    "not_enrolled" -- a guess that sent every non-answer down the
    first-time-enrollment track. None means the field is left out and the
    Medical division asks (NEEDS_INPUT) instead of assuming.

    C10: "100" or "tdiu" used to become "100_percent_PT". The questionnaire
    never asks whether a rating is Permanent & Total ("100% (or Permanent &
    Total)" is one option), so P&T is never claimed from it; a 100% rating
    is "has_rating" with disability_rating 100."""
    va_history_raw = _str(va_history_raw)
    if va_history_raw == "receiving_comp":
        return "has_rating"
    if not va_history_raw:
        return None
    return _VA_HISTORY_MAP.get(va_history_raw)


# recent_denial -- found missing while auditing MedDisability_v0_1.py's Track
# 3 (Has Rating -- Increase / Appeals). va_history == "denied" correctly maps
# to va_status "enrolled_no_rating" above (a denied veteran doesn't have a
# confirmed rating -- that mapping is honest and stays as is), but Track 3 --
# and the critical "you have ONE YEAR from your decision letter" appeal-
# deadline warning inside it -- was gated on va_status alone, so it could
# only ever fire for someone who already has a rating. A previously-denied
# veteran got Track 2's "file an initial claim" guidance instead, with no
# appeal-deadline warning at all. recent_denial is a zero-ambiguity, exact
# match to the questionnaire's own va_history option ("denied") -- not an
# approximation like most of the mappings in this file.
def _is_recent_denial(va_history_raw: Any) -> bool:
    return _str(va_history_raw) == "denied"


# Code check 2026-12-16, C2: Toxic ("Enroll in VA health care first"),
# Women Veterans ("Enroll First") and Transportation (BTSSS travel pay) all
# read enrolled_va_healthcare, and the bridge never sent it, so ENROLLED
# veterans were told to enroll. Only the one answer that says so exactly
# ("Enrolled in VA healthcare -- no disability claim") sets it. Receiving
# compensation or having a claim does not prove health-care enrollment, so
# those stay False (not guessed True).
def _is_enrolled_va_healthcare(va_history_raw: Any) -> bool:
    return _str(va_history_raw) == "healthcare_only"


# Code check 2026-12-16, C20: Business reads service_connected_disability to
# offer SDVOSB (and Colorado CDVBE); the bridge never derived it, so a
# 70%-rated veteran was offered VOSB only. Any answer that states a current
# service-connected rating ("0% - 20%" is labeled "Service connection
# established") sets it; none/pending/denied/unanswered do not.
_SC_RATING_ANSWERS = {"0_20", "30_60", "70_90", "100", "tdiu"}


def _has_service_connected_disability(disability_rating_raw: Any) -> bool:
    return _str(disability_rating_raw) in _SC_RATING_ANSWERS


# ---------------------------------------------------------------------------
# housing_status
# ---------------------------------------------------------------------------

_HOUSING_STATUS_MAP: Dict[str, str] = {
    "unsheltered": "unhoused",
    "car": "unhoused",
    # No "sheltered homeless" bucket in VALID_HOUSING_STATUS; "unhoused" is
    # the closest available category for someone in emergency/transitional
    # shelter (matches the coordinator's own CHRONIC_HOMELESS edge case,
    # which treats "unhoused" as the housing-crisis bucket).
    "shelter": "unhoused",
    "couch": "unstable",
    "unstable_housed": "at_risk",  # "facing eviction or losing housing soon" — exact semantic match
    "stable": "stable",
}


def _map_housing_status(raw: Any) -> str:
    raw = _str(raw)
    if not raw:
        return "unknown"
    return _HOUSING_STATUS_MAP.get(raw, "unknown")


# ---------------------------------------------------------------------------
# need -> domains. "crisis" is a need option but not a routable Domain —
# it maps to the coordinator's separate crisis.flagged mechanism instead.
# ---------------------------------------------------------------------------

_NEED_TO_DOMAIN: Dict[str, str] = {
    "housing": "HOUSING",
    "medical": "MEDICAL",
    "claims": "CLAIMS",
    "benefits": "BENEFITS",
    "toxic_exposure": "TOXIC_EXPOSURE",
    "employment": "EMPLOYMENT",
    "business": "BUSINESS",
    "legal": "LEGAL",
}

# Known, documented gap (not fixable here — a frontend content gap, not a
# data-mapping one): the questionnaire's "need" question has no
# transportation or women-veterans option, so TRANSPORTATION and
# WOMEN_VETERANS — both wired, working Divisions — are currently
# unreachable from the real intake flow no matter what this bridge does.


def _map_needs_to_domains(raw_list: Any) -> List[str]:
    domains: List[str] = []
    for need in _str_list(raw_list):
        domain = _NEED_TO_DOMAIN.get(need)
        if domain and domain not in domains:
            domains.append(domain)
    return domains


def _needs_flag_crisis(raw_list: Any) -> bool:
    return "crisis" in _str_list(raw_list)


# Code check 2026-12-16, A4 (same fix as pathfinder-worker PR #29): the
# urgency answer "I need help tonight" is labeled "Immediate -- crisis level"
# in the questionnaire, but only need=crisis set the crisis flag. Crisis
# handling is additive (Law 3): the veteran's chosen domains still route.
def _urgency_flags_crisis(raw: Any) -> bool:
    return _str(raw) == "tonight"


def _unmapped_needs(raw_list: Any) -> List[str]:
    """Kintsugi (folded from intake_gate, C39): need values the bridge cannot
    route are reported, never silently dropped."""
    return [n for n in _str_list(raw_list) if n not in _NEED_TO_DOMAIN and n != "crisis"]


# ---------------------------------------------------------------------------
# need_branches -- VaBenefits_v0_1.py and BusinessOpportunity_v0_1.py each
# gate their own Tracks on a *sub*-need vocabulary (education/voc_rehab/
# employment/transition/home_loan/adaptive_housing/pension/life_insurance/
# survivor_benefits/burial for VA Benefits; certification/contracting/
# financing/surplus_access/mentorship/training/state_programs for Business)
# that this bridge never forwarded at all -- found while auditing
# va_benefits_router.py, which reads need_branches directly off the intake
# with no translation from anything the questionnaire actually sends.
#
# Confirmed directly: every one of VaBenefits' 6 Tracks gates on
# `"x" in profile.need_branches`, most with no other fallback, so with
# need_branches always [] on real intake, only the FALLBACK path ("VA
# Benefits Review -- contact a VSO") could ever fire, regardless of what a
# veteran actually needed -- GI Bill, home loan, pension, survivor benefits,
# burial. (Two sub-blocks already partially work via a separate fallback on
# disability_rating, which the bridge does forward: VR&E at rating>=10, SAH/
# SHA grants at rating>=50 -- those were never fully dead.)
#
# The questionnaire's own "need" vocabulary (housing/medical/claims/
# benefits/toxic_exposure/employment/business/legal/crisis) has exactly ONE
# value in common with VaBenefits' need_branches vocabulary: "employment"
# (questionnaire's own label: "Employment / Training -- Jobs, retraining,
# SkillBridge, transition assistance" -- matches Track 2 exactly). Forwarding
# that one real overlap, honestly, rather than guessing at the rest.
#
# None of BusinessOpportunity's need_branches vocabulary overlaps with the
# questionnaire's "business" option at all, so nothing can be honestly
# forwarded there -- but its Track 1 (SDVOSB/VOSB certification, the
# division's core value) runs unconditionally regardless of need_branches,
# so that division was never fully dead either.
#
# Known, documented gap (not fixable here -- a frontend content gap, not a
# data-mapping one, same as the transportation/women-veterans "need" gap
# above): the questionnaire has no way to express "I need help with my GI
# Bill specifically" vs. home loan vs. pension vs. life insurance vs. burial.
# VaBenefits' Tracks 1 (GI Bill/Yellow Ribbon path specifically, distinct
# from its already-working VR&E fallback), 3 (home loan path, distinct from
# its already-working SAH/SHA fallback), 4 (pension), and 6 (burial) remain
# unreachable from real intake until the questionnaire can express that
# level of detail.
_NEED_BRANCHES_OVERLAP: Dict[str, str] = {
    "employment": "employment",
}


def _map_need_branches(raw_list: Any) -> List[str]:
    branches: List[str] = []
    for need in _str_list(raw_list):
        branch = _NEED_BRANCHES_OVERLAP.get(need)
        if branch and branch not in branches:
            branches.append(branch)
    return branches


# ---------------------------------------------------------------------------
# is_survivor_or_dependent -- VaBenefits Track 5 (Survivor & Dependent
# Benefits: DIC, CHAMPVA, Survivors Pension, Ch.35 DEA, Fry Scholarship) has
# a real fallback (`"survivor_benefits" in need_branches or
# profile.is_survivor_or_dependent`), but the bridge never set that flag at
# all -- it was always the dataclass default (False). The questionnaire's
# own service_status option "surviving_family" already means exactly this;
# no translation ambiguity, unlike most of the approximations elsewhere in
# this file.
# ---------------------------------------------------------------------------


# Code check 2026-12-16, C1: a first-time veteran choosing "claims" got only
# health-care enrollment from Medical. "claims" from a veteran with no rating
# yet (never / contacted_only / healthcare_only) is exactly an initial
# claim. Denied veterans are left out on purpose: their appeal track runs on
# recent_denial instead. Rated veterans' claims route through Track 3.
def _wants_initial_claim(need_list: Any, va_history_raw: Any) -> bool:
    return ("claims" in _str_list(need_list)
            and _str(va_history_raw) in ("never", "contacted_only", "healthcare_only"))


def _is_survivor_or_dependent(service_status_raw: Any) -> bool:
    return _str(service_status_raw) == "surviving_family"


# ---------------------------------------------------------------------------
# urgency — set both the formal schema's uppercase constraints.urgency AND
# the coordinator's own separate, lowercase, unnamespaced `urgency` field
# (pf_coordinator_v1.py's MULTI_DOMAIN_CRISIS edge case checks
# i.get("urgency") == "high" directly — an inconsistency inside the
# coordinator itself, not introduced by this bridge). Both are set so
# either code path sees a consistent signal.
# ---------------------------------------------------------------------------

_URGENCY_TO_CONSTRAINT: Dict[str, str] = {
    "tonight": "IMMEDIATE",
    "days": "HIGH",
    "weeks": "STANDARD",
    "planning": "STANDARD",
}

_URGENCY_TO_FLAT: Dict[str, str] = {
    "tonight": "high",
    "days": "high",
    "weeks": "standard",
    "planning": "standard",
}


def _map_urgency_constraint(raw: Any) -> str:
    return _URGENCY_TO_CONSTRAINT.get(_str(raw) or "", "STANDARD")


def _map_urgency_flat(raw: Any) -> str:
    return _URGENCY_TO_FLAT.get(_str(raw) or "", "standard")


# ---------------------------------------------------------------------------
# location
# ---------------------------------------------------------------------------

_STATE_RE = re.compile(r"^[A-Za-z]{2}$")


def _normalize_state(raw: Any) -> str:
    raw = _str(raw)
    if not raw:
        return ""
    v = raw.upper()
    return v if _STATE_RE.match(v) else ""


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def build_coordinator_intake(
    questionnaire_intake: Dict[str, Any],
    case_id: str,
) -> Dict[str, Any]:
    """
    Translates a real wyerd-squad questionnaire `intake` object (the exact
    shape POSTed to pathfinder-worker's /process) into a valid
    squad-bat.coordinator-intake.v1 payload for pf_coordinator_v1.run_coordinator.

    case_id must already be an opaque, PII-free identifier — this function
    does not generate or validate one.
    """
    q = questionnaire_intake if isinstance(questionnaire_intake, dict) else {}

    era_list = q.get("era")
    need_list = q.get("need")
    # Independent-audit finding (2026-09-07, round 5, high): `or {}` only
    # guards the falsy case (None/""/missing) -- a non-dict truthy value
    # (a bare string, a list, an int) passed through untouched and crashed
    # the very next line's location.get(...) call with an uncaught
    # AttributeError. Matches the same isinstance-guard fix already applied
    # to this exact pattern in the sibling INTAKE_DO_NOT_GUESS module.
    location = q.get("location") if isinstance(q.get("location"), dict) else {}

    domains = _map_needs_to_domains(need_list)
    crisis_flagged = _needs_flag_crisis(need_list) or _urgency_flags_crisis(q.get("urgency"))

    # The coordinator's own schema requires domains to be non-empty
    # (minItems: 1). A veteran who only selected "crisis" still needs a
    # domain to route through — CRISIS is a valid Domain enum value in the
    # formal schema even though no Division currently registers for it, so
    # resolving it honestly surfaces a "gap" (no active Division for CRISIS)
    # rather than silently sending an empty, schema-invalid domains array.
    if not domains:
        domains = ["CRISIS" if crisis_flagged else "UNKNOWN"]

    state = _normalize_state(location.get("state"))
    county = _str(location.get("county")) or ""

    intake: Dict[str, Any] = {
        "schema": _INTAKE_SCHEMA,
        "case_id": case_id,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "founding_law_sha256": _FOUNDING_LAW_SHA256,
        "stage": "STABILIZE",
        "crisis": {
            "flagged": crisis_flagged,
            "type": "IMMEDIATE_SAFETY" if crisis_flagged else "NONE",
        },
        "domains": domains,
        "case_summary": "Questionnaire-derived case (see mapped fields below).",
        "constraints": {
            "urgency": _map_urgency_constraint(q.get("urgency")),
            "pilot_scope": "western-slope-co",
            **({"location": {"state": state, "county": county}} if state or county else {}),
        },
        # Flat fields the division routers actually read directly off the
        # intake dict (confirmed by reading each router's _build_profile).
        "discharge": _map_discharge(q.get("discharge")),
        "separation_type": "medical" if _str(q.get("discharge")) == "medical" else "",
        "era": _map_era(era_list),
        "is_transitioning": _era_includes_transitioning(era_list),
        "disability_rating": _map_disability_rating(q.get("disability_rating")),
        "housing_status": _map_housing_status(q.get("housing_status")),
        "income_monthly": _map_income(q.get("income")),
        "recent_denial": _is_recent_denial(q.get("va_history")),
        # C19: Toxic reads was_previously_denied (its "your denial may not be
        # final -- refile under the PACT Act" note); the bridge only sent
        # recent_denial / has_denied_claim. Same exact-match signal.
        "was_previously_denied": _is_recent_denial(q.get("va_history")),
        "enrolled_va_healthcare": _is_enrolled_va_healthcare(q.get("va_history")),
        "service_connected_disability": _has_service_connected_disability(q.get("disability_rating")),
        "service_status": _str(q.get("service_status")) or "not_sure",
        # Also set at the top level for the coordinator's own inline
        # confidence/edge-case checks, which read state/county/urgency
        # directly off the intake, not nested under constraints.
        "state": state,
        "county": county,
        "urgency": _map_urgency_flat(q.get("urgency")),
        # va_facility_issues -- pure passthrough, no mapping needed. Found
        # missing entirely (not even in this module's own "known limitations"
        # list) while auditing pf_coordinator_v1.py's edge cases: its
        # VA_FACILITY_OBSTRUCTION check and MODULES/LEGAL/src/legal_router.py
        # both read intake["va_facility_issues"] directly as a raw single-
        # select string and both already expect exactly the questionnaire's
        # own values ("no"/"complaints"/"obstruction"/"distrust") -- no
        # translation required, unlike every other field in this bridge.
        # Without this line, a veteran answering "my local VA is retaliating
        # against me" in the questionnaire could never trigger the coordinator's
        # own real, already-built VA_FACILITY_OBSTRUCTION edge case or Track 10
        # legal routing through the real intake flow -- the field just never
        # reached them.
        "va_facility_issues": _str(q.get("va_facility_issues")) or "",
        # need_branches / is_survivor_or_dependent -- see the module-level
        # comments above _map_need_branches and _is_survivor_or_dependent
        # for why these exist and exactly what they do and don't unlock.
        "need_branches": _map_need_branches(need_list)
        + (["initial_claim"] if _wants_initial_claim(need_list, q.get("va_history")) else []),
        "is_survivor_or_dependent": _is_survivor_or_dependent(q.get("service_status")),
        # Independent-audit finding (2026-09-06), round 2: this bridge never
        # set `legal_needs` at all (confirmed: zero references anywhere in
        # this file), so a veteran routed to LEGAL only ever got the generic
        # NVLSP/211 fallback -- none of Legal_v0_1.py's need-specific tracks
        # could fire from real intake. Several of those tracks also accept
        # an alternate, non-legal_needs trigger, but only `has_denied_claim`
        # (Track 2, VA appeals -- including the 1-year appeal-deadline note)
        # has a real signal this bridge can derive: reusing the same
        # va_history=="denied" signal that already drives `recent_denial`
        # above. `has_mst`/`civilian_issue` (Legal_v0_1.py's other
        # alternate triggers) and `legal_needs` itself have NO real signal
        # anywhere in the current wyerd-squad questionnaire -- no MST or
        # civilian-legal-issue question exists in tool/index.html's STEPS.
        # That's a frontend content gap (same shape as the already-
        # documented transportation/women-veterans gaps), not something
        # this bridge can honestly translate -- left undone rather than
        # invented.
        "has_denied_claim": _is_recent_denial(q.get("va_history")),
    }

    # C24: va_status is left OUT (not guessed) when the veteran did not
    # answer; the Medical division then asks instead of assuming.
    va_status = _map_va_status(q.get("va_history"), q.get("disability_rating"))
    if va_status:
        intake["va_status"] = va_status

    # Kintsugi: anything the bridge could not route is reported, not dropped.
    unmapped = _unmapped_needs(need_list)
    if unmapped:
        intake["bridge_unmapped_needs"] = unmapped

    return intake
