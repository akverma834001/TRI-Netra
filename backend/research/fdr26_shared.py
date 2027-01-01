"""Rebuild a patient-disjoint FDR26 research benchmark from the user's shared copy.

The archived original checksum cannot be checked against a loose-file copy.
Instead, verify official metadata, each decoded image, raw-byte and pixel
fingerprints, and the immutable original split. All held-out images stay in test.
Do not expose identifiers or raw images in public artifacts.
"""
import argparse
from collections import defaultdict, Counter
import hashlib
import json
from pathlib import Path
import re
import uuid

import cv2
import numpy as np
import pandas as pd
from .fdr26_archive import letterbox, _sha
from .fdr26_split import plan, split_rows

SIZE=336
IMAGE_ID=re.compile(r"([A-Z0-9]{8}[0-9]{2})(?:\s*\(\d+\))?")

def canonical_hash(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def pixel_hash(arr):
    return hashlib.sha256(str(arr.shape).encode()+arr.tobytes()).hexdigest()

def assignments(metadata):
    summary=plan(metadata)
    rows=pd.read_excel(metadata,usecols=["image_id","classe"])
    a,_=split_rows(rows.image_id,rows.classe)
    return a,summary

def index_manifest(manifest, a):
    files=json.loads(Path(manifest).read_text())
    index=defaultdict(list)
    for f in files:
        p=Path(f["path"])
        m=IMAGE_ID.fullmatch(p.stem)
        if p.name!=f["path"] or not m or p.suffix.lower() not in (".jpg",".jpeg",".png",".tiff",".tif",".webp"):
            raise ValueError("Unexpected shared-copy file")
        index[m.group(1)].append(p.name)
    expected=set().union(*(set(v) for v in a.values()))
    missing=expected-set(index)
    if set(index)-expected or not missing.issubset(a["train"]) or len(missing)>1:
        raise ValueError("Unexpected IDs or missing validation/test images")
    return dict(index),missing

def preprocess_one(root, name, existing=None):
    """Atomic lossless 336px pixels + raw/native/resized digests for resumption."""
    root=Path(root); src=root/"images"/name
    out=root/"processed"; out.mkdir(exist_ok=True)
    file=out/(name+".json"); png=out/(name+".png")
    if file.exists() and png.exists():
        info=json.loads(file.read_text())
        if info["size"]==SIZE and info["opencv"]==cv2.__version__ and _sha(png)==info["png"] and (not src.exists() or _sha(src)==info["raw"]):
            return info
    raw=src.read_bytes()
    if not 0<len(raw)<=64*1024*1024:raise ValueError("Invalid byte size")
    bgr=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
    if bgr is None:raise ValueError("Invalid image")
    rgb=cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)
    x=letterbox(rgb,SIZE)
    ok,contents=cv2.imencode(".png",cv2.cvtColor(x,cv2.COLOR_RGB2BGR),[cv2.IMWRITE_PNG_COMPRESSION,1])
    if not ok:raise ValueError("PNG encoding failed")
    info={"raw":hashlib.sha256(raw).hexdigest(),"native":pixel_hash(rgb),"resized":pixel_hash(x),
          "png":hashlib.sha256(contents.tobytes()).hexdigest(),"size":SIZE,"opencv":cv2.__version__}
    tmp=png.with_suffix("."+uuid.uuid4().hex+".tmp");tmp.write_bytes(contents.tobytes());tmp.replace(png)
    tmp=file.with_suffix("."+uuid.uuid4().hex+".tmp");tmp.write_text(json.dumps(info));tmp.replace(file)
    return info

def get_pixels(root,name,info):
    png=Path(root)/"processed"/(name+".png")
    raw=png.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=info["png"]:raise ValueError("Cached PNG mismatch")
    im=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
    if im is None:raise ValueError("Cached pixels invalid")
    x=cv2.cvtColor(im,cv2.COLOR_BGR2RGB)
    if x.shape!=(SIZE,SIZE,3) or pixel_hash(x)!=info["resized"]:raise ValueError("Cached resized pixel mismatch")
    return x

def all_fingerprints(root,index):
    # Verify *every* copy, including differently named byte-identical files.
    hashes={}
    for j,(i,names) in enumerate(sorted(index.items())):
        records=[preprocess_one(root,n) for n in names]
        if len({h["raw"] for h in records})!=1:
            raise ValueError("Ambiguous duplicate image ID")
        hashes[i]=records[0]
        if (j+1)%300==0:print("Integrity verified", j+1, "images",flush=True)
    return hashes

def content_groups(hashes):
    parent={i:i for i in hashes}
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    def union(a,b):
        a,b=find(a),find(b)
        parent[max(a,b)]=min(a,b)
    for family in ("raw","native","resized"):
        seen={}
        for i,h in sorted(hashes.items()):
            v=h[family]
            if v in seen:union(i,seen[v])
            else:seen[v]=i
    return {i:find(i) for i in hashes}

