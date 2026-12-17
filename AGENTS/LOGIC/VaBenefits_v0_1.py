"""
VaBenefits_v0_1.py
SQUAD BAT — VA Benefits Division routing engine.
Covers non-medical, non-housing VA programs.

Tracks:
  1. Education & Training     — GI Bill, VR&E/Ch.31, VET TEC, Yellow Ribbon
  2. Employment & Transition  — TAP, SkillBridge, Job Centers, VA Work Study
  3. Home Loans & Adaptive    — VA Home Loan, SAH/SHA grants
  4. Financial & Pension      — VA Pension, VGLI (S-DVI closed 2022; VALife)
  5. Survivor & Dependent     — DIC, CHAMPVA, Fry Scholarship, Ch.35 DEA
  6. Burial & Memorial        — National Cemetery, burial allowance, headstone

Gate 1 (discharge) always runs first.
"""

from dataclasses import dataclass, field
from typing import List, Optional

# Code check 2026-12-16, C12: phone numbers come from MODULES/_shared/contacts.py only.
import os as _os_cc
import sys as _sys_cc
_CC_SHARED = _os_cc.path.normpath(_os_cc.path.join(_os_cc.path.dirname(__file__), '..', '..', 'MODULES', '_shared'))
if _CC_SHARED not in _sys_cc.path:
    _sys_cc.path.insert(0, _CC_SHARED)
import contacts as _cc  # type: ignore  # noqa: E402


@dataclass
class VaBenefitsProfile:
    # Discharge character — gate 1
    # "honorable" | "general" | "other_than_honorable" | "dishonorable" | "unknown"
    discharge: str

    # Service era — affects GI Bill chapter eligibility
    # "post_9_11" | "gulf_war" | "vietnam" | "korea" | "peacetime" | "unknown"
    era: str = "unknown"

    # What they need help with (multi-select)
    # "education" | "voc_rehab" | "employment" | "transition" |
    # "home_loan" | "adaptive_housing" | "pension" | "life_insurance" |
    # "survivor_benefits" | "burial"
    need_branches: List[str] = field(default_factory=list)

    # Currently separating from active duty
    is_transitioning: bool = False

    # Service-connected disability rating (0–100 or None)
    disability_rating: Optional[int] = None

    # Wartime service (required for VA Pension)
    wartime_service: bool = False

    # Monthly income (for pension eligibility check)
    income_monthly: Optional[int] = None

    # Has dependents
    has_dependents: bool = False

    # Is a surviving spouse or dependent (for DIC, CHAMPVA, Fry)
    is_survivor_or_dependent: bool = False

    # Months since separation (affects VGLI window — apply within 1 year and 120 days;
    # code check 2026-12-16 B1, va.gov VGLI page)
    months_since_separation: Optional[int] = None

    # Location
    state: str = ""
    county: str = ""


# ── Qualification gate ────────────────────────────────────────────────────────

def check_qualification(discharge: str) -> dict:
    """Same gate pattern as MedDisability — discharge determines access level."""
    d = (discharge or "").lower().strip()

    if d == "dishonorable":
        return {
            "status": "BLOCKED",
            "notes": (
                "Dishonorable discharge bars access to most VA benefits including education, "
                "home loans, pension, and burial benefits. "
                "Discharge upgrade through DRB or BCMR/BCNR is the required first step. "
                "Free help: National Veterans Legal Services Program (nvlsp.org)."
            ),
        }
    if d == "other_than_honorable":
        return {
            "status": "LIMITED",
            "notes": (
                "OTH discharge limits access to many VA benefits. "
                "The GI Bill normally needs an honorable discharge. For home loan, pension and "
                "most other benefits, VA decides case by case for OTH (a character of discharge review). "
                "Some programs remain accessible — VR&E may be available with SC disability. "
                "Discharge upgrade worth pursuing in parallel (DRB within 15 yrs, BCMR any time)."
            ),
        }
    if d in ("unknown", ""):
        # Code check 2026-12-16, C9: unknown used to get "does not bar access".
        return {
            "status": "QUALIFIED",
            "notes": (
                "Your discharge type was not given, so Pathfinder cannot say what it opens or limits. "
                "It is on your DD-214 (block 24). A VSO can confirm which benefits apply."
            ),
        }
    return {
        "status": "QUALIFIED",
        "notes": (
            "Honorable discharge does not bar access. Eligibility determined by program-specific criteria."
            if d != "general"
            else ("A General discharge opens most VA benefits. The GI Bill is the main exception: it "
                  "normally needs an honorable discharge (code check 2026-12-16 B5, 38 CFR 21.9520). Ask your VSO.")
        ),
    }


