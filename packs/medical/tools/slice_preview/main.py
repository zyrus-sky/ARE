"""Orthogonal-slice or montage previews of NIfTI volumes, with optional label overlays (RAS orientation)."""

from pathlib import Path

import nibabel as nib
import numpy as np
from are_io import IN, files, out_dir, params, run
from PIL import Image

WINDOWS = {"soft_tissue": (40, 400), "lung": (-600, 1500), "bone": (400, 1800), "brain": (40, 80)}
NIFTI = (".nii", ".nii.gz")


def name_of(path: Path) -> str:
    for s in NIFTI:
        if path.name.endswith(s):
            return path.name[: -len(s)]
    return path.stem


def window(vol: np.ndarray, kind: str) -> np.ndarray:
    if kind in WINDOWS:
        c, w = WINDOWS[kind]
        lo, hi = c - w / 2, c + w / 2
    else:
        lo, hi = np.percentile(vol, [1, 99])
    return (np.clip((vol - lo) / max(hi - lo, 1e-6), 0, 1) * 255).astype(np.uint8)


def colours(n: int) -> np.ndarray:
    rng = np.random.default_rng(3)
    pal = rng.integers(70, 256, size=(n + 1, 3)).astype(np.float32)
    pal[0] = 0
    return pal


def overlay(gray: np.ndarray, labels: np.ndarray | None, alpha: float) -> Image.Image:
    rgb = np.repeat(gray[..., None], 3, axis=2).astype(np.float32)
    if labels is not None and labels.any():
        pal = colours(int(labels.max()))
        lab = labels.astype(int)
        m = lab > 0
        rgb[m] = (1 - alpha) * rgb[m] + alpha * pal[lab[m]]
    return Image.fromarray(rgb.clip(0, 255).astype(np.uint8))


def planes(vol: np.ndarray, lab: np.ndarray | None) -> list[tuple[np.ndarray, np.ndarray | None]]:
    x, y, z = (s // 2 for s in vol.shape[:3])
    take = [lambda a: a[:, :, z], lambda a: a[:, y, :], lambda a: a[x, :, :]]   # axial, coronal, sagittal
    return [(np.rot90(f(vol)), np.rot90(f(lab)) if lab is not None else None) for f in take]


def main() -> None:
    p = params()
    masks = {name_of(f): f for f in files("masks", NIFTI)} if (IN / "masks").is_dir() else {}
    out = out_dir("previews")
    count = 0
    for f in files("volumes", NIFTI):
        img = nib.as_closest_canonical(nib.load(str(f)))
        vol = np.asanyarray(img.dataobj, dtype=np.float32)
        if vol.ndim == 4:
            vol = vol[..., 0]
        lab = None
        if name_of(f) in masks:
            lab_img = nib.as_closest_canonical(nib.load(str(masks[name_of(f)])))
            lab = np.asanyarray(lab_img.dataobj).astype(np.int32)
            if lab.shape != vol.shape:
                print(f"{f.name}: mask shape {lab.shape} differs from the scan {vol.shape}; drawn without overlay")
                lab = None
        g = window(vol, p.get("window") or "auto")
        alpha = float(p.get("opacity") if p.get("opacity") is not None else 0.45)
        if (p.get("layout") or "three_planes") == "axial_montage":
            idx = np.linspace(vol.shape[2] * 0.1, vol.shape[2] * 0.9, 12).astype(int)
            tiles = [overlay(np.rot90(g[:, :, i]), np.rot90(lab[:, :, i]) if lab is not None else None, alpha) for i in idx]
            w, h = tiles[0].size
            sheet = Image.new("RGB", (w * 4, h * 3))
            for k, t in enumerate(tiles):
                sheet.paste(t, ((k % 4) * w, (k // 4) * h))
            sheet.save(out / f"{name_of(f)}_montage.png")
            count += 1
        else:
            for view, (gs, ls) in zip(("axial", "coronal", "sagittal"), planes(g, lab)):
                overlay(gs, ls, alpha).save(out / f"{name_of(f)}_{view}.png")
                count += 1
    print(f"{count} preview image(s)")


if __name__ == "__main__":
    run(main)
