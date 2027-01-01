"""Resumable development-only feature extraction from downloaded FDR26 files."""
import argparse
import json
from pathlib import Path
import time

import cv2
import numpy as np
import torch

from .fdr26_shared import assignments,index_manifest,preprocess_one,get_pixels,SIZE,canonical_hash,content_groups,quarantine
from .highres_accuracy import Encoder,SOURCES,extract

def run(root,threads,chunk,models,audited=False):
    root=Path(root)
    cv2.setNumThreads(1);torch.set_num_threads(threads)
    a,_=assignments(root/"metadata_classification_DR.xlsx")
    index,missing=index_manifest(root/"drive-filelist.private.json",a)
    all_dev=(set(a["train"])|set(a["validation"]))-missing
    dev=sorted(all_dev)
    if audited:
        audit=json.loads((root/"pretraining-audit.private.json").read_text())
        if set(audit["hashes"])!=set(index) or content_groups(audit["hashes"])!=audit["groups"]:raise ValueError("Audit provenance mismatch")
        clean,_=quarantine(a,audit["groups"],missing)
        if clean!=audit["effective"]:raise ValueError("Audit effective split mismatch")
        dev=sorted(set(clean["train"])|set(clean["validation"]))
    for name in models:
        path=root/"feature-parts"/name;path.mkdir(parents=True,exist_ok=True)
        done=set()
        for f in sorted(path.glob("*.npz")):
            with np.load(f,allow_pickle=False) as z:
                if str(z["source_sha256"])!=SOURCES[name] or str(z["torch_version"])!=torch.__version__ or str(z["opencv_version"])!=cv2.__version__ or int(z["size"])!=SIZE:
                    raise ValueError("Fragment runtime or weights changed")
                done.update(z["ids"].tolist())
        if not done.issubset(all_dev):raise ValueError("Unexpected nondevelopment cache content")
        done.intersection_update(dev)
        print(name,"already cached",len(done),"/",len(dev),flush=True)
        e=Encoder(name,root/"weights").eval().to(memory_format=torch.channels_last)
        while len(done)<len(dev):
            ready=[i for i in dev if i not in done and ((root/"images"/index[i][0]).exists() or (root/"processed"/(index[i][0]+".json")).exists())]
            if not ready:
                if (root/"download-failures.private.json").exists() and json.loads((root/"download-failures.private.json").read_text()):raise RuntimeError("Download incomplete")
                time.sleep(3);continue
            if len(ready)<chunk and len(done)+len(ready)<len(dev):
                time.sleep(3);continue
            ids=ready[:chunk]
            hs=[preprocess_one(root,index[i][0]) for i in ids]
            x=np.stack([get_pixels(root,index[i][0],h) for i,h in zip(ids,hs)])
            features=extract(e,x,batch=16)
            if not np.isfinite(features).all():raise ValueError("Nonfinite features")
            token=canonical_hash(ids)
            dest=path/(token+".npz")
            with (path/(token+".tmp")).open("wb") as f:
                np.savez_compressed(f,ids=np.asarray(ids),resized_sha=np.asarray([h["resized"] for h in hs]),
                    features=features,source_sha256=SOURCES[name],torch_version=torch.__version__,opencv_version=cv2.__version__,size=SIZE)
            (path/(token+".tmp")).replace(dest)
            done.update(ids)
            print(name,"cached",len(done),"/",len(dev),flush=True)
        del e

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True);p.add_argument("--threads",type=int,default=7);p.add_argument("--chunk",type=int,default=48)
    p.add_argument("--models",nargs="+",choices=list(SOURCES),default=list(SOURCES))
    p.add_argument("--audited",action="store_true",help="Skip quarantined development images after the immutable full audit")
    a=p.parse_args();run(a.root,a.threads,a.chunk,a.models,a.audited)
