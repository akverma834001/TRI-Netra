"""Reproducible RetinaMNIST+ research benchmark; no clinical use or automatic promotion.

Uses the official fixed splits; patient identifiers are not supplied in the NPZ,
so independent patient grouping cannot be verified. Models are selected on
validation only. The held-out test is accessed after selection is frozen.
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import torch
from torch import nn
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, cohen_kappa_score, f1_score, confusion_matrix, roc_auc_score
from sklearn.preprocessing import StandardScaler

from .train import fit_temperature, metrics

DATASOURCE = "RetinaMNIST+ 128x128 (MedMNIST v3.0; DeepDRiD)"
SOURCE_URL = "https://doi.org/10.5281/zenodo.10519652"
MD5 = "e48e916a24454daf90583d4e6efb1a18"
SPLITS = ("train", "val", "test")
CLASSES = np.arange(5)
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)


def dataset(path):
    raw = Path(path).read_bytes()
    if hashlib.md5(raw).hexdigest() != MD5:
        raise ValueError("File differs from official RetinaMNIST+ 128x128 archive")
    with np.load(path, allow_pickle=False) as f:
        result = {}
        for split, n in zip(SPLITS, (1080, 120, 400)):
            x, y = f[split + "_images"], f[split + "_labels"].reshape(-1)
            if x.shape != (n, 128, 128, 3) or x.dtype != np.uint8 or y.shape != (n,) or not np.isin(y, CLASSES).all():
                raise ValueError("Unexpected dataset format")
            result[split] = (x, y.astype(np.int64))
    # Reject byte-identical images spanning boundaries without fabricating patient keys.
    seen = {}
    for split, (x, _) in result.items():
        for image in x:
            digest = hashlib.sha256(image.tobytes()).hexdigest()
            if digest in seen and seen[digest] != split:
                raise ValueError("Duplicate image content across official splits")
            seen[digest] = split
    return result, hashlib.sha256(raw).hexdigest()


def backbone(name):
    from torchvision import models
    if name == "resnet18":
        weights = models.ResNet18_Weights.IMAGENET1K_V1
        model = models.resnet18(weights=weights)
        model.fc = nn.Identity()
    elif name == "efficientnet_b0":
        weights = models.EfficientNet_B0_Weights.IMAGENET1K_V1
        model = models.efficientnet_b0(weights=weights)
        model.classifier = nn.Identity()
    elif name == "densenet121":
        weights = models.DenseNet121_Weights.IMAGENET1K_V1
        model = models.densenet121(weights=weights)
        model.classifier = nn.Identity()
    elif name == "vit_b_16":
        weights = models.ViT_B_16_Weights.IMAGENET1K_V1
        model = models.vit_b_16(weights=weights)
        model.heads = nn.Identity()
    else:
        raise ValueError("Unsupported backbone")
    return model.eval()


def clahe_rgb(image):
    # Apply on luminance only; avoid manufacturing lesion labels.
    lab = cv2.cvtColor(image, cv2.COLOR_RGB2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


class Embedder(nn.Module):
    def __init__(self, model, size):
        super().__init__()
        self.model = model
        self.size = size
        self.register_buffer("mean", torch.tensor(MEAN).view(1,3,1,1))
        self.register_buffer("std", torch.tensor(STD).view(1,3,1,1))

    def forward(self, x):
        if self.size != 128:
            x = nn.functional.interpolate(x, size=(self.size, self.size), mode="bilinear", align_corners=False)
        return self.model((x - self.mean) / self.std)


def embed(name, model, images, device, batch=32):
    # Apply the same transforms to train/validation/test. Flip and luminance
    # normalization are explicit views; no test labels used in feature extraction.
    raw = images
    enhanced = np.stack([clahe_rgb(x) for x in images])
    all_views = []
    encoder = Embedder(model, 224 if name == "vit_b_16" else 128).to(device).eval()
    with torch.inference_mode():
        for view in (raw, enhanced):
            features = []
            for i in range(0, len(view), batch):
                x = torch.from_numpy(view[i:i+batch].transpose(0,3,1,2).copy()).to(device, dtype=torch.float32) / 255.0
                native = encoder(x)
                flipped = encoder(x.flip(-1))
                features.append(torch.stack((native, flipped), dim=1).cpu().numpy())
            all_views.append(np.concatenate(features))
    # Concatenate raw and enhanced representation for each orientation.
    return np.concatenate(all_views, axis=2)


def selection_score(labels, probs):
    p = probs.argmax(axis=1)
    return float((f1_score(labels,p,average="macro",zero_division=0)+cohen_kappa_score(labels,p,weights="quadratic"))/2)


def softmax(z):
    a = np.exp(z - z.max(axis=-1,keepdims=True))
    return a/a.sum(axis=-1,keepdims=True)


class Candidate:
    def __init__(self, name, mode, scaler, classifier, val_logits, score, c, balance):
        self.name, self.mode, self.scaler, self.classifier = name, mode, scaler, classifier
        self.val_logits, self.score, self.c, self.balance = val_logits, score, c, balance

    def logits(self, views):
        x = self.scaler.transform(views.reshape(-1,views.shape[-1]))
        z = self.classifier.decision_function(x).reshape(len(views),2,5)
        return z.mean(axis=1)


def tune(name, train, y, val, vy):
    # Selection uses validation only; labels are duplicated across augmentation views.
    n = train.shape[-1]
    train_flat = train.reshape(-1,n)
    scaler = StandardScaler().fit(train_flat)
    x = scaler.transform(train_flat)
    vx = scaler.transform(val.reshape(-1,n))
    targets = np.repeat(y,2)
    best = None
    for c in (0.01, 0.1, 1.0):
        for balance in (None, "balanced"):
            clf = LogisticRegression(C=c, class_weight=balance, max_iter=500, random_state=43)
            clf.fit(x,targets)
            logits = clf.decision_function(vx).reshape(len(vy),2,5).mean(axis=1)
            score = selection_score(vy,softmax(logits))
            if best is None or score > best.score:
                best = Candidate(name,"raw+clahe, horizontal flip",scaler,clf,logits,score,c,balance)
    return best


def evaluate(z, y, temperature):
    p = softmax(z/temperature)
    pred = p.argmax(axis=1)
    m = metrics(torch.tensor(z,dtype=torch.float32),torch.tensor(y),temperature)
    m.update(macro_f1=float(f1_score(y,pred,average="macro",zero_division=0)),
             quadratic_weighted_kappa=float(cohen_kappa_score(y,pred,weights="quadratic")),
             balanced_accuracy=float(balanced_accuracy_score(y,pred)))
    # Research endpoint only: threshold is chosen a priori, not tuned on test.
    binary = y>=2
    score = p[:,2:].sum(axis=1)
    guess = score>=.5
    tn, fp, fn, tp = confusion_matrix(binary,guess,labels=[False, True]).ravel()
    rng = np.random.default_rng(43)
    boot = [(pred[idx]==y[idx]).mean() for idx in (rng.integers(0,len(y),len(y)) for _ in range(2000))]
    m["image_level_accuracy_ci95"] = [float(v) for v in np.quantile(boot,[.025,.975])]
    m["referable_grade_2_plus_research"] = {"threshold":.5,"sensitivity":float(tp/(tp+fn)),"specificity":float(tn/(tn+fp)),
        "auroc":float(roc_auc_score(binary,score)),"confusion_matrix":[[int(tn),int(fp)],[int(fn),int(tp)]]}
    # Confidence-based abstention, threshold reported as an exploratory fixed rule.
    keep = p.max(axis=1)>=.70
    m["abstention_experiment"]={"threshold":.70,"coverage":float(keep.mean()),
       "accuracy_among_assessed":float((pred[keep]==y[keep]).mean()) if keep.any() else None,
       "correct_fraction_all":float(((pred==y)&keep).mean())}
    return m


class ExportedHead(nn.Module):
    def __init__(self, model, candidate):
        super().__init__()
        self.encoder = Embedder(model,224 if candidate.name=="vit_b_16" else 128)
        self.register_buffer("mean",torch.as_tensor(candidate.scaler.mean_,dtype=torch.float32))
        self.register_buffer("scale",torch.as_tensor(candidate.scaler.scale_,dtype=torch.float32))
        self.register_buffer("weight",torch.as_tensor(candidate.classifier.coef_,dtype=torch.float32))
        self.register_buffer("bias",torch.as_tensor(candidate.classifier.intercept_,dtype=torch.float32))

    def forward(self, raw, enhanced):
        z1 = torch.cat((self.encoder(raw), self.encoder(enhanced)),dim=1)
        z2 = torch.cat((self.encoder(raw.flip(-1)), self.encoder(enhanced.flip(-1))),dim=1)
        z = ((z1+z2)*.5-self.mean)/self.scale
        return nn.functional.linear(z,self.weight,self.bias)


class ExportedBenchmark(nn.Module):
    def __init__(self, heads, weights, temperature):
        super().__init__()
        self.heads=nn.ModuleList(heads)
        self.register_buffer("weights",torch.tensor(weights,dtype=torch.float32))
        self.register_buffer("temperature",torch.tensor(float(temperature)))

    def forward(self, raw, enhanced):
        logits = torch.stack([h(raw,enhanced) for h in self.heads],dim=0)
        return ((logits*self.weights[:,None,None]).sum(dim=0)/self.temperature).softmax(dim=1)


def run(path, output, models, threads=6, device="cpu"):
    torch.manual_seed(43)
    np.random.seed(43)
    torch.set_num_threads(threads)
    cv2.setNumThreads(1)
    torch.backends.mkldnn.enabled=True
    data, digest = dataset(path)
    train, y = data["train"]; val, vy = data["val"]
    results=[]
    for name in models:
        print(f"Extracting {name} training and validation features",flush=True)
        model=backbone(name)
        tf=embed(name,model,train,device)
        vf=embed(name,model,val,device)
        best=tune(name,tf,y,vf,vy)
        print(f"Validation {name}: selection score {best.score:.4f}, accuracy {accuracy_score(vy,best.val_logits.argmax(axis=1)):.4f}",flush=True)
        results.append(best)
        del model,tf,vf
    # Freeze candidate and ensemble choice using ONLY validation.
    combinations=[([c],[1.0],c.val_logits,c.score) for c in results]
    if len(results)>1:
        for ratio in (.25,.5,.75):
            a,b=sorted(results,key=lambda c:c.score,reverse=True)[:2]
            z=a.val_logits*ratio+b.val_logits*(1-ratio)
            combinations.append(([a,b],[ratio,1-ratio],z,selection_score(vy,softmax(z))))
    selected,weights,val_logits,score=max(combinations,key=lambda x:x[3])
    temperature=fit_temperature(torch.tensor(val_logits,dtype=torch.float32),torch.tensor(vy))
    print(f"Frozen selection: {[c.name for c in selected]} {weights}; calibration T={temperature:.3f}",flush=True)
    # Only after freezing model selection and calibration do we infer the held-out test.
    test, ty=data["test"]
    test_logits=0
    heads=[]
    for c,w in zip(selected,weights):
        model=backbone(c.name)
        tf=embed(c.name,model,test,device)
        test_logits += w*c.logits(tf)
        heads.append(ExportedHead(model.cpu(),c))
    report=evaluate(test_logits,ty,temperature)
    print(f"Held-out test: {report['accuracy']:.4f} accuracy, {report['macro_f1']:.4f} macro F1, {report['quadratic_weighted_kappa']:.4f} QWK",flush=True)
    out=Path(output);out.mkdir(parents=True,exist_ok=True)
    module=ExportedBenchmark(heads,weights,temperature).eval()
    scripted=torch.jit.trace(module,(torch.zeros(1,3,128,128),torch.zeros(1,3,128,128)),strict=True)
    artifact=out/"retinamnist-research.pt"
    scripted.save(str(artifact))
    # Verify saved checkpoint produces the same probabilities for an actual held-out image.
    reload=torch.jit.load(str(artifact),map_location="cpu").eval()
    raw=torch.from_numpy(test[:2].transpose(0,3,1,2).copy()).float()/255
    enhanced=torch.from_numpy(np.stack([clahe_rgb(x) for x in test[:2]]).transpose(0,3,1,2).copy()).float()/255
    with torch.inference_mode(): actual=reload(raw,enhanced).numpy()
    expected=softmax(test_logits[:2]/temperature)
    if not np.allclose(actual,expected,atol=2e-4,rtol=2e-4): raise RuntimeError("Export parity failed")
    card={"schema_version":3,"scope":"PUBLIC_BENCHMARK_RESEARCH","clinical_validation":"NOT_VALIDATED","deployment":"NOT_PROMOTED_TO_SCREENING",
          "created_at":datetime.now(timezone.utc).isoformat(),"dataset":DATASOURCE,"dataset_url":SOURCE_URL,"dataset_license":"CC BY 4.0",
          "dataset_sha256":digest,"patient_disjoint":"NOT_VERIFIABLE_FROM_NPZ","external_validation":"NOT_PERFORMED",
          "split_counts":{"train":len(y),"validation":len(vy),"test":len(ty)},
          "pretraining":"ImageNet; frozen feature extractors, tuned regularized linear severity heads",
          "validation_selection_metric":"mean of macro-F1 and quadratic weighted kappa",
          "validation_candidates":[{"model":c.name,"validation_accuracy":float(accuracy_score(vy,c.val_logits.argmax(axis=1))),
              "selection_score":c.score,"C":c.c,"class_weight":c.balance} for c in results],
          "selected_models":[c.name for c in selected],"ensemble_weights":weights,"temperature":temperature,
          "calibration_note":"Temperature selected on same official validation split used for model selection; not an independent calibration cohort.",
          "test_metrics":report,"artifact_bytes":artifact.stat().st_size,"artifact_sha256":hashlib.sha256(artifact.read_bytes()).hexdigest(),
          "export_parity_verified":True,
          "warning":"128x128 single-source retrospective benchmark; no clinical accuracy, independent validation, patient-level CI or disease-specific multi-disease readiness inferred."}
    (out/"benchmark-card.json").write_text(json.dumps(card,indent=2,allow_nan=False)+"\n")
    print(json.dumps(card,indent=2),flush=True)
    return card


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--npz",required=True);p.add_argument("--output",required=True)
    p.add_argument("--models",nargs="+",default=["resnet18","efficientnet_b0"],choices=["resnet18","efficientnet_b0","densenet121","vit_b_16"])
    p.add_argument("--threads",type=int,default=6);p.add_argument("--device",choices=["cpu","cuda"],default="cpu")
    a=p.parse_args()
    run(a.npz,a.output,list(dict.fromkeys(a.models)),a.threads,a.device)
