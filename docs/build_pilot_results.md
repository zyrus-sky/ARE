# P2 build pilot — results (2026-10-01)

`python tools/build_pilot.py` on Podman 5.8.3 (rootless, WSL2 machine), CPU builds, default-branch heads.
TotalSegmentator is from the first run; the other nine are from the rerun after the builder fixes below.
"Built" means: dependencies installed through the allowlisting proxy, pickle scan passed, image committed.
It does **not** yet mean the method runs; that is P3's verification stage.

| repo | commit | status | deps from | attempts | refused hosts | pickle scan | weight files | s |
|---|---|---|---|---|---|---|---|---|
| wasserth/TotalSegmentator | 137311b | built | package | 1 | — | review | 0 | 723 |
| bowang-lab/MedSAM | d71e8a1 | built | package | 1 | — | safe | 0 | 2646 |
| MIC-DKFZ/nnUNet | 2edf346 | built | package | 1 | — | safe | 0 | 784 |
| bowang-lab/MedSAM2 | 332f30d | built | package | 1 | — | safe | 0 | 629 |
| weecology/DeepForest | be14411 | built | package | 1 | — | safe | 0 | 1037 |
| NASA-IMPACT/hls-foundation-os | 3b6d401 | **failed** | package | 1 | — | — | 0 | 32 |
| facebookresearch/HighResCanopyHeight | 8497139 | built ⚠️ | none | 1 | — | safe | 0 | 27 |
| opengeos/segment-geospatial | 0d7a4ac | built | requirements | 1 | — | safe | 0 | 671 |
| sustainlab-group/SatMAE | 0b210ac | built ⚠️ | none | 1 | — | safe | 0 | 29 |
| facebookresearch/segment-anything | dca509f | built ⚠️ | package | 1 | — | safe | 1 (sam_vit_b) | 205 |

**9/10 built without human help (target ≥7/10 met).** No host was refused by the proxy, no repair rule was needed,
and no pickle file was unsafe.

**Caveats (⚠️): 3 of the 9 images have no real environment.** Only 6 have one.
- HighResCanopyHeight has no dependency file; its requirements are only in the README.
- SatMAE declares its environment in `env.yml`, which the builder does not look for (it only checks `environment.yml`/`.yaml`).
- segment-anything declares `install_requires=[]` and documents torch in its README.

All three images lack torch and would fail at the first import.

**Failure:** hls-foundation-os installs `mmsegmentation` from a `git+https://github.com/...` URL, and the slim base image has no `git`.

**First Podman run (before the fixes):**
- MedSAM pulled PyPI's CUDA torch through `monai` (6.7 GB container layer: nvidia 3.2 GB, torch 1.2 GB, triton 0.9 GB) into a CPU build. Saving the image then timed out at 15 minutes.
- The engine was still busy afterwards, so the remaining eight repos were wrongly reported as "engine unavailable", and the proxy container was left behind.

Fixes, all in `services/sandbox/container/`:
- CPU builds plan the install with `pip --dry-run --report` and pin `+cpu` torch builds; any CUDA libraries that still get in are listed in the build notes.
- The image-save timeout is 30 minutes.
- The engine check and container removal retry while the engine is busy.

## Round 2: builder fixes, the 4 affected repos rerun (2026-10-01)

New in the builder:
- Conda files are found by name or content.
- From a `conda env export`, it installs only the packages the code imports, uses every other recorded version as a pip constraint, and builds on the recorded Python.
- A git repair rule switches to the full `python` image.
- Dependencies are inferred from imports when the repo declares none or only some.
- A rule drops unpinned packages that PyPI doesn't have.
- A **smoke import** runs in the run sandbox (no network) after the image is saved. An image that fails it is not kept.

