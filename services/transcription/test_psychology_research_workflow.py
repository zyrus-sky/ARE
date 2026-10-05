"""ARE Research Workflow Test — Psychology Research, Thematic Coding & LanceDB.

Demonstrates:
1. High-fidelity Mock Dataset Generation (Qualitative clinical interview transcripts + MBI quantitative psychometrics).
2. LanceDB Vector Database indexing and Cosine Similarity nearest-neighbor search.
3. Professional Reflexive Thematic Analysis (Braun & Clarke) using QualitativeCodebook with Open/Axial/Selective coding, text span tagging, and research memos.
"""

from __future__ import annotations
import json
import os
import math
from pathlib import Path
import pandas as pd
import numpy as np

# Ensure project root in sys.path
import sys
ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.transcription.model import (
    QualitativeCodebook,
    TextSpan,
    CodeAttachment,
    CodeDefinition,
    ResearchMemo,
)
from services.embeddings.store import VectorStore, EMBEDDING_DIM


# =============================================================================
# 1. HIGH-FIDELITY MOCK PSYCHOLOGY RESEARCH DATASET
# =============================================================================

MOCK_PARTICIPANTS = [
    {
        "participant_id": "P01_ICU_Nurse",
        "role": "Senior ICU Staff Nurse",
        "experience_years": 11,
        "mbi_emotional_exhaustion": 44,  # High burnout (cutoff >= 27)
        "mbi_depersonalization": 22,      # High depersonalization (cutoff >= 10)
        "mbi_personal_accomplishment": 28,# Low accomplishment (cutoff <= 33)
        "interview_transcript": (
            "[00:00 - 00:32] In the beginning, I gave everything to my patients. But after three continuous years of double "
            "shifts and zero administrative support, I walk into the ICU and feel totally numb. I don't see individuals anymore; "
            "I see bed numbers, vitals, and ventilator alarms. "
            "[00:33 - 01:10] It feels like the hospital leadership cares only about throughput and discharge metrics, while we are "
            "drowning. Last Tuesday, when a young patient crashed, I caught myself thinking about my parking meter before the cardiac "
            "rhythm. That terrifying realization shook me to the core—I have dissociated just to survive."
        ),
    },
    {
        "participant_id": "P02_ER_Physician",
        "role": "Emergency Medicine Attending",
        "experience_years": 8,
        "mbi_emotional_exhaustion": 49,
        "mbi_depersonalization": 26,
        "mbi_personal_accomplishment": 31,
        "interview_transcript": (
            "[00:00 - 00:45] The moral injury is what destroys you, not the hours. When you have six critically ill patients in the hallway "
            "because inpatient beds are boarded, you are forced to provide suboptimal care by design. The institution tells us to practice "
            "mindfulness and drink herbal tea, which is frankly insulting when the problem is chronic systemic understaffing. "
            "[00:46 - 01:25] By hour nine of my shift, my empathy tank is completely bone dry. I treat the lacerations and arrhythmias like "
            "mechanic repairs. The only thing keeping me upright is my fellow attendings in the breakroom—we share a dark, cynical humor "
            "that nobody outside medicine understands."
        ),
    },
    {
        "participant_id": "P03_Clinical_Psychologist",
        "role": "Inpatient Trauma Psychologist",
        "experience_years": 14,
        "mbi_emotional_exhaustion": 38,
        "mbi_depersonalization": 14,
        "mbi_personal_accomplishment": 36,
        "interview_transcript": (
            "[00:00 - 00:40] Working with acute trauma survivors without institutional emotional containment creates severe vicarious traumatization. "
            "I find myself carrying my patients' hypervigilance into my personal life. When I sit with my family, I am physically present but "
            "cognitively detached, replaying session dialogues in my mind. "
            "[00:41 - 01:15] Peer consultation and supervision are my protective lifelines. We hold weekly peer reflectives where we explicitly "
            "deconstruct our feelings of helplessness. Without that collective holding space, I would have surrendered my clinical license years ago."
        ),
    },
    {
        "participant_id": "P04_Pediatric_Oncologist",
        "role": "Pediatric Oncology Fellow",
        "experience_years": 5,
        "mbi_emotional_exhaustion": 42,
        "mbi_depersonalization": 16,
        "mbi_personal_accomplishment": 39,
        "interview_transcript": (
            "[00:00 - 00:50] The hardest part is the cumulative grief. You build profound bonds with these brave children and their parents, and "
            "when a treatment protocol fails, you carry that mourning in silence. There is an unspoken clinical culture that admitting distress "
            "is equivalent to clinical incompetence. "
            "[00:51 - 01:20] I have built a psychological armor. When I step onto the ward, I flip an emotional switch. It keeps me functioning during "
            "code events, but when I drive home, the dam breaks and the exhaustion is crushing."
        ),
    },
]


