"""High-resolution five-grade research benchmark; never used for screening.

RetinaMNIST+ 224 WebP re-encoding, original fixed split. Train/validation select
the entire candidate and calibration. The test images and labels are loaded
only after the selection lock has been written. This is a repeat benchmark,
not an independent patient cohort. No cases or grades are excluded.
"""
import argparse
import hashlib
import itertools
import json
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import torch
from torch import nn
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score, cohen_kappa_score, recall_score
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
from safetensors.torch import load_file
import timm

from .benchmark import MEAN, STD, clahe_rgb, evaluate
from .train import fit_temperature

SEED = 79
DATA_REPO = "https://huggingface.co/datasets/danjacobellis/retinamnist_224"
DATA_DOI = "https://doi.org/10.5281/zenodo.10519652"
PARQUET_SHA = {
    "train": "59bdb895b2c8285d440b3ff1566a33bccc3c68fc8599e963c957d760164e14b8",
    "validation": "2b055c33046e2714b1b83cbcd5e6d30279d31b9c2eda7f1023d64441b79cc285",
    "test": "70d97d0b1a1e4c4e618a621f34ec9d656e7fc6a5380da79f7810852995a8f06a",
}
COUNTS = {"train": 1080, "validation": 120, "test": 400}
SOURCES = {
    "resnet18": "914fceeef5e741d4d6ccb81535239412989a302d63e75c83850570e63ef50ee2",
    "efficientnet_b2": "8ec13cd74c1d40ac18bd0c5c7e29946fe8ed5114a11396d9cfdad3b6db4112ad",
    "vit_small_patch14_dinov2": "9ed3087335267e12d76ab730b2b829ca34885d4c3f7ea61d27f9eff7797b212f",
}