| repo | status | deps from | repairs | smoke import | notes |
|---|---|---|---|---|---|
| facebookresearch/HighResCanopyHeight | **built** | none + imports | — | ok (9 modules) | 11 packages inferred: torch, torchvision, pytorch-lightning, torchmetrics, … |
| facebookresearch/segment-anything | **built** | package + imports | — | ok (6, incl. `segment_anything`) | torch, torchvision, opencv, pycocotools, numpy inferred; `sam_vit_b` weights fetched and scanned |
| NASA-IMPACT/hls-foundation-os | failed | package | git → full image ✔ | failed: mmcv | `mmcv` 1.x has no Python 3.11 / torch 2.x build. OpenMMLab serves the right wheels from `download.openmmlab.com`, which is not on the build allowlist; adding it needs approval under D2. |
| sustainlab-group/SatMAE | failed | env.yml (exported) | — | failed: timm | Python 3.7, 19 packages, 150 recorded versions honoured. `timm==0.3.2` imports `torch._six.container_abcs`, which torch ≥1.9 removed. The authors patch timm by hand (the known MAE fix): a P3 "approved patch" case. |

**Overall: 8/10 built (target ≥7/10).**
- Two of the 8 are verified by the smoke import: HighResCanopyHeight and segment-anything.
- The other six (TotalSegmentator, MedSAM, nnUNet, MedSAM2, DeepForest, segment-geospatial) were built before the smoke import existed.
- The two failures are diagnosed precisely, and the smoke import now stops broken images from counting as built.

