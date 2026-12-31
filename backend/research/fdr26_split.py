"""Prepare a patient-disjoint FDR26 v3 training/validation/test protocol.

This is a metadata-only planning tool. It makes no prediction and reports no
accuracy. The archive must be obtained and verified separately before training.
No patient identifiers, age, sex or diabetes type are written to output.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

import numpy as np
from sklearn.model_selection import StratifiedGroupKFold

DOI = "https://doi.org/10.5281/zenodo.23101200"
METADATA_MD5 = "128b725a17177d38e419993c423ad4b9"
IMAGE_ARCHIVE_MD5 = "be97fb330cb06cadf3926de2ff8be7c9"
SEED = 2026
EXPECTED_SPLIT_SHA256 = "d596cac812091a44c171a41217562016eae13d33491fca17957ac37dd47591f0"


def split_rows(image_ids, labels):
    ids=np.asarray(image_ids,dtype=str)
    y=np.asarray(labels)
    if len(ids)!=len(y) or len(set(ids))!=len(ids) or not all(re.fullmatch(r"[A-Z0-9]{8}[0-9]{2}",i) for i in ids):
        raise ValueError("Expected unique FDR26 image IDs with eight-character patient prefix and two-digit image suffix")
    if not np.isin(y,range(5)).all() or set(y)!=set(range(5)):
        raise ValueError("Expected all five integer grades")
    # Sort once to make the split independent of spreadsheet row order.
    ix=np.argsort(ids); ids=ids[ix];y=y[ix].astype(int)
    groups=np.asarray([i[:-2] for i in ids])
    outer=StratifiedGroupKFold(n_splits=5,shuffle=True,random_state=SEED)
    development,test=next(outer.split(ids,y,groups))
    inner=StratifiedGroupKFold(n_splits=5,shuffle=True,random_state=SEED+1)
    train,val=next(inner.split(ids[development],y[development],groups[development]))
    split={"train":development[train],"validation":development[val],"test":test}
    sets=[set(groups[j]) for j in split.values()]
    if any(a&b for i,a in enumerate(sets) for b in sets[i+1:]):
        raise ValueError("Patient leakage")
    if len(set(np.concatenate(list(split.values())))) != len(ids):
        raise ValueError("Incomplete split")
    assignments={i:{} for i in split}
    summary={}
    for name,idx in split.items():
        if set(y[idx]) != set(range(5)): raise ValueError("Missing grade in split")
        assignments[name]=dict(zip(ids[idx].tolist(),y[idx].tolist()))
        summary[name]={"images":int(len(idx)),"patients":len(set(groups[idx])),"grade_counts":np.bincount(y[idx],minlength=5).tolist()}
    fingerprint=hashlib.sha256(json.dumps(assignments,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return assignments,{"seed":SEED,"method":"first fold of 5-fold stratified group split; first fold of a second 5-fold split for validation",
                        "patient_disjoint":True,"total_images":len(ids),"total_patients":len(set(groups)),
                        "splits":summary,"split_fingerprint_sha256":fingerprint}


def plan(metadata_path):
    import pandas as pd
    import sklearn
    with Path(metadata_path).open("rb") as f:
        if hashlib.file_digest(f,"md5").hexdigest()!=METADATA_MD5:
            raise ValueError("Metadata differs from official FDR26 v3 spreadsheet")
    rows=pd.read_excel(metadata_path,usecols=["image_id","classe"])
    if len(rows)!=3000: raise ValueError("Expected 3000 rows")
    _,summary=split_rows(rows["image_id"],rows["classe"])
    if summary["total_patients"]!=1918:raise ValueError("Expected 1918 distinct patients")
    if summary["split_fingerprint_sha256"]!=EXPECTED_SPLIT_SHA256:
        raise ValueError("Fixed FDR26 assignment fingerprint changed; use the recorded scikit-learn version")
    return {"dataset":"FDR26 v3","dataset_url":DOI,"license":"CC BY 4.0",
            "status":"METADATA_VERIFIED_IMAGE_ARCHIVE_REQUIRED","grading":"ALFEDIAM five-stage; not an identical ICDR benchmark",
            "metadata_md5":METADATA_MD5,"image_archive_md5":IMAGE_ARCHIVE_MD5,
            "training_performed":False,"test_accuracy":None,"scikit_learn_version":sklearn.__version__,**summary}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--metadata",required=True);p.add_argument("--output",required=True)
    a=p.parse_args()
    r=plan(a.metadata); Path(a.output).write_text(json.dumps(r,indent=2)+"\n")
    print(json.dumps(r,indent=2))
