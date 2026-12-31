"""Offline local research inference from a trusted, matching training artifact."""
import argparse
import json
from pathlib import Path
import cv2
import torch
from .train import sha256, image_tensor, TASKS, SIZE
from backend.app.ai.quality import evaluate_image_quality


def predict(artifact_dir, image):
    root = Path(artifact_dir)
    card = json.loads((root / "model-card.json").read_text())
    if card.get("schema_version") != 1 or card.get("input_size") != SIZE or not card.get("tasks"):
        raise ValueError("Unsupported research model card")
    if any(t not in TASKS for t in card["tasks"]) or sha256(root / "edge.pt") != card["edge_sha256"]:
        raise ValueError("Model artifact mismatch")
    raw = cv2.imread(str(image))
    if raw is None or min(raw.shape[:2]) < 32:
        raise ValueError("Unreadable image")
    quality = evaluate_image_quality(raw)
    result = {"scope": card["scope"], "clinical_validation": "NOT_VALIDATED",
              "quality_score": quality["quality_score"], "quality_passed": quality["passed"],
              "outputs": {t: None for t in TASKS}, "warning": "Research-only probabilities; not clinical conclusions."}
    if not quality["passed"]:
        result["status"] = "WITHHELD_QUALITY"
        return result
    # TorchScript can contain executable code. Load only the operator's own trusted artifact.
    model = torch.jit.load(str(root / "edge.pt"), map_location="cpu").eval()
    with torch.no_grad():
        out = model(image_tensor(image).unsqueeze(0))
    for task, p in zip(card["tasks"], out):
        result["outputs"][task] = p[0].tolist()
    result["status"] = "EXPERIMENTAL_OUTPUT"
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--artifact", required=True)
    p.add_argument("--image", required=True)
    args = p.parse_args()
    print(json.dumps(predict(args.artifact, args.image), indent=2))