**Next fixes (round 1 list; items 1–4 done in round 2):**
1. Detect `env.yml` and other conda environment file names.
2. A repair rule for "Cannot find command 'git'" that switches to the full `python:3.11` image, which includes git.
3. When a repo declares nothing, infer dependencies from its imports. The repo scan already parses the imports with `ast`; map them to packages (`torch`, `cv2`→`opencv-python`, `PIL`→`pillow`, …).
4. A smoke import of the entry point after building (the start of P3's verification), so an empty environment is reported as not built.

## Round 3: rerunning the six repos built before the smoke import existed (2026-10-01, Podman)

Builder changes applied first:
- CPU torch for nested installs: the CPU index and the pins are passed as environment variables, so a `setup.py` that runs `pip install` itself gets them too.
- One retry after a corrupted or interrupted download.
- Import inference ignores comparison and experiment folders and entry-like scripts deep in the tree.
- CUDA libraries are stripped from CPU builds.

| repo | status | smoke import | cause / note |
|---|---|---|---|
| wasserth/TotalSegmentator | **built** | ok (11 modules) | |
| MIC-DKFZ/nnUNet | **built** | ok | |
| bowang-lab/MedSAM2 | **built** | ok | 8 packages inferred from imports (opencv, gradio, huggingface_hub, …) |
| bowang-lab/MedSAM | failed | failed: `segment_anything`, `cv2` | Install now takes 9.5 min, down from about 25 (no CUDA download). `segment_anything` imports `torchvision`, which MedSAM never declares; only 2 files use it, which is below the inference threshold. `opencv-python` needs X11's `libxcb.so.1`, which the slim image lacks. |
| weecology/DeepForest | failed | failed: `rasterio` | `rasterio` needs `libexpat.so.1`, which the slim image lacks. |
| opengeos/segment-geospatial | failed | did not run | The engine check right after a large commit timed out ("No container engine is running"). `qgis` is imported but not on PyPI; this is correctly reported, not installed. |

Earlier attempts in this round failed for reasons outside the builder: the network dropped (DNS failure on the host), and MedSAM's nested install pulled about 2.5 GB of CUDA wheels, one of which arrived corrupted. Both are now handled.

So far 3 of the 6 pass the smoke import. The three failures are covered by the pending proposal `docs/proposals/2026-10-01-builder-settle-imports-before-commit.diff`. It tries the smoke imports before the image is saved, with the network detached. It installs modules the code needs indirectly, swaps `opencv-python` for `opencv-python-headless`, and rebuilds once on the full image when system libraries are still missing. It also waits for a busy engine before the smoke test.

**Update (proposal applied 2026-10-01):** MedSAM rebuilt with the settled smoke imports and passed.

## Round 4: weights, the shared-memory fix, and wrapping as verified blocks (2026-10-02, Podman, VM on D:)

Changes since round 3:
- The run sandbox has a bounded `noexec` `/dev/shm` (approved proposal). Imports that cannot be installed here (`qgis`, `arcpy`) are reported and left out of the smoke import.
- Builds fetch each method's current weights. The Podman VM moved to D:, after C: filled up during round 3.

| repo | status | smoke import | weights | s | note |
|---|---|---|---|---|---|
| bowang-lab/MedSAM2 @332f30d | **built** | ok (18 modules) | MedSAM2 latest, CT lesion, MRI liver lesion, US heart (4 × 156 MB) | 1585 | 8 packages inferred from imports |
| weecology/DeepForest @be14411 | **built** | ok (13) | deepforest-tree (safetensors, 129 MB) | 1768 | `rasterio` now loads (full-image rebuild) |
| opengeos/segment-geospatial @0d7a4ac | **built** | ok (16) | — | 1255 | the repository's Dockerfile is not used; 3 packages inferred |

With MedSAM, TotalSegmentator and nnU-Net (round 3), **all six repositories rebuilt in rounds 3–4 now pass the smoke import**. Every pickle scan was safe.

### Wrapped as Canvas blocks and checked against the authors' own data

| block | L0 synthetic | L1 the authors' example | trust |
|---|---|---|---|
| MedSAM2 (`paper.2504-03600.method`) | skipped: needs a lesion prompt (declared with `NEEDS`) | Dice **0.919** against the ground-truth mask, with the authors' RECIST prompt (validation case) | example |
| DeepForest (`paper.weecology-deepforest.method`) | pass (no trees in noise) | precision **0.800**, recall **0.721** at IoU 0.4 against the authors' 61 annotated crowns on OSBS_029 | example |

An independent check on MedSAM2, outside the verification code, used the same adapter:
- the validation case gave Dice 0.923;
- on the six training cases, with prompts taken explicitly from the ground truth (the evaluation mode, never the default), Dice was 0.879, 0.727, 0.962, 0.774, 0.828 and 0.911, a mean of 0.847.

What the first attempts showed (DECISION-019):
- **MedSAM2:** the first wrap "ran" on the examples with Dice **0.000**. The adapter had made up a box over the middle of the image, because the examples carry no prompt. Adapters may no longer invent prompts.
- **DeepForest:**
  - it loaded its model by Hugging Face name, which needs the network; adapters now load the local weight folder and build the torchvision backbone without ImageNet weights, since the fine-tuned checkpoint replaces them;
  - a repair padded empty results with a fake 1×1 "tree" so that the synthetic check would pass. ARE now accepts an empty result on synthetic input, and adapters may not pad outputs.

**Proposals for the two remaining failures (2026-10-08, not applied):** `docs/proposals/2026-10-08-builder-known-patches-satmae.diff` (a reviewed patch table; the timm fix SatMAE needs) and `docs/proposals/2026-10-08-build-allowlist-openmmlab.diff` (OpenMMLab's wheel index on the build allowlist, and a rebuild that uses it for mmcv). Both pass the sandbox tests in a worktree; each needs a live build after approval.

## Round 5: hls-foundation-os builds (2026-10-30, Podman)

| repo | status | smoke import | s | what it took |
|---|---|---|---|---|
| NASA-IMPACT/hls-foundation-os | **built** | ok (10 modules) | 1579 | git → full image; mmcv failed on Python 3.11, so a rebuild on Python 3.9 with CPU torch 1.13.1 and OpenMMLab's wheel index; `import mmcv` installed as `mmcv-full>=1.3.13,<1.8.0`; opencv-python swapped for the headless build |

Three builder fixes were needed, found one per run:
1. **2026-10-08:** `cv2` failed on `libGL.so.1`, so the GUI opencv build is now swapped for the headless one. OpenMMLab's index page was also slower than pip's 15 s timeout; pip now gets 90 s when an extra wheel index is in use.
2. **2026-10-30, first run:** the main install was right, but packages the builder adds because the code imports them went to PyPI without the rebuild's settings. That brought in mmcv 2.2.0, which has no `mmcv.runner` and which mmseg 0.x rejects. Under the rebuild, those packages now get its pins, its wheel index and its package names (`mmcv-full` for `mmcv`).
3. **2026-10-30, second run:** built.
