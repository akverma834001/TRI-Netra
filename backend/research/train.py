"""Local, consented retinal research training. No downloads or patient identifiers in artifacts.

The compact image-only model is separate from the existing SEE/UNDERSTAND/ACT
fusion model. It must never be promoted into screening automatically.
"""
import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import torch
from scipy.stats import rankdata
from torch import nn
from torch.nn import functional as F
from torch.utils.data import Dataset, DataLoader

TASKS = {"dr_grade": 5, "glaucoma": 2, "amd": 2, "hypertensive_retinopathy": 2}
SPLITS = ("train", "calibration", "test")
SIZE = 96


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_manifest(path, root):
    root = Path(root).resolve()
    rows, people, images = [], {}, {}
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not {"image", "patient_key", "split", "source", *TASKS}.issubset(reader.fieldnames or []):
            raise ValueError("Manifest must include image, patient_key, split, source and all four task columns")
        for row in reader:
            file = (root / row["image"]).resolve()
            if not file.is_relative_to(root) or not file.is_file():
                raise ValueError("Image paths must resolve to files inside the dataset root")
            person, split, source = (row[k].strip() for k in ("patient_key", "split", "source"))
            if not person or not source or split not in SPLITS:
                raise ValueError("Each row needs a pseudonymous patient key, source and explicit split")
            if people.setdefault(person, split) != split:
                raise ValueError("Patient leakage across splits")
            digest = sha256(file)
            if digest in images:
                raise ValueError("Duplicate image content in manifest")
            images[digest] = split
            labels = {}
            for key, n in TASKS.items():
                value = row[key].strip()
                labels[key] = -1 if not value else int(value)
                if value and labels[key] not in range(n):
                    raise ValueError(f"Invalid label for {key}")
            if all(value < 0 for value in labels.values()):
                raise ValueError("Unlabelled rows are not training examples")
            rows.append({"file": file, "split": split, "source": source, "labels": labels, "sha256": digest})
    enabled = []
    for task, classes in TASKS.items():
        if not any(row["labels"][task] >= 0 for row in rows):
            continue
        for split in SPLITS:
            observed = {r["labels"][task] for r in rows if r["split"] == split and r["labels"][task] >= 0}
            if observed != set(range(classes)):
                raise ValueError(f"{task} needs every class in {split}; leave an unavailable task blank throughout")
        enabled.append(task)
    if not enabled:
        raise ValueError("No eligible task")
    return rows, enabled