def generate_mock_datasets(output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "psychology_burnout_interviews.json"
    csv_path = output_dir / "psychology_burnout_interviews.csv"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(MOCK_PARTICIPANTS, f, indent=2)

    df = pd.DataFrame(MOCK_PARTICIPANTS)
    df.to_csv(csv_path, index=False)

    print(f"[Dataset] Created JSON dataset at: {json_path}")
    print(f"[Dataset] Created CSV dataset at: {csv_path}")
    return json_path, csv_path


# =============================================================================
# 2. VECTOR DATABASE TEST (LanceDB)
# =============================================================================

def pseudo_semantic_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Generates a deterministic 384-dimensional semantic embedding based on term weights."""
    import hashlib
    vec = np.zeros(dim, dtype=np.float32)
    words = text.lower().split()
    
    # Weight key psychological constructs
    psych_weights = {
        "burnout": 3.0, "exhaustion": 3.5, "depersonalization": 4.0, "numb": 2.8,
        "dissociated": 3.5, "moral": 3.2, "injury": 3.0, "suboptimal": 2.5,
        "administrative": 2.4, "understaffing": 2.8, "trauma": 3.0, "vicarious": 3.2,
        "detachment": 3.0, "grief": 2.8, "coping": 2.0, "peer": 2.5, "support": 2.2
    }
    
    for i, word in enumerate(words):
        cleaned = "".join(c for c in word if c.isalnum())
        h = int(hashlib.md5(cleaned.encode()).hexdigest(), 16)
        idx = h % dim
        weight = psych_weights.get(cleaned, 1.0)
        vec[idx] += weight * (1.0 / (1.0 + math.log(1 + i)))
        vec[(idx + 13) % dim] += weight * 0.5
    
    norm = np.linalg.norm(vec)
    if norm > 1e-6:
        vec = vec / norm
    return vec.tolist()


def index_interviews_in_lancedb(data_path: Path):
    print("\n--- Testing LanceDB Vector Database ---")
    db_dir = Path.home() / ".are" / "lancedb_psychology_test"
    store = VectorStore(db_path=db_dir)

    with open(data_path, "r", encoding="utf-8") as f:
        participants = json.load(f)

    for p in participants:
        vec = pseudo_semantic_embedding(p["interview_transcript"])
        summary = f"{p['role']} (Exp: {p['experience_years']}y) | MBI-EE: {p['mbi_emotional_exhaustion']}, DP: {p['mbi_depersonalization']}"
        store.add_node_vector(
            node_id=p["participant_id"],
            vector=vec,
            label=f"{p['role']} Interview Transcript",
            text_summary=summary,
            namespace="psychology_qda",
            embedded=True,
            skipped=False,
            metadata={
                "role": p["role"],
                "experience_years": p["experience_years"],
                "mbi_ee": p["mbi_emotional_exhaustion"],
                "mbi_dp": p["mbi_depersonalization"],
                "mbi_pa": p["mbi_personal_accomplishment"],
            }
        )
        print(f" -> Indexed vector in LanceDB: {p['participant_id']} ({summary})")

    # Perform Cosine Similarity Search
    query = "emotional exhaustion detachment and depersonalization from patients in hospital"
    query_vec = pseudo_semantic_embedding(query)
    print(f"\n[LanceDB Query] Searching nearest neighbors for: '{query}'")
    
    results = store.search_similarity(query_vec, limit=3, namespace="psychology_qda")
    for rank, res in enumerate(results, 1):
        print(f"  Rank #{rank}: {res['label']} | Cosine Sim: {res['similarity']*100:.1f}% | {res['text_summary']}")

    return store


# =============================================================================
# 3. PROFESSIONAL REFLEXIVE THEMATIC ANALYSIS (Braun & Clarke)
# =============================================================================

def perform_professional_thematic_coding(data_path: Path, output_dir: Path):
    print("\n--- Conducting Reflexive Thematic Coding (Clinical/QDA Psychology) ---")
    codebook = QualitativeCodebook()

    # Step 1: Register Hierarchical Code System (Open -> Axial -> Selective)
    print("1. Registering Codebook Definitions...")
    # Open Codes (Semantic descriptors)
    codebook.register_code(
        code_id="OC_EMOT_EXHAUST",
        label="Chronic Emotional Exhaustion & Depletion",
        category="open_code",
        description="Expressions of utter mental/physical depletion where empathy reserves are depleted.",
        color_hex="#ef4444"
    )
    codebook.register_code(
        code_id="OC_DEF_DISSOC",
        label="Defensive Emotional Dissociation & Numbing",
        category="open_code",
        description="Intentionally or subconsciously blunting affect and treating patients as mechanical objects to shield against overwhelm.",
        color_hex="#8b5cf5"
    )
    codebook.register_code(
        code_id="OC_INST_BETRAYAL",
        label="Institutional Betrayal & Administrative Cynicism",
        category="open_code",
        description="Perception that organizational leadership prioritizes financial metrics over staff well-being and clinical integrity.",
        color_hex="#f97316"
    )
    codebook.register_code(
        code_id="OC_MORAL_INJURY",
        label="Moral Injury & Compromised Standards of Care",
        category="open_code",
        description="Psychological distress resulting from acting or failing to prevent actions that violate one's deeply held ethical compass.",
        color_hex="#ec4899"
    )
    codebook.register_code(
        code_id="OC_PEER_CONTAIN",
        label="Informal Peer Containment & Collective Resilience",
        category="open_code",
        description="Reliance on breakroom debriefs, shared dark humor, and peer supervision as the primary protective factor.",
        color_hex="#10b981"
    )

    # Axial Themes (Conceptual aggregation)
    codebook.register_code(
        code_id="AX_SYSTEMIC_ALIENATION",
        label="Theme 1: Systemic Scarcity and the Industrialization of Care",
        category="axial_theme",
        description="The structural collision between market-driven administrative demands and humanistic patient care.",
        color_hex="#f59e0b"
    )
    codebook.register_code(
        code_id="AX_SURVIVAL_DETACHMENT",
        label="Theme 2: Depersonalization as an Adaptive Survival Coping Strategy",
        category="axial_theme",
        description="Dissociation reframed not as callousness, but as a secondary psychological defense mechanism preventing complete breakdown.",
        color_hex="#3b82f6"
    )

    # Selective Core Phenomenon
    codebook.register_code(
        code_id="SEL_MORAL_EROSION",
        label="Core Phenomenon: The Fragility of the Caring Self in Uncontained Organizational Climates",
        category="selective_core",
        description="Overarching theoretical synthesis linking unmitigated systemic strain to the progressive alienation of clinical identity.",
        color_hex="#a855f7"
    )

    # Step 2: Apply Text Span Attachments (Targeted excerpts)
    print("2. Coding Transcript Spans with Grounded Evidence...")
    with open(data_path, "r", encoding="utf-8") as f:
        participants = json.load(f)

    # P01 Quotes
    t1 = participants[0]["interview_transcript"]
    codebook.attach_code_to_span(
        code_id="OC_DEF_DISSOC",
        source_id="P01_ICU_Nurse",
        start_char=t1.find("I don't see individuals anymore"),
        end_char=t1.find("I don't see individuals anymore") + len("I don't see individuals anymore; I see bed numbers, vitals, and ventilator alarms."),
        text_snippet="I don't see individuals anymore; I see bed numbers, vitals, and ventilator alarms.",
        created_by="researcher"
    )
    codebook.attach_code_to_span(
        code_id="OC_INST_BETRAYAL",
        source_id="P01_ICU_Nurse",
        start_char=t1.find("hospital leadership cares only about throughput"),
        end_char=t1.find("hospital leadership cares only about throughput") + len("hospital leadership cares only about throughput and discharge metrics, while we are drowning."),
        text_snippet="hospital leadership cares only about throughput and discharge metrics, while we are drowning.",
        created_by="researcher"
    )

    # P02 Quotes
    t2 = participants[1]["interview_transcript"]
    codebook.attach_code_to_span(
        code_id="OC_MORAL_INJURY",
        source_id="P02_ER_Physician",
        start_char=t2.find("When you have six critically ill patients in the hallway"),
        end_char=t2.find("When you have six critically ill patients in the hallway") + len("When you have six critically ill patients in the hallway because inpatient beds are boarded, you are forced to provide suboptimal care by design."),
        text_snippet="When you have six critically ill patients in the hallway because inpatient beds are boarded, you are forced to provide suboptimal care by design.",
        created_by="researcher"
    )
    codebook.attach_code_to_span(
        code_id="OC_PEER_CONTAIN",
        source_id="P02_ER_Physician",
        start_char=t2.find("The only thing keeping me upright is my fellow attendings"),
        end_char=t2.find("The only thing keeping me upright is my fellow attendings") + len("The only thing keeping me upright is my fellow attendings in the breakroom—we share a dark, cynical humor that nobody outside medicine understands."),
        text_snippet="The only thing keeping me upright is my fellow attendings in the breakroom—we share a dark, cynical humor that nobody outside medicine understands.",
        created_by="researcher"
    )

    # Step 3: Record Research Memos
    print("3. Generating Reflexive Research Memos...")
    codebook.memos.append(
        ResearchMemo(
            title="Reflexive Memo: Depersonalization as Shield vs. Pathology",
            content=(
                "Analysis of P01 and P02 reveals a vital psychological nuance: quantitative MBI identifies 'Depersonalization' "
                "purely as an adverse burnout indicator. However, qualitative phenomenological narrative demonstrates that "
                "participants experience emotional numbing as an indispensable ego-defense mechanism. Without clinical numbing, "
                "the acute affective overload of catastrophic triage would result in acute functional paralysis. Interventions "
                "targeting 'compassion fatigue' must not dismantle this defense without first establishing organizational safety."
            ),
            attached_to_id="AX_SURVIVAL_DETACHMENT",
            attached_to_type="code"
        )
    )
    codebook.memos.append(
        ResearchMemo(
            title="Methodological Memo: Mixed-Methods Triangulation with MBI",
            content=(
                "Participants reporting MBI-EE >= 40 consistently produce codes related to Institutional Betrayal (OC_INST_BETRAYAL) "
                "and Moral Injury (OC_MORAL_INJURY). This strongly indicates that emotional exhaustion is mediated by ethical conflict "
                "and administrative alienation rather than sheer procedural workload or patient acuity."
            ),
            attached_to_id="SEL_MORAL_EROSION",
            attached_to_type="code"
        )
    )

    # Step 4: Export Results
    analysis_export = {
        "study_title": "Phenomenological Analysis of Moral Injury and Depersonalization in Acute Healthcare Settings",
        "methodology": "Braun & Clarke (2006, 2021) 6-Phase Reflexive Thematic Analysis",
        "codes_count": len(codebook.codes),
        "attachments_count": len(codebook.attachments),
        "memos_count": len(codebook.memos),
        "codebook": {cid: {"label": c.label, "category": c.category, "description": c.description, "color": c.color_hex} for cid, c in codebook.codes.items()},
        "coded_spans": [
            {
                "source": a.source_id,
                "code": a.code_id,
                "text_snippet": a.span.text_snippet,
                "coder": a.created_by
            } for a in codebook.attachments
        ],
        "research_memos": [
            {
                "title": m.title,
                "attached_to": m.attached_to_id,
                "memo_content": m.content
            } for m in codebook.memos
        ]
    }

    res_path = output_dir / "psychology_thematic_analysis_results.json"
    with open(res_path, "w", encoding="utf-8") as f:
        json.dump(analysis_export, f, indent=2)

    print(f"[Thematic Coding] Successfully exported analysis to: {res_path}")
    return analysis_export


if __name__ == "__main__":
    out_dir = Path("tests/data")
    json_path, _ = generate_mock_datasets(out_dir)
    index_interviews_in_lancedb(json_path)
    perform_professional_thematic_coding(json_path, out_dir)
