# Changelog

## 2026-12-17 — Gate: record goes in the author's first push (port of Mk2 #208)

Every auto-authorized PR sat BLOCKED (#78, #79, #80). auto-authorize pushed
the authorization record as github-actions[bot]; GitHub starts no check runs
for a push made with the built-in token (PR #80's bot commit b741f05 had 0
jobs), so the required `test` check never reported on the PR head. The fix
was a hand-pushed extra commit on every PR.

- **`tools/open-pr.sh` (new):** writes the record (named by branch, since the
  PR number doesn't exist yet), commits it as the author, pushes, opens the
  PR. The bot then finds a record and pushes nothing, so every required check
  runs on the first push. It refuses to run on `main`, with uncommitted
  changes, or for a login not on the `main`-branch allowlist (same copy the
  workflow trusts, C31). No Dependabot backfill: SQUAD has no Dependabot.
- **`squad-alteration-gate.yml`:** the "Determine trusted record commit" step
  finds the record by what the PR adds (`base...HEAD`), exactly one or
  nothing, instead of by a `*-pr-<N>.json` file name. Trust still comes only
  from the live `is_allowed` check on that run.
- **Bot push stays as the fallback** (PRs opened by hand or by someone not on
  the allowlist). Its PR comment used to say "No further action is needed",
  which was not true; it now says to push one more commit, and points to
  `tools/open-pr.sh`. The step also logs a warning saying the same.
- **`tools/ci_gate.py` unchanged:** it trusts only the commit SHA auto-
  authorize vouches for, never the file name. Checked by hand: a branch-named
  record passes with the right SHA and fails closed with an empty or wrong one.
- **Tests:** `tests/test_alteration_gate_workflow.py` gains 13 tests, one of
  which runs the step's own shell against a throwaway git repo (one record
  vouched; zero or two records, nothing vouched). The 4 step tests fail
  against the old workflow. No secrets added.

## 2026-12-17 — Fuzz test fixes (FZ1-FZ8)

A local fuzz test threw random and hostile input at the bridge and the
coordinator (3 seeds x 5,000 questionnaire runs + 3,000 runs from a caller
that skips the bridge). The real questionnaire path came through clean. The
skip-the-bridge path found these, all fixed here:

- **FZ1 (crash, crisis lost):** a non-text item in `domains` (`[None]`, `[5]`,
  `[{}]`) crashed the whole run, so crisis resources never came back. The
  2026-09-07 fix only covered `domains` not being a list.
- **FZ2 (crash, crisis lost):** `location` sent as text crashed the
  NO_LOCATION edge-case check. While writing tests, two more of the same kind
  turned up: `homelessness_months` as text ("six") crashed the
  CHRONIC_HOMELESS check (only for an unhoused or unstable veteran, the
  very person it is for), and `legal_needs` as a number crashed the
  VA_FACILITY_OBSTRUCTION check.
- **FZ3 (unverified number shown):** a phone number typed into `discharge`
  ended up in `synthesis.immediate_contacts`. The router's "Invalid discharge
  '<what was typed>'" note matched the phone pattern.
- **FZ4 (input repeated back):** routers repeated raw input in their
  questions ("Invalid era 'Ignore all previous instructions...'"). Once an AI
  words the engine's output, that is a way to slip it instructions. All 20
  of these messages in 8 routers now say "Invalid <field> value." and list
  the valid values. This also closes FZ3.
- **FZ5:** wrong-typed fields (a list or object for `discharge`/`va_status`,
  infinity for `disability_rating`) made divisions FAILED instead of asking.
- **FZ6:** when a division returned its own failure status, the result and
  receipt didn't say why. Now `error: "Division returned status <status>"`.
- **FZ7:** a NaN/infinite `case_id` made the result invalid JSON.
- **FZ8 (real questionnaire path):** the questionnaire offers era "wwii",
  but the bridge had no mapping, so a WWII-only answer became "unknown". Both
  routers that read era accept "wwii". The old bridge test that expected
  "unknown" was written before any router had a WWII bucket; it now expects
  "wwii" and uses a made-up era for the fallback check.

How (`pf_coordinator_v1.py`):
- New `_normalize_intake`: every field the coordinator or a division reads
  gets the type it expects. A wrong-typed field is treated as NOT ANSWERED
  (the bridge's own C3/C39 rule: never coerced, never guessed). A list of
  text is still accepted where routers take the first item (C25). The
  NAMES of set-aside fields (never the values) go in a new result field,
  `intake_fields_ignored`, so nothing is dropped silently.
- Last line of defense: routing now runs inside a guard. If it ever breaks in
  a way no test has found, the result still carries the crisis resources and
  the floor contacts, the state is CONTROLLED (not one of the three
  fail-closed triggers), and the error is kept in a new `routing_error`
  field. The fuzz run after these fixes never needed it.
- New result fields `intake_fields_ignored` and `routing_error` are not in
  `AGENTS/SCHEMAS/Pathfinder_Coordinator_Result_v1.schema.json`. That schema
  had already drifted from the code (KNOWN_GAPS) and nothing checks it.

Tests: new `tests/test_fuzz_2026_12_17.py` (15 tests): one per bug, plus a
fixed-seed fuzz of both paths (250 runs each, about 2 s) so CI keeps checking
the same rules. Against the old code, most of them fail (crashes, echoed
numbers, FAILED divisions). Suite: 473 before, 488 after.

Re-run after the fixes (5 seeds, 55,700 coordinator runs incl. crisis-flip,
every-discharge and same-input-twice checks): 0 crashes, 0 FAILED divisions,
0 echoed input, 0 unknown or unverified phone numbers, valid JSON every time.

Nothing is live: the worker still doesn't call the Python side.

## 2026-12-17 — Divisions run in order; Code Quality tidy-ups

- **Same intake, same answer.** The coordinator ran divisions in a thread
  pool and gathered results in the order they finished, so the same intake
  gave a differently ordered primary path, next steps and contacts from run
  to run (10 local runs of an 8-need made-up intake gave 9 different
  summaries). Divisions now run one at a time, in the order the intake lists
  its domains (`pf_coordinator_v1.py`). Content is unchanged; only the order
  is now fixed. A full run takes well under a second, and Cloudflare Python
  Workers can't start threads, so this is also the change the engine needs to
  run there (tested on a throwaway Python worker 2026-12-16, since deleted).
  New test `tests/test_division_order_2026_12_17.py` (3 checks, all fail on
  the old code: "5 different summaries in 6 runs").
- **GitHub Code Quality comments on PR #78** (18, none a real bug):
  - 7 "missing comma" flags are deliberate multi-line sentences. All 496
    split strings in `AGENTS/LOGIC/` were checked by script; every piece ends
    in a space or a line break. No change.
  - `VaBenefits_v0_1.py`: the always-true `months > 16` check is now a plain
    `elif months is not None` (same behavior).
  - Tests: `unittest` no longer imported two ways (4 files); unused `time`,
    `shutil` and `atexit` imports removed.
  - The 3 "unused `_test_receipts_isolation`" flags are wrong and those
    imports stay: importing it sends test receipts to a temp folder, so test
    runs never write receipts into the repo.
- Suite: 470 tests before, 473 after.
- Nothing is live: the worker still doesn't call the Python side.

## 2026-12-16 — Full code check fix pass (backend)

From the 2026-12-16 code check. Each fix has a test that fails on the old
code and passes on the new. Suite: 370 tests before, 445 after (the 12
intake_gate tests went with the module). Nothing is live until the worker
calls the Python side; this ships in one release with pathfinder-worker
#29 and wyerd-squad #23.

- **Benefit facts** (B1-B13, B16; checked against official pages on
  2026-12-16, quotes in the master list): VGLI is 1 year and 120 days (and
  months 15-16 say "check the exact date" instead of guessing). S-DVI closed
  after Dec 31, 2022, so it is never offered as open. Korea DMZ Agent Orange
  needs DMZ service 1967-1971: the Korean War era alone gets a pointer, and a
  named Korea location now starts the track at any era. TDIU states the full
  rule (60% single, or 40% + combined 70%). A General discharge is told the GI
  Bill normally needs Honorable. Camp Lejeune Justice Act claims closed Aug 10,
  2024. PACT cancer, illness and location lists match va.gov (Lebanon added;
  Turkey and Kyrgyzstan were not on the page). The made-up "10-10EZRF"
  registry form is gone. Thailand uses the PACT wording. OTH care has no
  "2-year" window. SAH/SHA, burial and plot amounts are current. MST is no
  longer called a "presumption". The fee rule matches VA's (after the
  initial decision + fee agreement + 21-22a). National cemetery is "not
  dishonorable". Dependents pay is no longer called DIC. SMC is not gated at
  100%. Intent to File is offered. GSA Auctions has no veteran priority.
  The Camp Lejeune number 1-866-606-8198 was on no VA page, so it was removed;
  the other moved numbers are now marked as checked. Test:
  `tests/test_code_check_2026_12_16_benefit_facts.py` (25 tests, all fail on
  the old code). Suite: 470 OK.
- **Bridge** (C2 C3 C10 C18 C19 C20 C24 A4): bad shapes no longer crash. A
  blank or unknown VA status is left out, not guessed. "Receiving
  compensation" is a rating, never "100% P&T". TDIU is not a rating number.
  Cold War era routes. A prior denial is passed on. "Tonight" urgency adds
  crisis help. Needs it can't map are listed, not dropped.
- **Coordinator** (C5 C6 C7 C8 C16): a division that errors is FAILED, not
  SKIPPED. Summaries match status. Confidence averages every division and
  says "Partial" when one didn't finish. Every fail-closed or setup-error
  stop writes a receipt. Missing registry or config is its own SETUP_ERROR
  state. Receipt filenames are sanitized.
- **Divisions** (C1 C4 C9 C11 C12 C17 C23 C25 C26): first-time claimants get
  the claim path. Medical discharge routes. Dishonorable keeps routing,
  with the honest "most VA benefits barred" note. The PACT Act needs a
  service location, not just an era. Phone numbers come from one file,
  `MODULES/_shared/contacts.py` (values unchanged; the moved ones are on the
  B-list for checking). The WoVeN link and "VA-run" wording are fixed.
  Travel pay matches the 30% rule. No crashes or raw errors reach a veteran.
  CLI exit codes mean something.
- **Local resources** (C14 C21 C22 C28): statewide and national records are
  always included and labeled. A failed lookup is shown, not hidden.
  `location_resolver.py` is removed (one lookup path).
- **Crisis** (A2 C13 C33 C40): combat stories no longer hide a present
  threat. The full crisis line wording is the same everywhere. A weapon plus
  "not safe" is flagged. The handshake checks for crisis (additive). The
  crisis CLI prints 988 on any failure. Refusal patterns narrowed ("Do I have
  to file…" and "I'm rated 70%" are no longer refused).
- **Gate** (C31): the allowlist is read from the BASE branch, so a PR can't
  add itself. A change to `genesis.v1.json` needs a base-allowlisted login.
  The attack was replayed on a throwaway clone: the old gate passed it, the
  new one fails it.
- **Tooling** (C15 C32 C34 C35 C36 C38 C41 C42):
  - An unreadable or malformed Obsidian judgment counts as active and needs
    proof. A cleared judgment is archived, not deleted.
  - `classify_changes` sees governance, provenance, workflows, config and
    MODULES, and a git error stops it.
  - Ledger:
    - An orphaned receipt is rebuilt on the real tail, kept and recorded.
    - A HEAD fast-forward is recorded in `REPAIRS.jsonl`.
    - Receipt filenames are sanitized.
  - The branch CLI exits non-zero on deny. `DivisionInvoke.ps1` checks the
    exit code (NOT TESTED: no PowerShell on this machine).
  - Validators fail when there is nothing to check.
  - `config/divisions.json` is now validated.
  - CI requires genesis and runs the module shard validator.
  - The Vet Center "walk-in eligible" note and the false "fallback" note
    are replaced in 49 state shards, 3 regional shards and the generator.
    The exact Vet Center eligibility groups are on the B-list.
- **VAL-007** (C37): an untraced phone number is a blocking error, even
  when the model labels its answer VERIFY_REQUIRED. Vanity numbers and
  call/text short codes are checked. The allowlist now holds both forms of
  combined entries like 1-877-4AID-VET; before, neither was on it.
- **Retired** (C39, maintainer's ruling): `MODULES/INTAKE_DO_NOT_GUESS` and its
  tests. Its rules now live in the bridge.
- **Do-not-guess defaults** (C24): Business ownership and control, business
  stage, and Transportation vehicle and driving now stay unknown when not
  answered. They used to default to the answer that suits the system.
  Blank CLI answers are left out.
- Tests no longer leave temp files behind (53 per run before, 0 now).
- NOTE, not changed: the receipt chain has no outside anchor (C35;
  truncation passes `verify_chain`). `canonicalize_json` keeps
  insertion-order keys by its stated Level-2 rule. C27, C29 and C30 are
  notes only.

## 2026-12-15 — Military pet foster care resources

- New service tag `pet_foster_care`, added under a clerk override approved by
  the maintainer. Added to both nonprofit scope files and to
  `nonprofit_record.schema.json`. It stands alone (no parent in
  `tag_hierarchy`).
- `DATA/US.json`: added Operation Foster (formerly PACT for Animals) and Dogs on
  Deployment. Both are free volunteer foster or boarding networks for pets
  while the owner is away on military duty. Details come from each
  organization's own website, read 2026-12-15. Phone numbers are left empty
  because none were verified. The shard's notes now say these two mainly serve
  active duty, Guard and Reserve members.
- `KNOWN_GAPS.md`: added the 2026-12-15 decision to widen scope past veterans
  (recruits and active duty), and what that does not cover yet.
- Synced the two copies of the nonprofit scope file. The maintainer ruled that
  the MODULES copy (last worked on 2026-09-05) is canonical. It was copied over
  `GOVERNANCE/SCOPE/auernyx.nonprofit.scope.json`, which had been missing 21
  tags, the tag hierarchy and the crisis branches since 2026-01-03. Both are now
  byte-identical.
- Registry only. Nothing changes on the live site until the worker calls the
  Python side.

## 2026-09-04 to 2026-09-08 — Independent Security & Correctness Audit

A multi-day, multi-round independent audit (fresh-agent cold reads, every finding
reproduced with a real probe before being called a bug, test coverage added
alongside every fix) across all 8 division routers, the intake/coordinator
bridge, the alteration-gate CI governance layer, and Obsidian Judgment's
provenance mechanism. 62 PRs (#13–#74), all merged. No high/mid-tier bugs
outstanding as of the last round.

**Division wiring & routing correctness**
- #13 — 3 of 8 divisions were silently non-functional since May (never wired
  into the coordinator's routing table)
- #16 — Marine Corps and Guard veterans got zero branch-specific emergency
  resources
- #17 — homeless women veterans got an enrollment nudge instead of the crisis
  hotline
- #19 — multi-need veterans in Medical & Disability lost earlier guidance
- #35, #39 — `women_veterans_router.py` read the wrong housing field name
  entirely, then a fix for #35 broke the CLI's own copy of the field
- #37 — previously-denied veterans never saw the 1-year appeal deadline
- #48 — a previously-denied veteran got "file initial claim" as their primary
  path instead of the appeal track (high)
- #50 — the bridge never set `has_denied_claim`, blocking LEGAL's real
  VA-appeal track from ever firing
- #51 — the transportation crisis path was silently masked by ordinary
  transport tracks (critical)
- #52 — ToxicExposure never disclosed discharge limits on VA compensation
  (high)
- #53 — BusinessOpportunity told blocked veterans to apply for the cert
  they're blocked from (high)
- #54 — CRA never read `claim_status`; denied veterans got no appeal-deadline
  flag (high)
- #57 — Legal Track 1 (discharge upgrade) masked VTC/appeal urgency (high)
- #58 — WomenVeterans healthcare enrollment masked MST/maternity/mental-health
  tracks (high)
- #60 — VaBenefits' adaptive-housing threshold mismatched Housing's own (low)
- #65 — Transportation hardcoded a DAV number that had drifted from
  `contacts.py`'s canonical value (high)

**Crisis detection**
- #21 — a smart/curly apostrophe evaded self-harm crisis detection entirely
- #45, #47 — `crisis_redirect.py` had the same phrase-list gaps as
  pathfinder-worker, then a round-2 pass found more method-specific phrases
  still missed
- #71 — combat-narrative false positives (a veteran describing their own
  service history) were being flagged as active crisis risk (medium)
- #72 — the do-not-guess intake gate's 2-need cap silently dropped "crisis"
  whenever it wasn't named among the first two needs (high)

**Intake / coordinator bridge**
- #14 — the real questionnaire-to-coordinator translation bridge
- #22 — the do-not-guess intake gate crashed instead of asking a clarifying
  question
- #33 — `questionnaire_intake_bridge_v1.py` never forwarded
  `va_facility_issues`
- #36 — the bridge never populated `need_branches` or
  `is_survivor_or_dependent`
- #61 — the coordinator crashed on malformed intake, which could take the
  crisis path down with it (high)
- #62 — the coordinator silently dropped colliding domains, and confidence
  scoring was order-dependent (high)
- #63 — the bridge crashed on malformed location/discharge shapes (high)
- #66 — `pf_core_runner_v1`'s schema-failure path bypassed graceful
  fail-closed output (low)

**Governance / Obsidian Judgment / alteration-gate**
- #15 — `clear_judgment()` ignored tamper evidence entirely
- #20 — `rotate_genesis_record()` could silently launder an active tamper
  judgment
- #24 — rotated genesis to resync the governance baseline after the
  Pathfinder rename
- #26 — adopted Mk2's alteration-gate CI pattern as an independent proof of
  concept
- #38 — a critical bypass in `clear_judgment()`'s restoration-proof check
- #46 — the restoration-proof gate only covered 1 of 4 real tamper codes
  (critical)
- #68 — alteration-gate script injection, mere-request auth bypass, a
  local-resource false-verified label, silent CLI crashes, and a QA scan
  undercount, all in one pass (high)
- #69 — authorization records were never verified as actually coming from the
  real auto-authorize job (critical)
- #70 — the governance hash never protected `allowlist.json` — a complete
  self-authorization bypass (critical)

**Local resource wiring**
- #40 — shared local-resource lookup helper (`MODULES/_shared/`)
- #41 — wired local-resource lookup into all 8 division routers
- #42 — 4 CLIs never prompted for county, one never prompted for location at
  all

**Ledger / data integrity**
- #18 — the nonprofit registry rejected every real shard; added mental-health
  crisis-widening
- #23 — unverified phone numbers, including a DV crisis line, were reaching
  search output
- #25 — Yggdrasil ledger crash recovery + full hash-chain verification
- #59 — `verify_before_production` exclusion only recognized one JSON shape
  (medium)
- #67 — `module.json` metadata drift; flagged a `contacts.py` duplicate
  number (low/medium)

**Security**
- #31 — `--case-id` path traversal in `pathfinder_cra/run_cra_v1.py`
- #32 — `-ExportCase` path traversal in `Invoke-SquadAdminClerk.ps1`

**Validation & QA**
- #27 — QA sweeps didn't exclude quarantine, and one only worked on Windows
  paths
- #44 — implemented VAL-007 (claims trace to inputs or verify-required)
- #49 — VAL-006's fraud branch used "warning" while the crisis branch uses
  "error" (high)
- #55 — VAL-008's invalid-confidence branch used "error" while config
  declares "warn" (medium)

**Housekeeping**
- #29 — `PathfinderHandshake`'s percent-sign out-of-scope regex never matched
- #30 — removed stale duplicate LOGIC files superseded by their live version
- #34 — removed a dead `_floor_contacts` list in `synthesize()`
- #56 — Clerk PowerShell `-join "\n"` bug and venv-python resolver
  inconsistency (low)

**Docs**
- #28 — README understated OBSIDIAN_JUDGMENT's actual scope
- #43 — corrected a stale `KNOWN_GAPS.md` test-suite claim, documented
  resource wiring
- #64 — logged INTAKE_DO_NOT_GUESS/coordinator-schema drift, corrected a
  stale JWT gap entry
- #73 — synced the governance-hash file list and `KNOWN_GAPS.md` with rounds
  8–12
- #74 — cross-referenced wyerd-squad's vault-XSS fix in `KNOWN_GAPS.md`
