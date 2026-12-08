"""Validate this project's OpenSteward evidence index and review freshness."""

import argparse
import re
import tomllib
from datetime import date
from pathlib import Path


def check(root: Path, as_of: date | None) -> None:
    data = tomllib.loads((root / "docs/governance/project-evidence.toml").read_text("utf-8"))
    if data["project"] != "readback-matrix" or data["schema_version"] != 1:
        raise ValueError("unexpected registry identity")
    if data["authority"] != {
        "source_priority": ["AGENTS.md", "docs/RFC.md", "ROADMAP.md"],
        "dhf_is_authoritative": False,
    }:
        raise ValueError("invalid document priority")
    reviewed = date.fromisoformat(data["review"]["last_reviewed"])
    due = date.fromisoformat(data["review"]["review_due"])
    if reviewed > due or (as_of is not None and due < as_of):
        raise ValueError("invalid or overdue review")
    ids: set[str] = set()
    for req in data["requirements"]:
        if req["id"] in ids or req["status"] != "implemented":
            raise ValueError("duplicate or unsupported requirement")
        ids.add(req["id"])
        for field in ("implementation_refs", "verification_refs", "design_refs", "risk_refs"):
            refs = req[field]
            if not isinstance(refs, list) or not refs:
                raise ValueError("missing evidence references")
            for ref in refs:
                path = (root / ref).resolve()
                if Path(ref).is_absolute() or not path.is_relative_to(root) or not path.is_file():
                    raise ValueError("missing or external evidence")
    covered: set[str] = set()
    work_ids: set[str] = set()
    for item in data["work_items"]:
        if item["id"] in work_ids or not re.fullmatch(
            r"conversation:\d{4}-\d{2}-\d{2}-[a-z0-9-]+", item["approval_ref"]
        ):
            raise ValueError("invalid work item or approval")
        work_ids.add(item["id"])
        covered.update(item["requirement_ids"])
    if not ids or covered != ids:
        raise ValueError("work items do not cover requirements")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="also enforce the review deadline")
    args = parser.parse_args()
    try:
        check(Path(__file__).resolve().parents[1], date.today() if args.strict else None)
    except (KeyError, OSError, TypeError, ValueError):
        print("governance: failed")
        return 1
    print("governance: passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