def quarantine(a,groups,missing):
    original={s:{i:y for i,y in rows.items() if i not in missing} for s,rows in a.items()}
    initial_sets={s:{groups[i] for i in rows} for s,rows in original.items()}
    original_cross=sum(sum(g in v for v in initial_sets.values())>1 for g in set(groups.values()))
    clean={s:dict(rows) for s,rows in original.items()}
    removed={}
    # Quarantine whole development patient groups; test labels are not inspected.
    for split,target in (("validation","test"),("train","test"),("train","validation")):
        target_content={groups[i] for i in clean[target]}
        bad_patients={i[:-2] for i in clean[split] if groups[i] in target_content}
        bad={i for i in clean[split] if i[:-2] in bad_patients}
        removed[f"{split}_patient_quarantine_against_{target}"]=len(bad)
        for i in bad:del clean[split][i]
    # Same-pixel repeats in development do not overweight fitting/selection.
    for split in ("train","validation"):
        buckets=defaultdict(list)
        for i,y in clean[split].items():buckets[groups[i]].append((i,y))
        duplicates=conflicts=0
        for rows in buckets.values():
            rows.sort()
            if len({y for _,y in rows})>1:
                drop=rows;conflicts+=len(drop)
            else:
                drop=rows[1:];duplicates+=len(drop)
            for i,_ in drop:del clean[split][i]
        removed[f"{split}_duplicate_images"]=duplicates
        removed[f"{split}_conflicting_grade_images"]=conflicts
    sets=[{groups[i] for i in rows} for rows in clean.values()]
    if any(a&b for i,a in enumerate(sets) for b in sets[i+1:]):raise ValueError("Pixel-content leakage remains")
    patient_sets=[{i[:-2] for i in rows} for rows in clean.values()]
    if any(a&b for i,a in enumerate(patient_sets) for b in patient_sets[i+1:]):raise ValueError("Patient leakage remains")
    if clean["test"]!=a["test"] or any(set(rows.values())!=set(range(5)) for rows in clean.values()):
        raise ValueError("Fixed test must remain intact; every split needs all five grades")
    return clean,{"original_cross_split_content_groups":original_cross,"missing_training_images":len(missing),
        "development_quarantine_and_deduplication":removed,
        "unique_content_groups":len(set(groups.values())),
        "test_unique_content_groups":len(sets[-1]),"test_images_excluded":0,
        "splits":{s:{"images":len(rows),"patients":len({i[:-2] for i in rows}),
                        "grade_counts":np.bincount(list(rows.values()),minlength=5).tolist()} for s,rows in clean.items()},
        "effective_split_sha256":canonical_hash(clean)}

def grouped_metrics(y,p,ids,groups):
    buckets=defaultdict(list)
    for j,i in enumerate(ids):buckets[groups[i]].append(j)
    correct=p.argmax(1)==y
    scores=np.array([correct[js].mean() for js in buckets.values()])
    rng=np.random.default_rng(43)
    ci=np.quantile([scores[rng.integers(0,len(scores),len(scores))].mean() for _ in range(2000)], [.025,.975])
    return {"unique_content_group_weighted_accuracy":float(scores.mean()),"unique_content_group_count":len(scores),
            "content_group_accuracy_ci95":[float(x) for x in ci],
            "test_content_groups_with_conflicting_grade_labels":sum(len(set(y[js]))>1 for js in buckets.values())}

def feature_token(name,ds_hashes,torch_version):
    from .highres_accuracy import SOURCES
    return hashlib.sha256(json.dumps({"name":name,"weights":SOURCES[name],"data":ds_hashes,"torch":torch_version,"features":f"raw-flip-clahe-v1-{SIZE}px"},sort_keys=True).encode()).hexdigest()

def read_feature_parts(root,name,ids,hashes):
    import torch
    from .highres_accuracy import SOURCES
    wanted=set(ids); rows={}
    for file in sorted((Path(root)/"feature-parts"/name).glob("*.npz")):
        with np.load(file,allow_pickle=False) as f:
            if str(f["torch_version"])!=torch.__version__ or str(f["source_sha256"])!=SOURCES[name] or str(f["opencv_version"])!=cv2.__version__ or int(f["size"])!=SIZE:
                raise ValueError("Incompatible cached feature fragment")
            for i,h,x in zip(f["ids"],f["resized_sha"],f["features"]):
                if i not in wanted:continue
                if h!=hashes[i]["resized"] or not np.isfinite(x).all():raise ValueError("Feature fingerprint mismatch")
                if i in rows and not np.array_equal(x,rows[i]):raise ValueError("Ambiguous feature fragment")
                rows[str(i)]=x
    return rows

class TestDeferred(RuntimeError):
    """The locked export is ready; the held-out images have not been loaded."""


