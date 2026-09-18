"""Allow agy to read the research domains ARE's web-research agent uses (DECISION-011), and the open-data sites the
data finder reads (DECISION-024).

    python tools/agy_allow_research.py          # add missing read_url(<domain>) rules
    python tools/agy_allow_research.py --check  # report what is missing, change nothing

Edits ~/.gemini/antigravity-cli/settings.json (agy's only permission file, so the rules apply to every agy
session): adds read_url(<domain>) to permissions.allow for each domain in RESEARCH_DOMAINS, keeps every other
key, and backs the file up once as settings.json.bak-before-are. Deny and ask rules still win over allow.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.intake.research import DATA_DOMAINS, RESEARCH_DOMAINS  # noqa: E402

SETTINGS = Path.home() / ".gemini" / "antigravity-cli" / "settings.json"


def merge_rules(settings: dict) -> tuple[dict, list[str]]:
    allow = settings.setdefault("permissions", {}).setdefault("allow", [])
    added = [r for r in (f"read_url({d})" for d in RESEARCH_DOMAINS + DATA_DOMAINS) if r not in allow]
    allow.extend(added)
    return settings, added


def main() -> None:
    data = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
    data, added = merge_rules(data)
    if "--check" in sys.argv[1:]:
        print(f"{len(added)} rule(s) missing" + (": " + ", ".join(added) if added else ""))
        return
    if not added:
        print("all research domains already allowed")
        return
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    backup = SETTINGS.with_name("settings.json.bak-before-are")
    if SETTINGS.exists() and not backup.exists():
        shutil.copy2(SETTINGS, backup)
    SETTINGS.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"added {len(added)} read_url rule(s) to {SETTINGS}")


if __name__ == "__main__":
    main()
