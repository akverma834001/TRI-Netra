"""Read verified FDR26 files directly from their ZIP, with patient-disjoint splits.
No archive extraction or private record export. Research only.
"""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import cv2
import numpy as np
from .fdr26_split import plan, split_rows, IMAGE_ARCHIVE_MD5


def index_images(zf, required_ids):
    found={}
    for info in zf.infolist():
        p=PurePosixPath(info.filename)
        if info.is_dir() or any(x.startswith(".") or x=="__MACOSX" for x in p.parts):
            continue
        if p.suffix.lower() not in {".jpg",".jpeg",".png",".tif",".tiff",".bmp",".webp"}:
            continue
        if p.stem not in required_ids or p.stem in found:
            raise ValueError("Unexpected or ambiguous image ID in archive")
        if info.file_size>64*1024*1024:
            raise ValueError("Unexpectedly large image in archive")
        found[p.stem]=info.filename
    if set(found)!=set(required_ids):
        raise ValueError("Image archive does not contain exactly the metadata image IDs")
    return found


def letterbox(image,size=224):
    if image is None or image.ndim!=3 or image.shape[2]!=3 or min(image.shape[:2])<32:
        raise ValueError("Unreadable or too-small fundus image")
    h,w=image.shape[:2]
    scale=size/max(h,w)
    h2,w2=max(1,round(h*scale)),max(1,round(w*scale))
    x=cv2.resize(image,(w2,h2),interpolation=cv2.INTER_AREA if scale<1 else cv2.INTER_LINEAR)
    out=np.zeros((size,size,3),dtype=np.uint8)
    a,b=(size-h2)//2,(size-w2)//2
    out[a:a+h2,b:b+w2]=x
    return out


def read_split(zf, index, assignments, split, seen):
    data=[]; labels=[]
    for i,grade in assignments[split].items():
        raw=zf.read(index[i])
        image=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
        if image is None:raise ValueError("Invalid fundus image")
        im=cv2.cvtColor(image,cv2.COLOR_BGR2RGB)
        x=letterbox(im)
        # Both full decoded image and final tensor content must stay in one split.
        for family,arr in (("native",im),("resized",x)):
            h=family+hashlib.sha256(str(arr.shape).encode()+arr.tobytes()).hexdigest()
            if h in seen and seen[h]!=split:raise ValueError("Duplicate image content across FDR26 splits")
            seen[h]=split
        data.append(x);labels.append(grade)
    return np.stack(data),np.asarray(labels,np.int64)


def run(metadata,archive,weights,output,threads):
    import pandas as pd
    from .highres_accuracy import run as train, SOURCES
    prepared=plan(metadata)
    with Path(archive).open("rb") as f:
        if hashlib.file_digest(f,"md5").hexdigest()!=IMAGE_ARCHIVE_MD5:
            raise ValueError("Image ZIP checksum does not match official FDR26 v3")
    rows=pd.read_excel(metadata,usecols=["image_id","classe"])
    assignment,_=split_rows(rows["image_id"],rows["classe"])
    with ZipFile(archive) as zf:
        index=index_images(zf,{i for split in assignment.values() for i in split})
        def loader(split,seen):
            return read_split(zf,index,assignment,split,seen)
        config={
            "dataset":"FDR26 v3 / five ALFEDIAM grades, full-field 224px letterbox",
            "dataset_url":prepared["dataset_url"],"dataset_license":prepared["license"],
            "dataset_sha256": {"image_archive_sha256":_sha(archive),"metadata_sha256":_sha(metadata),
                               "patient_split_sha256":prepared["split_fingerprint_sha256"]},
            "split_counts":{k:v["images"] for k,v in prepared["splits"].items()},
            "test_reuse":"New FDR26 patient-grouped test partition, separate from the RetinaMNIST cohort; not a prospective clinical validation.",
            "patient_disjoint":"VERIFIED_IN_FDR26_METADATA",
            "external_validation":"NEW_DATASET_HELD_OUT_PATIENT_GROUPS",
            "warning":"Research only; FDR26 ALFEDIAM grades are not an identical ICDR benchmark. Do not compare directly to RetinaMNIST. No clinical validation."
        }
        train(None,weights,output,threads,list(SOURCES),split_loader=loader,dataset_info=config)


def _sha(p):
    with Path(p).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("metadata","archive","weights","output"):p.add_argument("--"+k,required=True)
    p.add_argument("--threads",type=int,default=6)
    a=p.parse_args();run(a.metadata,a.archive,a.weights,a.output,a.threads)
