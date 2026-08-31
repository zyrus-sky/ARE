"""Unit tests for Phase 7 — Qualitative Coding Data Model.

Implements Task 7.2 per ARE_build_tasklist.md and ARE_architecture_v2.md §7.6:
Verifies Sources, Codes, Codebook, and Memos models with section-level attachment.
"""

from services.transcription.model import QualitativeCodebook


def test_qualitative_codebook_and_span_attachment():
    codebook = QualitativeCodebook()

    # 1. Register codes in codebook
    code_deforest = codebook.register_code(
        code_id="code-deforest",
        label="Canopy Disturbance",
        category="axial_theme",
        description="Statements indicating direct logging or clearing activity.",
        color_hex="#ec4899",
    )
    assert code_deforest.id == "code-deforest"

    # 2. Attach code to a specific text span in an interview transcript
    transcript_text = "Around 2 AM we heard heavy timber machinery moving through sector 4."
    source_id = "transcript-interview-04"

    attachment = codebook.attach_code_to_span(
        code_id="code-deforest",
        source_id=source_id,
        start_char=18,
        end_char=41,
        text_snippet="heavy timber machinery",
        created_by="researcher",
    )

    assert attachment.span.text_snippet == "heavy timber machinery"
    assert attachment.code_id == "code-deforest"

    # 3. Add memo
    memo = codebook.add_memo(
        title="Field Observation Memo #1",
        content="Matches acoustic sensor telemetry spikes in sector 4.",
        attached_to_id=source_id,
        attached_to_type="source",
    )
    assert memo.title == "Field Observation Memo #1"

    # 4. Query source codes
    annotations = codebook.get_source_codes(source_id)
    assert len(annotations) == 1
    assert annotations[0]["label"] == "Canopy Disturbance"
    assert annotations[0]["snippet"] == "heavy timber machinery"
