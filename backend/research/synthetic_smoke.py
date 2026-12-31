"""Generate varied procedural fixtures for engineering tests only (not clinical data)."""
import argparse
import csv
from pathlib import Path
import cv2
import numpy as np
from backend.app.ai.generator import generate_procedural_fundus
from .train import TASKS, SPLITS

CASES = ["CASE_A_NORMAL", "CASE_B_MILD_DR", "CASE_C_MODERATE_DR", "CASE_D_SEVERE_DR", "CASE_E_PDR"]


def generate(root, n=6):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(17)
    with (root / "manifest.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["image", "patient_key", "split", "source", *TASKS])
        writer.writeheader()
        for split in SPLITS:
            for grade, case in enumerate(CASES):
                for i in range(n):
                    key = f"fixture-{split}-{grade}-{i}"
                    im, _ = generate_procedural_fundus(case, eye="OD" if i % 2 == 0 else "OS", size=384)
                    # Vary camera transforms; the underlying shapes are still shared.
                    rot = cv2.getRotationMatrix2D((192, 192), float(rng.uniform(-12, 12)), float(rng.uniform(.90, 1.05)))
                    im = cv2.warpAffine(im, rot, (384, 384))
                    im = np.clip(im.astype(np.float32) * rng.uniform(.8, 1.18) + rng.normal(0, 1.5, im.shape), 0, 255).astype(np.uint8)
                    name = key + ".png"
                    if not cv2.imwrite(str(root / name), im):
                        raise OSError("Failed writing fixture")
                    writer.writerow({"image": name, "patient_key": key, "split": split, "source": "PROCEDURAL_FIXTURE", "dr_grade": grade})
    return root / "manifest.csv"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--per-class-per-split", type=int, default=6)
    a = p.parse_args()
    print(generate(a.output, a.per_class_per_split))