def image_tensor(path):
    im = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if im is None or min(im.shape[:2]) < 32:
        raise ValueError("Unreadable or too-small training image")
    im = cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2RGB), (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    return torch.from_numpy(im.transpose(2, 0, 1).copy()).float() / 255.0


class RetinaDataset(Dataset):
    def __init__(self, rows, split, tasks):
        self.rows = [r for r in rows if r["split"] == split]
        self.tasks = tasks

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        r = self.rows[index]
        return image_tensor(r["file"]), torch.tensor([r["labels"][k] for k in self.tasks])


class CompactRetinaNet(nn.Module):
    def __init__(self, tasks):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(3, 16, 5, stride=2, padding=2), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(16, 32, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(32, 64, 3, padding=1), nn.ReLU(), nn.AdaptiveAvgPool2d((3, 3)),
            nn.Flatten(), nn.Linear(576, 64), nn.ReLU()
        )
        self.heads = nn.ModuleList([nn.Linear(64, TASKS[t]) for t in tasks])

    def forward(self, image):
        z = self.features(image)
        return [head(z) for head in self.heads]


def collect(model, loader, tasks):
    model.eval()
    logits, labels = {t: [] for t in tasks}, {t: [] for t in tasks}
    with torch.no_grad():
        for x, y in loader:
            for i, out in enumerate(model(x)):
                valid = y[:, i] >= 0
                logits[tasks[i]].append(out[valid])
                labels[tasks[i]].append(y[valid, i])
    return {t: (torch.cat(logits[t]), torch.cat(labels[t])) for t in tasks}


def fit_temperature(logits, labels):
    # Calibrate on calibration split only, bounded grid; include identity.
    candidates = sorted({1.0, *np.geomspace(0.25, 8.0, 41).tolist()})
    return float(min(candidates, key=lambda t: F.cross_entropy(logits / t, labels).item()))


def metrics(logits, labels, temperature):
    probabilities = (logits / temperature).softmax(dim=1).numpy()
    y = labels.numpy()
    pred = probabilities.argmax(axis=1)
    n, c = probabilities.shape
    cm = np.zeros((c, c), dtype=int)
    np.add.at(cm, (y, pred), 1)
    recalls, aucs = [], []
    for k in range(c):
        positive = y == k
        p, neg = int(positive.sum()), int((~positive).sum())
        recalls.append(float(cm[k, k] / p) if p else None)
        ranks = rankdata(probabilities[:, k])
        aucs.append(float((ranks[positive].sum() - p * (p + 1) / 2) / (p * neg)) if p and neg else None)
    conf = probabilities.max(axis=1)
    ece = 0.0
    for i in range(10):
        mask = (conf >= i / 10) & (conf < (i + 1) / 10 if i < 9 else conf <= 1)
        if mask.any():
            ece += float(mask.mean() * abs((pred[mask] == y[mask]).mean() - conf[mask].mean()))
    return {
        "count": n, "class_counts": cm.sum(axis=1).tolist(), "accuracy": float((pred == y).mean()),
        "macro_recall": float(np.mean([r for r in recalls if r is not None])),
        "ovr_auroc": float(np.mean([a for a in aucs if a is not None])),
        "per_class_recall": recalls, "per_class_auroc": aucs, "confusion_matrix": cm.tolist(),
        "ece_10_bins": ece, "brier": float(np.mean(np.sum((probabilities - np.eye(c)[y]) ** 2, axis=1))),
        "nll": float(F.cross_entropy(logits / temperature, labels).item())
    }


class CalibratedEdge(nn.Module):
    def __init__(self, model, temperatures):
        super().__init__()
        self.model = model
        self.register_buffer("temperatures", torch.tensor(temperatures))

    def forward(self, x):
        return tuple((out / self.temperatures[i]).softmax(dim=1) for i, out in enumerate(self.model(x)))


def train(manifest, root, output, scope, epochs=5, seed=42):
    if scope not in {"synthetic_smoke", "authorized_research"} or epochs < 1:
        raise ValueError("Select a valid data scope and positive epoch count")
    rows, tasks = load_manifest(manifest, root)
    torch.manual_seed(seed)
    torch.set_num_threads(min(4, torch.get_num_threads()))
    model = CompactRetinaNet(tasks)
    loaders = {s: DataLoader(RetinaDataset(rows, s, tasks), batch_size=16, shuffle=s == "train") for s in SPLITS}
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001)
    losses = []
    for _ in range(epochs):
        model.train()
        batch_losses = []
        for x, targets in loaders["train"]:
            terms = []
            for i, out in enumerate(model(x)):
                valid = targets[:, i] >= 0
                if valid.any():
                    terms.append(F.cross_entropy(out[valid], targets[valid, i]))
            if not terms:
                continue
            loss = torch.stack(terms).mean()
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            batch_losses.append(float(loss.detach()))
        losses.append(float(np.mean(batch_losses)))
    calibration = collect(model, loaders["calibration"], tasks)
    temperatures = {t: fit_temperature(*calibration[t]) for t in tasks}
    testing = collect(model, loaders["test"], tasks)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    model.eval()
    edge = CalibratedEdge(model, [temperatures[t] for t in tasks]).eval()
    traced = torch.jit.trace(edge, torch.zeros(1, 3, SIZE, SIZE), strict=True)
    traced.save(str(output / "edge.pt"))
    torch.save(model.state_dict(), output / "weights.pt")
    result = {
        "schema_version": 1, "model": "CompactRetinaNet", "scope": scope,
        "clinical_validation": "NOT_VALIDATED", "deployment": "LOCAL_RESEARCH_ONLY",
        "created_at": datetime.now(timezone.utc).isoformat(), "seed": seed, "epochs": epochs,
        "manifest_sha256": sha256(manifest),
        "image_content_sha256": hashlib.sha256("".join(sorted(r["sha256"] for r in rows)).encode()).hexdigest(),
        "edge_sha256": sha256(output / "edge.pt"),
        "input_size": SIZE, "tasks": tasks, "temperatures": temperatures, "losses": losses,
        "split_counts": {s: len(loaders[s].dataset) for s in SPLITS},
        "sources": sorted({r["source"] for r in rows}),
        "architecture_parameters": sum(p.numel() for p in model.parameters()),
        "test_metrics": {t: metrics(*testing[t], temperatures[t]) for t in tasks},
        "warning": "Research experiment; metrics are not clinical validation. Synthetic smoke data do not establish generalization."
    }
    (output / "model-card.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", required=True, type=Path)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--scope", required=True, choices=["synthetic_smoke", "authorized_research"])
    p.add_argument("--confirm-authorized-data", action="store_true")
    p.add_argument("--epochs", type=int, default=5)
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()
    if a.scope == "authorized_research" and not a.confirm_authorized_data:
        p.error("Confirm rights, de-identification, consent/governance and independent splits before training.")
    print(json.dumps(train(a.manifest, a.root, a.output, a.scope, a.epochs, a.seed), indent=2))


if __name__ == "__main__":
    main()
