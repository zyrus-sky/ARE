# Paper intake pilot — results (P1)

**Date:** 2026-09-30 · **Tool:** `python tools/intake_pilot.py` · **Layer tested:** S1 Readiness Report + static Method Card (`ARE_INTAKE_LLM=off`; the LLM layer was not run live, see below).

The "expected" column is my own manual judgement of the right answer (repo that holds the paper's official code, and whether a researcher could build it now). It is a starting point, not ground truth; mismatches were investigated by hand.

## Result

**16 / 20 match the expected repo and verdict. 0 / 20 are a false "ready".** All four misses err on the cautious side (the report says *partial* with a warning instead of the expected answer). The plan's P1 target was ≥18/20, so **the target is not met yet.**

| # | Query | Code chosen | Weights | Verdict | Match | Why / notes |
|---|---|---|---|---|---|---|
| 0 | arXiv 2208.05868 (TotalSegmentator) | wasserth/TotalSegmentator | found | ready | ✓ | |
| 1 | arXiv 2304.12306 (MedSAM) | bowang-lab/MedSAM | found | ready | ✓ | |
| 2 | arXiv 1809.10486 (nnU-Net) | MIC-DKFZ/nnUNet | missing | partial | ✓ | paper links only `batchgenerators`; found by search, same organisation |
| 3 | arXiv 2201.01266 (Swin UNETR) | hxhxhx33/SwinUNETR | unknown | partial | ✗ | arXiv paper links no repo; official code lives in a MONAI monorepo that nothing ties to the paper. Flagged "may be unofficial" |
| 4 | arXiv 2504.03600 (MedSAM2) | bowang-lab/MedSAM2 | found | ready | ✓ | |
| 5 | arXiv 2405.12971 (BiomedParse) | microsoft/BiomedParse | gated | partial | ✓ | paper links no repo; search picks the original over a copy (most stars) |
| 6 | github.com/weecology/DeepForest | weecology/DeepForest | found | ready | ✓ | paper found from README DOI |
| 7 | arXiv 2310.18660 (Prithvi) | NASA-IMPACT/hls-foundation-os | found | ready | ✓ | model card + paper text agree; downstream repo rejected |
| 8 | arXiv 2304.07213 (canopy height) | facebookresearch/HighResCanopyHeight | found | ready | ✓ | paper links only dinov2; search, same organisation; S3 weights |
| 9 | github.com/opengeos/segment-geospatial | opengeos/segment-geospatial | missing | partial | ✓ | wrapper around SAM; README never says where weights come from |
| 10 | github.com/Clay-foundation/model | Clay-foundation/model | missing | partial | ✗ | weights are on Hugging Face (made-with-clay) but nothing in the README links them |
| 11 | arXiv 2207.08051 (SatMAE) | sustainlab-group/SatMAE | found | ready | ✓ | |
| 12 | arXiv 2304.02643 (SAM) | facebookresearch/segment-anything | found | ready | ✓ | |
| 13 | DOI 10.1111/2041-210X.13472 | weecology/DeepForest | found | ready | ✓ | paywalled paper; strong search evidence (name, DOI, heading, 5 authors credited) |
| 14 | free text "TotalSegmentator robust segmentation…" | wasserth/TotalSegmentator | found | ready | ✓ | |
| 15 | huggingface.co/ibm-nasa-geospatial/Prithvi-EO-1.0-100M | NASA-IMPACT/hls-foundation-os | found | ready | ✓ | code from the model card you linked |
| 16 | arXiv 1505.04597 (U-Net, no official repo) | zhixuhao/unet | unknown | partial | ✗ | popular Keras port; flagged "may be unofficial" (expected *blocked*) |
| 17 | arXiv 2303.08774 (GPT-4 report, no code) | openai/evals | unknown | partial | ✗ | the report does link openai/evals; flagged "weak match: confirm" (expected *blocked*) |
| 18 | arXiv 2108.07258 (foundation-models survey) | — | manual | blocked | ✓ | |
| 19 | arXiv 2106.09685 (LoRA) | microsoft/LoRA | found | ready | ✓ | |

Timing: 4–24 s per paper (target ≤ 60 s).

## What the pilot changed in the resolver

The first full run matched 10/20 and gave three false "ready" results. Fixes, each with a regression test in `tests/intake/test_intake.py`:

- Code candidates are split into **authoritative** sources (your link, the paper, the model card you linked) and **secondary** ones (GitHub search, third-party HF model cards tagged with the paper, the community-edited HF paper-page GitHub field). The latter need more evidence: same organisation as a repo the paper links, an explicit "official implementation" claim, or name + citation + heading + at least two of the paper's authors credited.
- A paper link counts only if something ties the repo to the paper (README cites it, repo or linked folder named after the method); bare links to dependencies are "weak" and flagged.
- Reading lists, forks and third-party re-implementations are rejected; among confirmed copies the most-starred wins.
- Weights published by someone other than the code's owner don't count as found; S3/GCS bucket links count; failed lookups (rate limits) report "unknown" instead of "missing"/"no licence".

## Not covered by this pilot

- **Method Card LLM layer (task, inputs/outputs, reported metrics):** not run live — no `ANTHROPIC_API_KEY`, the `anthropic` package is not installed, and the local Ollama has no `llama3.2`. Only tested with a fake extractor.
- **Rate limits:** without `GITHUB_TOKEN` GitHub allows 60 API calls/hour, which is why runs were split across hours.
