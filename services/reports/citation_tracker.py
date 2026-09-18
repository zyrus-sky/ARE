"""ARE Citation Tracker — Scientific provenance and node lineage tracker.

Implements Task 6.3 per ARE_build_tasklist.md and ARE_architecture_v2.md §4F step 3c:
Ensures every section of an auto-generated research report is auditable and
explicitly linked back to originating workspace canvas nodes or knowledge bank entries.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class CitationEntry:
    index: int
    source_id: str
    source_type: str  # 'canvas_node' | 'knowledge_bank_ref' | 'sandbox_run'
    label: str
    provenance_details: str
    linked_sections: list[str] = field(default_factory=list)

    def to_markdown(self) -> str:
        return (
            f"**[{self.index}]** `{self.source_type.upper()}`: **{self.label}**  \n"
            f"   *Origin ID:* `{self.source_id}` | *Details:* {self.provenance_details}  \n"
            f"   *Cited in sections:* {', '.join(self.linked_sections) if self.linked_sections else 'General'}\n"
        )


class CitationTracker:
    """Collects and formats citations from active canvas state and knowledge bank entries."""

    def __init__(self):
        self._citations: list[CitationEntry] = []
        self._id_map: dict[str, int] = {}

    def add_citation(
        self,
        source_id: str,
        source_type: str,
        label: str,
        provenance_details: str,
        section_name: str,
    ) -> int:
        """Records a citation and links it to a report section."""
        if source_id in self._id_map:
            idx = self._id_map[source_id]
            entry = self._citations[idx - 1]
            if section_name not in entry.linked_sections:
                entry.linked_sections.append(section_name)
            return idx

        idx = len(self._citations) + 1
        self._id_map[source_id] = idx
        entry = CitationEntry(
            index=idx,
            source_id=source_id,
            source_type=source_type,
            label=label,
            provenance_details=provenance_details,
            linked_sections=[section_name],
        )
        self._citations.append(entry)
        return idx

    @property
    def entries(self) -> list[CitationEntry]:
        return list(self._citations)

    def generate_citations_block(self) -> str:
        """Produces formatted citations markdown block."""
        if not self._citations:
            return "*No external sources or canvas nodes were linked to this report.*"

        lines = ["| Ref | Type | Source Item | Origin ID | Provenance |", "| :--- | :--- | :--- | :--- | :--- |"]
        for c in self._citations:
            lines.append(f"| **[{c.index}]** | `{c.source_type}` | {c.label} | `{c.source_id}` | {c.provenance_details} |")

        return "\n".join(lines)