# ── Main router ───────────────────────────────────────────────────────────────

def route_va_benefits(profile: VaBenefitsProfile) -> dict:
    result = {
        "primary_path": None,
        "secondary_options": [],
        "flags": [],
        "next_action": None,
        "key_forms": [],
        "notes": [],
        "qualification": None,
    }

    # ── GATE 1: DISCHARGE ─────────────────────────────────────────────────────
    qual = check_qualification(profile.discharge)
    result["qualification"] = qual

    if qual["status"] == "BLOCKED":
        result["primary_path"] = "Discharge Upgrade Required — most VA benefits inaccessible"
        result["secondary_options"] = [
            "Discharge Review Board (DRB) — within 15 years of discharge",
            "Board for Correction of Military/Naval Records (BCMR/BCNR) — any time",
            "National Veterans Legal Services Program (NVLSP) — nvlsp.org",
        ]
        result["flags"].append("dishonorable_hard_block")
        # Code check 2026-12-16, C9 (Justin's ruling): honest "most VA
        # benefits barred" stays; routing continues to non-VA help instead
        # of "before any other step".
        result["secondary_options"].append(
            "State veterans programs and nonprofits (listed below) -- some do not depend on "
            "VA discharge status; ask each one directly"
        )
        result["next_action"] = (
            "Contact NVLSP or a veterans law clinic to start a discharge upgrade. "
            "While it runs, contact the state and nonprofit resources listed -- you do not have to wait."
        )
        result["notes"].append(qual["notes"])
        return result

    if qual["status"] == "LIMITED":
        result["flags"].append("oth_limited_eligibility")
        result["notes"].append(qual["notes"])
        result["secondary_options"].append(
            "Discharge Upgrade (DRB or BCMR) — pursue in parallel to restore full access"
        )

    rating = profile.disability_rating or 0

    # ── TRACK 1: EDUCATION & TRAINING ─────────────────────────────────────────
    if "education" in profile.need_branches or "voc_rehab" in profile.need_branches:

        # VR&E (Chapter 31) check FIRST — often more valuable than GI Bill
        if "voc_rehab" in profile.need_branches or (rating >= 10):
            result["secondary_options"].append(
                "VR&E / Chapter 31 — Veteran Readiness & Employment: "
                "pays tuition + monthly housing allowance + books, no GI Bill entitlement used. "
                "Available at 10%+ SC rating with employment barrier."
            )
            result["key_forms"].append("VA Form 28-1900 (VR&E Application)")
            result["flags"].append("vre_candidate")
            result["notes"].append(
                "VR&E (Ch.31) is often overlooked and more valuable than GI Bill for rated veterans — "
                "it pays full costs and does not draw down your 36-month GI Bill entitlement. "
                "Ask your VSO to compare both before choosing."
            )

        # GI Bill routing by era
        if "education" in profile.need_branches:
            era = (profile.era or "").lower()
            if era == "post_9_11" or era == "unknown":
                result["primary_path"] = "Post-9/11 GI Bill (Chapter 33) — tuition + housing allowance + books"
                result["secondary_options"].insert(0,
                    "Yellow Ribbon Program — if attending private school or out-of-state public; "
                    "fills gap above GI Bill cap at participating schools"
                )
                result["key_forms"].append("VA Form 22-1990 (Education Benefits Application)")
                result["flags"].append("ch33_candidate")
                result["next_action"] = (
                    "Apply at va.gov/education/apply-for-education-benefits. "
                    "Check if your school participates in Yellow Ribbon if costs exceed GI Bill cap. "
                    "Compare with VR&E if you have a SC rating — may be the better choice."
                )
            else:
                result["primary_path"] = "Montgomery GI Bill (Chapter 30) — check entitlement remaining"
                result["key_forms"].append("VA Form 22-1990 (Education Benefits Application)")
                result["flags"].append("ch30_candidate")
                result["next_action"] = (
                    "Apply at va.gov/education/apply-for-education-benefits. "
                    "If you served post-9/11 even briefly, check Ch.33 eligibility — it may be available."
                )
            # Code check 2026-12-16, B5: both GI Bills normally need an honorable
            # discharge (38 CFR 21.9520; va.gov Montgomery page). General qualifies
            # for Post-9/11 mainly via the 30-day service-connected-disability route.
            if (profile.discharge or "").lower() in ("general", "other_than_honorable"):
                result["flags"].append("gi_bill_discharge_check")
                result["notes"].append(
                    "The GI Bill normally needs an honorable discharge. With a General discharge, "
                    "Post-9/11 is possible mainly if you served 30+ continuous days after Sept 10, 2001 "
                    "and were discharged for a service-connected disability. VA decides; ask before you "
                    "enroll. VR&E (if you have a rating) and a discharge upgrade are other paths."
                )

            result["secondary_options"].append(
                "VET TEC — tech-focused training (coding, data, IT, cybersecurity). "
                "Uses GI Bill entitlement but high-paying field outcomes. "
                "Program list at va.gov/education/about-gi-bill-benefits/how-to-use-benefits/vettec-high-tech-program"
            )

        # Survivors / dependents education
        if profile.is_survivor_or_dependent:
            result["secondary_options"].append(
                "Chapter 35 DEA (Dependents' Educational Assistance) — for dependents of 100% rated or deceased vets"
            )
            result["secondary_options"].append(
                "Fry Scholarship — for children/spouses of service members who died in the line of duty"
            )
            result["flags"].append("dependent_education_programs")

    # ── TRACK 2: EMPLOYMENT & TRANSITION ──────────────────────────────────────
    if "employment" in profile.need_branches or "transition" in profile.need_branches:

        if profile.is_transitioning:
            result["primary_path"] = result["primary_path"] or "TAP (Transition Assistance Program) + SkillBridge"
            result["secondary_options"].append(
                "SkillBridge — work with a civilian employer for up to 180 days before separation, "
                "while still receiving military pay and benefits"
            )
            result["secondary_options"].append(
                "TAP (Transition Assistance Program) — mandatory pre-separation program; "
                "use it, don't skip the optional sessions"
            )
            result["flags"].append("transitioning_service_member")
            result["next_action"] = result["next_action"] or (
                "Connect with your installation's TAP office immediately. "
                "Apply for SkillBridge at skillbridge.osd.mil — many programs are remote."
            )
        else:
            result["primary_path"] = result["primary_path"] or "American Job Center — priority service for veterans"
            result["secondary_options"].append(
                "American Job Centers (careeronestop.org/veterans) — "
                "free job search, training funds, resume help; veterans receive priority service"
            )
            result["secondary_options"].append(
                "DOL VETS programs — Homeless Veterans' Reintegration Program (HVRP), "
                "Transition Employment Assistance for Military (TEAM)"
            )
            result["secondary_options"].append(
                "VA Work Study — paid work at VA facilities while in school on GI Bill"
            )
            result["flags"].append("employment_track")
            result["next_action"] = result["next_action"] or (
                "Find your nearest American Job Center at careeronestop.org and ask specifically "
                "for the veterans employment representative (LVER or DVOP)."
            )
            result["notes"].append(
                "Ask specifically for the LVER (Local Veterans Employment Representative) or "
                "DVOP (Disabled Veterans Outreach Program specialist) at your Job Center — "
                "they have access to resources the general staff do not."
            )

    # ── TRACK 3: HOME LOANS & ADAPTIVE HOUSING ────────────────────────────────
    if "home_loan" in profile.need_branches or "adaptive_housing" in profile.need_branches:

        if "home_loan" in profile.need_branches:
            result["primary_path"] = result["primary_path"] or "VA Home Loan Guarantee — 0% down, no PMI"
            result["secondary_options"].append(
                "VA Home Loan — no down payment, no private mortgage insurance, "
                "competitive rates, reusable benefit (can use multiple times)"
            )
            result["key_forms"].append("VA Form 26-1880 (Certificate of Eligibility)")
            result["flags"].append("home_loan_candidate")
            result["next_action"] = result["next_action"] or (
                "Request your Certificate of Eligibility (COE) at va.gov/housing-assistance/home-loans "
                "or through any VA-approved lender. The lender can often pull it directly."
            )
            result["notes"].append(
                "The VA Home Loan benefit is reusable — most vets don't know this. "
                "If you had a VA loan before, you may have remaining or restored entitlement."
            )

        # Independent-audit finding (2026-09-06, round 4, low): this used to be
        # rating >= 50, while Housing_v0_1.py's identical SAH/SHA mention uses
        # rating >= 30 -- the same veteran got flagged as a candidate through
        # one division router but not the other for the exact same program.
        # Aligned to Housing_v0_1.py's threshold (the more inclusive of the
        # two); this is a "candidate/mention" heuristic in both files, not a
        # hard eligibility gate, so under-mentioning is the worse failure mode.
        if "adaptive_housing" in profile.need_branches or rating >= 30:
            result["secondary_options"].append(
                "SAH Grant (Specially Adapted Housing) — up to $133,042 (FY 2027; changes yearly) to build or modify a home "
                "for veterans with severe service-connected disability"
            )
            result["secondary_options"].append(
                "SHA Grant (Special Home Adaptation) — up to $26,654 (FY 2027; changes yearly) for less severe adaptation needs"
            )
            result["key_forms"].append("VA Form 26-4555 (Adaptive Housing Grant Application)")
            result["flags"].append("adaptive_housing_candidate")

    # ── TRACK 4: FINANCIAL & PENSION ──────────────────────────────────────────
    if "pension" in profile.need_branches or "life_insurance" in profile.need_branches:

        # VA Pension — non-SC, low income, wartime service
        if "pension" in profile.need_branches:
            if profile.wartime_service and (profile.income_monthly is None or profile.income_monthly < 2000):
                result["primary_path"] = result["primary_path"] or "VA Pension — non-service-connected, wartime, low income"
                result["key_forms"].append("VA Form 21P-527EZ (VA Pension Application)")
                result["flags"].append("pension_candidate")
                result["next_action"] = result["next_action"] or (
                    "Apply at va.gov/pension/apply-for-veteran-pension or visit your VA Regional Office. "
                    "Contact a VSO first — pension claims are complex and VSOs are free."
                )
                result["notes"].append(
                    "VA Pension is based on financial need, NOT service-connected disability. "
                    "Wartime service required (does not mean combat — defined by service dates). "
                    "Aid & Attendance supplement available if you need help with daily activities."
                )
            else:
                result["secondary_options"].append(
                    "VA Pension — worth checking eligibility even if income seems above threshold; "
                    "unreimbursed medical expenses can reduce countable income significantly"
                )
                result["flags"].append("pension_check_recommended")

        # Life insurance
        if "life_insurance" in profile.need_branches:
            months = profile.months_since_separation
            # Code check 2026-12-16, B1 + B4 (va.gov, read 2026-12-16): apply for
            # VGLI within 1 year and 120 days of leaving; no health review within
            # 240 days. S-DVI stopped taking new applications after Dec 31, 2022
            # (VALife replaced it). Whole months can't place the 1y+120d edge
            # exactly, so months 15-16 say "check the exact date" instead of
            # claiming open or closed (data-translation corollary).
            sdvi_note = (
                "S-DVI no longer takes new applications (closed after December 31, 2022); "
                "VA Life Insurance (VALife) replaced it. Ask VA whether VALife fits you."
            )
            if months is not None and months <= 14:
                result["primary_path"] = result["primary_path"] or "VGLI — Veterans Group Life Insurance (apply NOW — 1 year and 120 days from separation)"
                result["flags"].append("vgli_window_open")
                result["notes"].append(
                    "Apply for VGLI within 1 year and 120 days of leaving the military. "
                    "Within 240 days there is no health review. "
                    "Do not miss this window — it closes permanently."
                )
                result["key_forms"].append("VGLI Application — online at benefits.va.gov/insurance/vgli.asp")
            elif months is not None and months <= 16:
                result["primary_path"] = result["primary_path"] or "VGLI — check your exact separation date today"
                result["flags"].append("vgli_window_edge")
                result["notes"].append(
                    "The VGLI window is 1 year and 120 days from your separation date, so yours "
                    "may still be open for a few more days or may have just closed. "
                    "Check the date on your DD-214 and contact VA today."
                )
                result["key_forms"].append("VGLI Application — online at benefits.va.gov/insurance/vgli.asp")
            elif months is not None:  # more than 16 months
                result["secondary_options"].append(
                    "VGLI window has passed (1 year and 120 days from separation). " + sdvi_note
                )
                result["flags"].append("vgli_window_closed")
            else:
                result["secondary_options"].append(
                    "VGLI (Veterans Group Life Insurance) — apply within 1 year and 120 days of separation "
                    "(no health review within 240 days). " + sdvi_note
                )

    # ── TRACK 5: SURVIVOR & DEPENDENT BENEFITS ────────────────────────────────
    if "survivor_benefits" in profile.need_branches or profile.is_survivor_or_dependent:
        result["primary_path"] = result["primary_path"] or "Survivor & Dependent Benefits Review"
        result["secondary_options"].extend([
            "DIC (Dependency and Indemnity Compensation) — monthly payment to surviving spouse/children "
            "if veteran died from SC condition or was 100% P&T for 10+ years before death",
            "CHAMPVA — health insurance for dependents of 100% rated or deceased veterans; "
            "covers 75% of costs after deductible",
            "Survivors Pension — for surviving spouses of wartime veterans with limited income",
            "Chapter 35 DEA — education benefits for dependents",
            "Fry Scholarship — for children/spouses of members who died in line of duty",
        ])
        result["key_forms"].extend([
            "VA Form 21P-534EZ (Survivors Pension / DIC)",
            "VA Form 10-10d (CHAMPVA Application)",
        ])
        result["flags"].append("survivor_dependent_track")
        result["next_action"] = result["next_action"] or (
            "Contact your nearest VA Regional Office or a VSO immediately. "
            "DIC has no time limit but Survivors Pension income thresholds change annually — file promptly."
        )

    # ── TRACK 6: BURIAL & MEMORIAL ────────────────────────────────────────────
    if "burial" in profile.need_branches:
        result["primary_path"] = result["primary_path"] or "National Cemetery Burial Eligibility"
        result["secondary_options"].extend([
            "National Cemetery burial — veteran and eligible dependents; no cost for burial in national cemetery",
            "Presidential Memorial Certificate — formal recognition, apply at va.gov",
            # Code check 2026-12-16, B9 (va.gov, read 2026-12-16): amounts for deaths on/after Oct 1, 2026.
            "Burial allowance — service-connected death (on/after Sept 11, 2001): up to $2,000. "
            "Non-service-connected: up to $1,032 burial + $1,032 plot (deaths on/after Oct 1, 2026; "
            "amounts change every October)",
            "Headstone or marker — government-furnished, any cemetery; apply at va.gov/burials-memorials",
            "Pre-need eligibility determination — establish eligibility before it's needed; "
            "spares family the process at worst moment",
        ])
        result["key_forms"].extend([
            "VA Form 40-10007 (Pre-need Eligibility)",
            "VA Form 21P-530EZ (Burial Benefits Application)",
        ])
        result["flags"].append("burial_track")
        result["next_action"] = result["next_action"] or (
            f"Call the National Cemetery Scheduling Office: {_cc.NATIONAL_CEMETERY_SCHEDULING}. "
            "For burial allowance, file within 2 years of burial. "
            "Pre-need determination can be done now at va.gov/burials-memorials."
        )
        result["notes"].append(
            # Code check 2026-12-16, B10 (va.gov): the rule is "didn't receive a dishonorable discharge".
            "National cemetery burial needs a discharge that was not dishonorable. "
            "With OTH or Bad Conduct, VA decides case by case: ask for a pre-need determination."
        )

    # ── FALLBACK ──────────────────────────────────────────────────────────────
    if not result["primary_path"]:
        result["primary_path"] = "VA Benefits Review — contact a VSO for full eligibility check"
        result["next_action"] = (
            f"Call {_cc.VA_MAIN_LINE} or visit va.gov to connect with your VA Regional Office. "
            "A VSO (DAV, VFW, American Legion) reviews your full picture at no cost."
        )

    return result
