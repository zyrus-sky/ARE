"""Golden tests of the medical pack's model tools (downloads small public test inputs; run from the repo root).

- TotalSegmentator: the authors' own small example CT and their reference fast-model segmentation
  (github.com/wasserth/TotalSegmentator tests/reference_files, Apache-2.0): the output must match it (Dice).
- BiomedCLIP: the example images published with the model (MIT) whose modality is known; the best label must match.
- TorchXRayVision: a published chest X-ray example; 18 findings with scores in [0, 1].
- Clinical entities / de-identification: sentences with known medications, symptoms and identifiers.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pandas as pd

TOOLS = Path(__file__).parent / "tools"
TS = "https://raw.githubusercontent.com/wasserth/TotalSegmentator/master/tests/reference_files"
BC = "https://huggingface.co/microsoft/BiomedCLIP-PubMedBERT_256-vit_base_patch16_224/resolve/main/example_data/biomed_image_classification_example_data"


def get(url: str, dest: Path) -> None:
    if dest.is_file():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = httpx.get(url, follow_redirects=True, timeout=120)
    r.raise_for_status()
    dest.write_bytes(r.content)


def case(tool: str, name: str, description: str, inputs: dict, params: dict, expected: dict, tables: dict | None = None,
         source: str = "") -> Path:
    d = TOOLS / tool / "tests" / name
    d.mkdir(parents=True, exist_ok=True)
    for fname, df in (tables or {}).items():
        df.to_csv(d / fname, index=False)
    (d / "case.json").write_text(json.dumps({"description": description, "inputs": inputs, "params": params,
                                             "expected": expected, "source": source}, indent=1), encoding="utf-8")
    return d


d = case("ct_organ_segmentation", "example_ct_sm", "TotalSegmentator's own example CT: output must match the authors' fast-model reference",
         {"scans": "scans"}, {}, {"masks": {"count": 1, "nifti_dice": {"file": "example_seg_fast.nii.gz", "min_mean": 0.95}},
                                  "label_names": {"min_rows": 100, "contains": {"name": ["liver", "spleen", "kidney_left"]}}},
         source=f"{TS}/example_ct_sm.nii.gz; {TS}/example_seg_fast.nii.gz")
get(f"{TS}/example_ct_sm.nii.gz", d / "scans" / "example_ct_sm.nii.gz")
get(f"{TS}/example_seg_fast.nii.gz", d / "example_seg_fast.nii.gz")

known = {"chest_X-ray.jpg": "chest X-ray", "brain_MRI.jpg": "brain MRI", "bone_X-ray.jpg": "bone X-ray",
         "H_and_E_histopathology.jpg": "H&E histopathology"}
d = case("zero_shot_labels", "biomedclip_examples", "BiomedCLIP's published example images: the best label must be the true modality",
         {"images": "images"}, {},
         {"best": {"file": "expected.csv", "key": "image", "columns": ["label"]}, "labels": {"range": {"probability": [0, 1]}}},
         {"expected.csv": pd.DataFrame([{"image": k, "label": v} for k, v in known.items()])}, source=BC)
for name in known:
    get(f"{BC}/{name}", d / "images" / name)

d = case("cxr_findings", "frontal_cxr", "A published frontal chest X-ray: 18 findings scored in [0, 1]",
         {"images": "images"}, {}, {"findings": {"rows": 18, "range": {"score": [0, 1]}, "contains": {"finding": ["Cardiomegaly", "Effusion"]}},
                                    "per_image": {"rows": 1}}, source=BC)
get(f"{BC}/chest_X-ray.jpg", d / "images" / "chest_X-ray.jpg")

case("clinical_entities", "case_report", "Medications, dosage and symptoms in a short case report",
     {"notes": "notes.csv"}, {"text": "note", "id": "id"},
     {"entities": {"min_rows": 4, "contains": {"text": ["aspirin", "chest pain"]}}, "counts": {"min_rows": 3}},
     {"notes.csv": pd.DataFrame([
         {"id": "n1", "note": "A 65-year-old man presented with chest pain and shortness of breath. He was given aspirin 81 mg and sublingual nitroglycerin."},
         {"id": "n2", "note": "The patient reported fever and cough for three days; chest radiograph showed a right lower lobe consolidation."}])})

case("deidentify_notes", "names_dates_phones", "Names, a hospital, a date and a phone number are replaced; the clinical content stays",
     {"notes": "notes.csv"}, {"text": "note"},
     {"deidentified": {"rows": 2, "not_contains": {"note": ["John Smith", "617-555-0123", "Maria Garcia"]},
                       "contains": {"note": ["chest pain", "metformin"]}},
      "phi": {"min_rows": 4}},
     {"notes.csv": pd.DataFrame([
         {"note": "Mr. John Smith was seen at Massachusetts General Hospital on March 3, 2024 for chest pain. Call 617-555-0123."},
         {"note": "Maria Garcia, 54, continues metformin 500 mg twice daily; follow-up with Dr. Lee on 04/12/2024."}])})
print("model fixtures written")