def digest(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def load_split(root, split, seen):
    import pyarrow.parquet as pq
    file = Path(root) / f"{split}.parquet"
    if digest(file) != PARQUET_SHA[split]:
        raise ValueError(f"Unverified {split} archive")
    table = pq.read_table(file, columns=["path", "label", "image"])
    if len(table) != COUNTS[split]:
        raise ValueError("Incorrect image count")
    images, labels = [], []
    for row in table.to_pylist():
        data = row["image"]["bytes"]
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        label = row["label"]
        if image is None or image.shape != (224, 224, 3) or len(label) != 1 or label[0] not in range(5):
            raise ValueError("Invalid image or grade")
        image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        h = hashlib.sha256(image.tobytes()).hexdigest()
        if h in seen and seen[h] != split:
            raise ValueError("Duplicate image content spanning official splits")
        seen[h] = split
        images.append(image); labels.append(label[0])
    if set(labels) != set(range(5)):
        raise ValueError("Every grade must occur in each split")
    return np.asarray(images), np.asarray(labels, dtype=np.int64)


class Encoder(nn.Module):
    """Use source retinal severity score and domain features, not ImageNet labels."""
    def __init__(self, name, weights):
        super().__init__()
        path = Path(weights) / f"{name}-retina.safetensors"
        if digest(path) != SOURCES[name]:
            raise ValueError(f"Weight integrity mismatch: {name}")
        options = {"img_size": 504, "dynamic_img_size": True} if name.startswith("vit") else {}
        self.net = timm.create_model(name, pretrained=False, num_classes=1, **options)
        self.net.load_state_dict(load_file(str(path)), strict=True)
        self.register_buffer("mean", torch.tensor(MEAN).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor(STD).view(1, 3, 1, 1))

    def single(self, x):
        f = self.net.forward_head(self.net.forward_features((x-self.mean)/self.std), pre_logits=True)
        return f, self.net.get_classifier()(f)

    def forward(self, raw, enhanced):
        a, u = self.single(raw)
        b, v = self.single(raw.flip(-1))
        c, w = self.single(enhanced)
        # Preserve raw and contrast views separately. Last two columns are the
        # pretrained grade score; a one-dimensional source-score-only head is
        # also compared to richer embeddings on validation.
        return torch.cat(((a+b)*.5, c, (u+v)*.5, w), dim=1)


def extract(model, images, batch=32):
    rows = []
    with torch.inference_mode():
        for i in range(0, len(images), batch):
            a = images[i:i+batch]
            b = np.stack([clahe_rgb(x) for x in a])
            raw = (torch.from_numpy(a.transpose(0,3,1,2).copy()).float()/255).contiguous(memory_format=torch.channels_last)
            enhanced = (torch.from_numpy(b.transpose(0,3,1,2).copy()).float()/255).contiguous(memory_format=torch.channels_last)
            rows.append(model(raw, enhanced).numpy())
            if (i // batch + 1) % 10 == 0:
                print(f"  extracted {min(i+batch,len(images))}/{len(images)}", flush=True)
    return np.concatenate(rows)


def score(p, y):
    a = float(accuracy_score(y, p.argmax(1)))
    f = float(f1_score(y, p.argmax(1), average="macro", zero_division=0))
    k = float(cohen_kappa_score(y, p.argmax(1), weights="quadratic"))
    return {"accuracy":a, "macro_f1":f, "quadratic_weighted_kappa":k,
            "per_grade_recall":recall_score(y,p.argmax(1),labels=range(5),average=None,zero_division=0).tolist()}


def order(p,y):
    m = score(p,y)
    # Penalize a model that sacrifices rare grades for easier majority cases.
    return (m["accuracy"] + .5*m["macro_f1"] + .2*m["quadratic_weighted_kappa"],
            m["accuracy"], m["macro_f1"])


class Head(nn.Module):
    def __init__(self, scaler, coefs, biases, kind, indices):
        super().__init__()
        for key, val in (("mean",scaler.mean_),("scale",scaler.scale_),("w",coefs),("b",biases)):
            self.register_buffer(key, torch.as_tensor(val, dtype=torch.float32))
        self.register_buffer("indices",torch.tensor(indices,dtype=torch.long))
        self.register_buffer("temperature",torch.tensor(1.))
        self.ordinal = kind == "ordinal"

    def forward(self, f):
        z=nn.functional.linear((f.index_select(1,self.indices)-self.mean)/self.scale,self.w,self.b)
        if self.ordinal:
            # P(Y > k), corrected to be monotonic before class differencing.
            q=torch.cummin(z.sigmoid(),1).values
            p=torch.cat((1-q[:,:1],q[:,:-1]-q[:,1:],q[:,-1:]),1).clamp_min(1e-7)
            z=p.log()
        return (z/self.temperature).softmax(1)


def fit_head(tx, vx, y, vy, indices, selection_order=order):
    scaler = StandardScaler().fit(tx[:,indices])
    a,b = scaler.transform(tx[:,indices]),scaler.transform(vx[:,indices])
    best = None
    for kind in ("multiclass","ordinal"):
        for c,w in itertools.product((.003,.03,.3,3.),(None,"balanced")):
            kw={"C":c,"class_weight":w,"max_iter":300,"random_state":SEED}
            if kind == "multiclass":
                m=LogisticRegression(**kw).fit(a,y); coef, bias=m.coef_,m.intercept_
            else:
                models=[LogisticRegression(**kw).fit(a,y>k) for k in range(4)]
                coef=np.concatenate([m.coef_ for m in models])
                bias=np.concatenate([m.intercept_ for m in models])
            head=Head(scaler,coef,bias,kind,indices).eval()
            with torch.inference_mode(): p=head(torch.tensor(vx,dtype=torch.float32)).numpy()
            key=selection_order(p,vy)
            if best is None or key>best[0]:
                best=(key,head,p,{"kind":kind,"C":c,"class_weight":w})
    _,h,p,info=best
    temp=fit_temperature(torch.tensor(np.log(p.clip(1e-7)),dtype=torch.float32),torch.tensor(vy))
    h.temperature.fill_(float(temp))
    with torch.inference_mode(): p=h(torch.tensor(vx,dtype=torch.float32)).numpy()
    return h,p,{**info,"temperature":temp}


def exact_order(p,y):
    m=score(p,y)
    return (m["accuracy"],m["macro_f1"],m["quadratic_weighted_kappa"])


class NonlinearHead(nn.Module):
    """Small regularized ordinal-aware classifier on frozen domain embeddings."""
    def __init__(self,scaler,indices):
        super().__init__()
        self.register_buffer("mean",torch.as_tensor(scaler.mean_,dtype=torch.float32))
        self.register_buffer("scale",torch.as_tensor(scaler.scale_,dtype=torch.float32))
        self.register_buffer("indices",torch.tensor(indices,dtype=torch.long))
        self.register_buffer("temperature",torch.tensor(1.))
        self.layers=nn.Sequential(nn.Linear(len(indices),128),nn.LayerNorm(128),nn.GELU(),
                                  nn.Dropout(.35),nn.Linear(128,5))

    def logits(self,f):
        return self.layers((f.index_select(1,self.indices)-self.mean)/self.scale)

    def forward(self,f):
        return (self.logits(f)/self.temperature).softmax(1)


def fit_mlp(tx,vx,y,vy,indices):
    torch.manual_seed(SEED)
    scaler=StandardScaler().fit(tx[:,indices])
    h=NonlinearHead(scaler,indices)
    opt=torch.optim.AdamW(h.parameters(),lr=.001,weight_decay=.02)
    a,b=torch.as_tensor(tx,dtype=torch.float32),torch.as_tensor(vx,dtype=torch.float32)
    target=torch.as_tensor(y,dtype=torch.long)
    classes=torch.arange(5,dtype=torch.float32)
    best=None;stale=0
    for epoch in range(60):
        h.train()
        for ix in torch.randperm(len(a)).split(64):
            z=h.logits(a[ix]);g=target[ix]
            loss=nn.functional.cross_entropy(z,g)+.15*(z.softmax(1)*(classes[None,:]-g[:,None]).abs()/4).sum(1).mean()
            opt.zero_grad(set_to_none=True);loss.backward();opt.step()
        h.eval()
        with torch.inference_mode():p=h(b).numpy()
        key=exact_order(p,vy)
        if best is None or key>best[0]:
            best=(key,{k:v.detach().clone() for k,v in h.state_dict().items()},epoch+1)
            stale=0
        else:stale+=1
        if stale>=10:break
    h.load_state_dict(best[1]);h.eval()
    with torch.inference_mode(): z=h.logits(b)
    t=fit_temperature(z,torch.as_tensor(vy,dtype=torch.long))
    h.temperature.fill_(t)
    with torch.inference_mode():p=h(b).numpy()
    return h,p,{"kind":"ordinal_regularized_mlp","hidden":128,"dropout":.35,"weight_decay":.02,
                "ordinal_penalty":.15,"best_epoch":best[2],"epochs_run":epoch+1,"temperature":t}


def fit_or_restore(tx,vx,y,vy,indices,name,kind,selection_order,cache_dir):
    """Cache development-only candidate heads; never cache a test outcome.

    Bind to exact feature/label bytes, the candidate implementation, runtime and
    feature indices so a restart cannot silently reuse an incompatible head.
    """
    if cache_dir is None:
        return fit_mlp(tx,vx,y,vy,indices) if kind=="mlp" else fit_head(tx,vx,y,vy,indices,selection_order)
    import sklearn
    from types import SimpleNamespace
    hsh=hashlib.sha256()
    key={"candidate":name,"kind":kind,"indices":indices,"seed":SEED,
         "order":selection_order.__name__,"code_sha256":digest(__file__),
         "torch":str(torch.__version__),"sklearn":sklearn.__version__,"numpy":np.__version__}
    hsh.update(json.dumps(key,sort_keys=True,separators=(",",":")).encode())
    for arr in (tx[:,indices],vx[:,indices],y,vy):
        a=np.ascontiguousarray(arr)
        hsh.update(str(a.shape).encode());hsh.update(a.dtype.str.encode());hsh.update(a.tobytes())
    token=hsh.hexdigest()
    cache_dir=Path(cache_dir);cache_dir.mkdir(parents=True,exist_ok=True)
    path=cache_dir/(token+".pt")
    if path.exists():
        payload=torch.load(path,map_location="cpu",weights_only=True)
        if payload["token"]!=token:raise ValueError("Head checkpoint mismatch")
        state,info=payload["state"],payload["info"]
        scaler=SimpleNamespace(mean_=state["mean"].numpy(),scale_=state["scale"].numpy())
        if kind=="mlp":head=NonlinearHead(scaler,indices)
        else:head=Head(scaler,state["w"],state["b"],info["kind"],indices)
        head.load_state_dict(state,strict=True);head.eval()
        with torch.inference_mode():p=head(torch.as_tensor(vx,dtype=torch.float32)).numpy()
        if p.shape!=(len(vy),5) or not np.isfinite(p).all() or not np.allclose(p.sum(1),1.,atol=1e-5):
            raise ValueError("Invalid cached validation probabilities")
        print("Restored verified validation-only head",name,kind,flush=True)
        return head,p,info
    head,p,info=fit_mlp(tx,vx,y,vy,indices) if kind=="mlp" else fit_head(tx,vx,y,vy,indices,selection_order)
    tmp=path.with_suffix(".tmp")
    torch.save({"token":token,"state":head.state_dict(),"info":info},tmp)
    tmp.replace(path)
    return head,p,info


class Model(nn.Module):
    def __init__(self, encoders, heads, weights):
        super().__init__()
        self.encoders=nn.ModuleList(encoders)
        self.heads=nn.ModuleList(heads)
        self.register_buffer("weights",torch.tensor(weights,dtype=torch.float32))

    def forward(self, raw, enhanced):
        f=torch.cat([e(raw,enhanced) for e in self.encoders],1)
        return (torch.stack([h(f) for h in self.heads])*self.weights[:,None,None]).sum(0)


def run(data, weights, output, threads, names, *, split_loader=None, dataset_info=None, extended=False, post_test_metrics=None):
    if not hasattr(torch.jit,"trace") or not hasattr(torch.jit,"load"):
        raise RuntimeError("Use the pinned TorchScript-capable torch/torchvision versions in requirements-research.txt before training")
    torch.manual_seed(SEED); np.random.seed(SEED); torch.set_num_threads(threads); cv2.setNumThreads(1)
    out=Path(output);out.mkdir(parents=True,exist_ok=True)
    if (out/"selection-lock.json").exists() or (out/"accuracy-card.json").exists():
        raise ValueError("Use a new output directory; cannot overwrite locked experiment")
    seen={}
    loader=split_loader or (lambda split,seen:load_split(data,split,seen))
    ds_hashes=dataset_info["dataset_sha256"] if dataset_info else PARQUET_SHA
    cache_hashes=ds_hashes if dataset_info else {k:PARQUET_SHA[k] for k in ("train","validation")}
    x,y=loader("train",seen);v,vy=loader("validation",seen)
    size=x.shape[1]
    if x.shape[1:]!=(size,size,3) or v.shape[1:]!=(size,size,3):raise ValueError("Inconsistent input dimensions")
    selection_order=exact_order if extended else order
    encoders=[];train=[];val=[]; offsets=[]; start=0
    for name in names:
        print(f"Extracting {name} — {size}px raw, flip, CLAHE",flush=True)
        e=Encoder(name,weights).eval().to(memory_format=torch.channels_last)
        # Cache only train/validation embeddings, never test images/labels. The
        # cache is private scratch and tied to exact source/data/runtime hashes.
        token=hashlib.sha256(json.dumps({"name":name,"weights":SOURCES[name],"data":cache_hashes,"torch":torch.__version__,"features":"raw-flip-clahe-v1" if size==224 else f"raw-flip-clahe-v1-{size}px"},sort_keys=True).encode()).hexdigest()
        cache=out/f"private-features-{token}.npz"
        if cache.exists():
            with np.load(cache,allow_pickle=False) as f:
                a,b=f["train"],f["validation"]
            if a.ndim!=2 or b.ndim!=2 or a.shape[0]!=len(x) or b.shape[0]!=len(v) or a.shape[1]!=b.shape[1] or not np.isfinite(a).all() or not np.isfinite(b).all():
                raise ValueError("Invalid feature cache; remove the private cache and retry before testing")
            print(f"  restored checked {name} development features",flush=True)
        else:
            a,b=extract(e,x,batch=16 if size>224 else 32),extract(e,v,batch=16 if size>224 else 32)
            np.savez(cache,train=a,validation=b)
        end=start+a.shape[1]
        offsets.append((start,end)); start=end
        train.append(a);val.append(b);encoders.append(e)
    tx,vx=np.concatenate(train,1),np.concatenate(val,1)
    candidates=[]
    ranges=[]
    for name,(a,b) in zip(names,offsets):
        ranges.extend([(name+"_all", list(range(a,b))), (name+"_source_score",list(range(b-2,b)))])
    ranges.extend([("all_backbones_all_features",list(range(start))),
                   ("all_backbones_source_scores",[i for _,b in offsets for i in range(b-2,b)])])
    torch.set_num_threads(1)
    with threadpool_limits(limits=1):
        for name,ix in ranges:
            h,p,info=fit_or_restore(tx,vx,y,vy,ix,name,"linear",selection_order,out/"private-heads" if extended else None)
            candidates.append((name,h,p,info))
            print("Validation",name,score(p,vy),flush=True)
            if extended and not name.endswith("source_score") and not name.endswith("source_scores"):
                h,p,info=fit_or_restore(tx,vx,y,vy,ix,name+"_mlp","mlp",selection_order,out/"private-heads")
                candidates.append((name+"_mlp",h,p,info))
                print("Validation",name+"_mlp",score(p,vy),flush=True)
    torch.set_num_threads(threads)
    options=[([i],[1.],c[2]) for i,c in enumerate(candidates)]
    for i,j in itertools.combinations(range(len(candidates)),2):
        for w in (.25,.5,.75):
            options.append(([i,j],[w,1-w],w*candidates[i][2]+(1-w)*candidates[j][2]))
    ixs,ws,vp=max(options,key=lambda item:selection_order(item[2],vy))
    lock={"selected":[candidates[i][0] for i in ixs],"weights":ws,"validation":score(vp,vy),
          "selection":"max exact grade accuracy, then macro-F1, then QWK; validation only" if extended else "max(accuracy + 0.5*macro-F1 + 0.2*QWK) on validation only",
          "candidates":[{"name":n,"metrics":score(p,vy),"head":info} for n,h,p,info in candidates],
          "data_sha256":ds_hashes,"source_sha256":{n:SOURCES[n] for n in names}}
    heads=[candidates[i][1] for i in ixs]
    needed=set().union(*(set(h.indices.tolist()) for h in heads))
    keep=[i for i,(a,b) in enumerate(offsets) if any(a<=j<b for j in needed)]
    remap={old:new for new,old in enumerate(j for i in keep for j in range(*offsets[i]))}
    for h in heads:
        h.indices.copy_(torch.tensor([remap[j] for j in h.indices.tolist()],dtype=torch.long))
    lock["inference_backbones"]=[names[i] for i in keep]
    lock["export_parity_protocol"]="eight validation images in two batch sizes; compare eager, cached validation probabilities and exported predictions before test access"
    (out/"selection-lock.json").write_text(json.dumps(lock,indent=2,allow_nan=False)+"\n")
    print("SELECTION LOCKED",json.dumps({k:lock[k] for k in ("selected","weights","validation","inference_backbones")}),flush=True)
    model=Model([encoders[i] for i in keep],heads,ws).eval()
    sample=(torch.zeros(1,3,size,size),torch.zeros(1,3,size,size))
    traced=torch.jit.trace(model,sample,strict=True,check_trace=False)
    path=out/"retina-highres-research.pt";traced.save(str(path))
    exported=torch.jit.load(str(path),map_location="cpu").eval()
    def predict(m, images, batch=16 if size>224 else 24, progress=False):
        ps=[]
        with torch.inference_mode():
            for i in range(0,len(images),batch):
                a=images[i:i+batch]; b=np.stack([clahe_rgb(q) for q in a])
                raw=torch.from_numpy(a.transpose(0,3,1,2).copy()).float().div(255).contiguous(memory_format=torch.channels_last)
                enh=torch.from_numpy(b.transpose(0,3,1,2).copy()).float().div(255).contiguous(memory_format=torch.channels_last)
                ps.append(m(raw,enh).numpy())
                if progress and (i//batch+1)%5==0:print(f"  tested {min(i+batch,len(images))}/{len(images)}",flush=True)
        return np.concatenate(ps)
    # Export validation uses only development cases and checks dynamic batch size.
    a,b=predict(model,v[:8],batch=8),predict(exported,v[:8],batch=3)
    if not np.allclose(a,b,atol=2e-4,rtol=2e-4) or not np.allclose(a,vp[:8],atol=2e-4,rtol=2e-4):
        raise RuntimeError("TorchScript export parity failed before test access")
    print("Export parity passed; opening test split once",flush=True)
    t,ty=loader("test",seen)
    p=predict(exported,t,progress=True)
    metrics=evaluate(np.log(p.clip(1e-8)),ty,1.)
    if post_test_metrics is not None:metrics.update(post_test_metrics(ty,p))
    card={"schema_version":5,"scope":"PUBLIC_BENCHMARK_RESEARCH","clinical_validation":"NOT_VALIDATED",
          "deployment":"NOT_PROMOTED_TO_SCREENING","dataset":"RetinaMNIST+ 224x224 (MedMNIST/DeepDRiD, WebP mirror)",
          "dataset_url":DATA_DOI,"mirror_url":DATA_REPO,"dataset_license":"Source MedMNIST CC BY 4.0; compressed mirror",
          "dataset_sha256":PARQUET_SHA,"split_counts":COUNTS,"created_at":datetime.now(timezone.utc).isoformat(),
          "test_reuse":"Same underlying official RetinaMNIST test used in V3 and V3.1. Different resolution and WebP encoding; not independent.",
          "patient_disjoint":"NOT_VERIFIABLE_FROM_ARCHIVES","external_validation":"NOT_PERFORMED",
          "pretraining_sources":[{"name":n,"repository":"https://huggingface.co/ClementP/FundusDRGrading-"+n,"sha256":SOURCES[n],"license":"MIT as listed by publisher","reported_training_datasets":["APTOS","EyePACS","DDR","IDRiD"],"dataset_overlap":"NOT_INDEPENDENTLY_VERIFIED"} for n in names],
          "selected_models":lock["selected"],"ensemble_weights":ws,"inference_backbones":lock["inference_backbones"],"validation_metrics":lock["validation"],
          "validation_candidates":lock["candidates"],"validation_selection_metric":lock["selection"],
          "test_metrics":metrics,"target_accuracy":.9,"target_reached":bool(metrics["accuracy"]>=.9),
          "artifact_sha256":digest(path),"artifact_bytes":path.stat().st_size,"export_parity_verified":True,"export_parity_protocol":lock["export_parity_protocol"],
          "runtime":{"torch":torch.__version__,"timm":timm.__version__,"numpy":np.__version__,"opencv":cv2.__version__},
          "warning":"Five-grade research benchmark only. Same underlying test cohort, compressed mirror, no clinical or independent validation. No test cases excluded."}
    if dataset_info:
        card.update(dataset_info)
        card.pop("mirror_url",None)
    (out/"accuracy-card.json").write_text(json.dumps(card,indent=2,allow_nan=False)+"\n")
    print("RESULT",json.dumps(metrics,indent=2),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("data","weights","output"):p.add_argument("--"+key,required=True)
    p.add_argument("--threads",type=int,default=6)
    p.add_argument("--models",nargs="+",choices=list(SOURCES),default=list(SOURCES))
    a=p.parse_args();run(a.data,a.weights,a.output,a.threads,a.models)