def run(root,output,threads,prepare_only=False):
    import torch
    from .highres_accuracy import run as train,SOURCES
    root=Path(root); out=Path(output);out.mkdir(parents=True,exist_ok=True)
    metadata=root/"metadata_classification_DR.xlsx"
    a,summary=assignments(metadata)
    index,missing=index_manifest(root/"drive-filelist.private.json",a)
    hashes=all_fingerprints(root,index)
    groups=content_groups(hashes)
    clean,audit=quarantine(a,groups,missing)
    print("DATA AUDIT",json.dumps(audit),flush=True)
    ds_hashes={"image_content_manifest_sha256":canonical_hash({i:h["raw"] for i,h in hashes.items()}),
               "normalized_pixel_manifest_sha256":canonical_hash({i:h["resized"] for i,h in hashes.items()}),
               "metadata_sha256":_sha(metadata),"original_patient_split_sha256":summary["split_fingerprint_sha256"],
               "effective_patient_content_split_sha256":audit["effective_split_sha256"]}
    config={"dataset":"FDR26 v3 / five ALFEDIAM grades, full-field 336px letterbox",
        "dataset_url":summary["dataset_url"],"dataset_license":summary["license"],
        "dataset_sha256":ds_hashes,"split_counts":{k:len(v) for k,v in clean.items()},
        "user_shared_copy_integrity":{"archive_md5_verified":False,"matched_image_ids":len(hashes),
            "duplicate_file_copies":sum(len(v)-1 for v in index.values()),**audit},
        "test_reuse":"New fixed FDR26 patient-grouped test partition; all original test images retained. Separate benchmark from RetinaMNIST.",
        "patient_disjoint":"VERIFIED_FROM_METADATA_AND_EXACT_CONTENT_GROUPS","external_validation":"NEW_DATASET_HELD_OUT_PATIENT_GROUPS",
        "warning":"Research only. ALFEDIAM grading is not identical to ICDR; no clinical validation. Source-pretraining overlap and near-duplicate content not independently ruled out."}
    (out/"data-audit.json").write_text(json.dumps(config,indent=2)+"\n")
    (root/"integrity.private.json").write_text(json.dumps({"hashes":hashes,"groups":groups,"effective":clean,"config":config}))
    for name in SOURCES:
        rows=read_feature_parts(root,name,[*clean["train"],*clean["validation"]],hashes)
        if len(rows)==len(clean["train"])+len(clean["validation"]):
            p=out/f"private-features-{feature_token(name,ds_hashes,torch.__version__)}.npz"
            np.savez(p,train=np.stack([rows[i] for i in clean["train"]]),validation=np.stack([rows[i] for i in clean["validation"]]))
            print("Assembled verified development features",name,len(rows),flush=True)
    def loader(split,seen):
        if split=="test" and prepare_only:
            # highres_accuracy calls this ONLY after selection lock and successful
            # validation export parity; preserve a durable pretest boundary.
            lock=out/"selection-lock.json";model=out/"retina-highres-research.pt"
            if not lock.is_file() or not model.is_file():raise RuntimeError("Missing locked model")
            marker={"status":"LOCKED_EXPORT_PARITY_VERIFIED_TEST_NOT_ACCESSED",
                "selection_sha256":_sha(lock),"model_sha256":_sha(model),
                "integrity_sha256":_sha(root/"integrity.private.json"),"dataset_sha256":ds_hashes,
                "test_count":len(clean["test"]),"input_size":SIZE,
                "runtime":{"torch":str(torch.__version__),"opencv":cv2.__version__,"numpy":np.__version__,"threads":threads}}
            tmp=out/"pretest-lock.tmp";tmp.write_text(json.dumps(marker,indent=2)+"\n");tmp.replace(out/"pretest-lock.json")
            raise TestDeferred("Locked and exported; no held-out images loaded")
        images=[]
        for i in clean[split]:
            x=get_pixels(root,index[i][0],hashes[i])
            g=groups[i]
            if g in seen and seen[g]!=split:raise ValueError("Cross-split image content")
            seen[g]=split;images.append(x)
        return np.stack(images),np.array(list(clean[split].values()),dtype=np.int64)
    def post(y,p):return grouped_metrics(y,p,list(clean["test"]),groups)
    try:
        train(None,root/"weights",out,threads,list(SOURCES),split_loader=loader,dataset_info=config,extended=True,post_test_metrics=post)
    except TestDeferred:
        if not prepare_only:raise
        print("PRETEST LOCK READY; test evaluation deferred without loading test images",flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True);p.add_argument("--output",required=True);p.add_argument("--threads",type=int,default=7)
    p.add_argument("--prepare-only",action="store_true",help="Lock, export and verify validation parity without accessing test images")
    a=p.parse_args();run(a.root,a.output,a.threads,a.prepare_only)
