from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict


def _load_json_from_stdin() -> Dict[str, Any]:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    return json.loads(raw)


def _load_json_from_file(path: Path) -> Dict[str, Any]:
    if path.suffix.lower() != ".json":
        raise SystemExit(f"Expected a .json input file, got: {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


# Code check 2026-12-16, C40: on bad JSON this printed a traceback and
# exited 1 with NO crisis numbers. A crisis tool must print them on any
# failure.
_FAILSAFE = (
    "CRISIS_REDIRECT could not read its input. If you or someone else may be in danger:\n"
    "  Emergency: 911\n"
    "  988 Suicide & Crisis Lifeline: call or text 988, press 1 for veterans\n"
    "  Veterans Crisis Line: text 838255\n"
    "  Crisis chat: veteranscrisisline.net/get-help-now/chat\n"
)


def main() -> None:
    try:
        _main()
    except SystemExit as exc:
        if exc.code not in (0, None):
            sys.stderr.write(_FAILSAFE)
        raise
    except Exception as exc:  # noqa: BLE001 -- reported with the crisis numbers
        sys.stderr.write(_FAILSAFE)
        sys.stderr.write(f"(error: {type(exc).__name__})\n")
        sys.exit(1)


def _main() -> None:
    parser = argparse.ArgumentParser(description="CRISIS_REDIRECT (v1) — minimal crisis-safe redirect.")
    parser.add_argument("--in", dest="in_path", help="Input JSON file path. If omitted, reads from stdin.")

    args = parser.parse_args()

    if args.in_path:
        payload = _load_json_from_file(Path(args.in_path).expanduser().resolve())
    else:
        payload = _load_json_from_stdin()

    # Local import to keep CLI thin and avoid path issues.
    # Add module src to sys.path when running as a script.
    here = Path(__file__).resolve()
    module_root = here.parents[1]
    src_dir = module_root / "src"
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))

    from crisis_redirect import crisis_redirect_to_dict  # type: ignore

    out = crisis_redirect_to_dict(payload)
    sys.stdout.write(json.dumps(out, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
