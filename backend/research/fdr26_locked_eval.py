"""Evaluate one previously locked FDR26 model, with batch-resumable predictions.

The exported artifact, selection lock, complete integrity audit and each test
batch are cryptographically bound. No fitting or model selection is available
here. Resume only missing batches of the same immutable model. Never expose
private image IDs or per-image predictions outside the local/private checkpoint.
"""
import argparse
from datetime import datetime,timezone
import inspect
import json
from pathlib import Path

import cv2
import numpy as np
import timm
import torch

from .benchmark import clahe_rgb,evaluate
from .fdr26_shared import (assignments,index_manifest,content_groups,quarantine,
                           get_pixels,grouped_metrics,SIZE,canonical_hash)
from .fdr26_archive import _sha
from .highres_accuracy import SOURCES

def write_json_atomic(path,data):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,indent=2,allow_nan=False)+"\n")
    tmp.replace(path)

def run(root,output,threads):
    root,out=Path(root),Path(output)
    cardpath=out/"accuracy-card.json"
    if cardpath.exists():raise ValueError("Test evaluation already completed; do not evaluate again")
    marker=json.loads((out/"pretest-lock.json").read_text())
    lockpath=out/"selection-lock.json";modelpath=out/"retina-highres-research.pt"
    integritypath=root/"integrity.private.json"
    if marker["status"]!="LOCKED_EXPORT_PARITY_VERIFIED_TEST_NOT_ACCESSED" or marker["input_size"]!=SIZE:
        raise ValueError("Missing verified pretest lock")
    runtime={"torch":str(torch.__version__),"opencv":cv2.__version__,"numpy":np.__version__,"threads":threads}
    if runtime!=marker.get("runtime"):raise ValueError("Test runtime differs from the parity-verified export runtime")
    if any(_sha(p)!=marker[k] for p,k in ((lockpath,"selection_sha256"),(modelpath,"model_sha256"),(integritypath,"integrity_sha256"))):
        raise ValueError("Lock, model or integrity audit changed")
    lock=json.loads(lockpath.read_text()); audit=json.loads(integritypath.read_text())
    a,summary=assignments(root/"metadata_classification_DR.xlsx")
    index,missing=index_manifest(root/"drive-filelist.private.json",a)
    hashes,groups,config=audit["hashes"],audit["groups"],audit["config"]
    if set(index)!=set(hashes) or groups!=content_groups(hashes):raise ValueError("Invalid integrity provenance")
    clean,report=quarantine(a,groups,missing)
    if clean!=audit["effective"] or report["effective_split_sha256"]!=config["dataset_sha256"]["effective_patient_content_split_sha256"]:
        raise ValueError("Effective split mismatch")
    if lock["data_sha256"]!=config["dataset_sha256"] or marker["dataset_sha256"]!=config["dataset_sha256"]:
        raise ValueError("Dataset changed after lock")
    if config["dataset_sha256"]["metadata_sha256"]!=_sha(root/"metadata_classification_DR.xlsx"):
        raise ValueError("Official metadata changed")
    ids=list(clean["test"]); y=np.array(list(clean["test"].values()),dtype=np.int64)
    if len(ids)!=marker["test_count"] or len(ids)!=601:raise ValueError("Test size changed")
    if any(lock["source_sha256"].get(n)!=SOURCES[n] for n in lock["source_sha256"]):
        raise ValueError("Unknown source checkpoint")
    torch.set_num_threads(threads);cv2.setNumThreads(1)
    model=torch.jit.load(str(modelpath),map_location="cpu").eval()
    pieces=out/"private-test-predictions"; pieces.mkdir(exist_ok=True)
    identity=canonical_hash({"marker":marker,"test_ids_sha256":canonical_hash(ids),"torch":str(torch.__version__),
                             "opencv":cv2.__version__,"batch_size":16,"threads":threads,
                             "eval_code_sha256":_sha(__file__),
                             "clahe_sha256":canonical_hash(inspect.getsource(clahe_rgb))})
    expected={f"{start:05d}.npz" for start in range(0,len(ids),16)}
    if any(p.name not in expected for p in pieces.glob("*.npz")):raise ValueError("Unexpected test prediction fragment")
    probs=[]
    for start in range(0,len(ids),16):
        batch_ids=ids[start:start+16]; dest=pieces/f"{start:05d}.npz"
        digest=canonical_hash([(i,hashes[i]["resized"]) for i in batch_ids])
        if dest.exists():
            with np.load(dest,allow_pickle=False) as f:
                if str(f["identity"])!=identity or str(f["batch_digest"])!=digest:
                    raise ValueError("Stale test checkpoint")
                p=f["probabilities"]
        else:
            x=np.stack([get_pixels(root,index[i][0],hashes[i]) for i in batch_ids])
            b=np.stack([clahe_rgb(q) for q in x])
            raw=torch.from_numpy(x.transpose(0,3,1,2).copy()).float().div(255).contiguous(memory_format=torch.channels_last)
            enh=torch.from_numpy(b.transpose(0,3,1,2).copy()).float().div(255).contiguous(memory_format=torch.channels_last)
            with torch.inference_mode():p=model(raw,enh).numpy()
            if p.shape!=(len(batch_ids),5) or not np.isfinite(p).all() or not np.allclose(p.sum(1),1.,atol=1e-4):
                raise ValueError("Invalid model probabilities")
            tmp=dest.with_suffix(".tmp")
            with tmp.open("wb") as f:np.savez_compressed(f,identity=identity,batch_digest=digest,probabilities=p)
            tmp.replace(dest)
        if p.shape!=(len(batch_ids),5) or not np.isfinite(p).all() or not np.allclose(p.sum(1),1.,atol=1e-4):
            raise ValueError("Invalid restored model probabilities")
        probs.append(p)
        print("LOCKED TEST",min(start+16,len(ids)),"/",len(ids),flush=True)
    p=np.concatenate(probs)
    m=evaluate(np.log(p.clip(1e-8)),y,1.)
    m.update(grouped_metrics(y,p,ids,groups))
    card={"schema_version":5,"scope":"PUBLIC_BENCHMARK_RESEARCH","clinical_validation":"NOT_VALIDATED","deployment":"NOT_PROMOTED_TO_SCREENING",
          "created_at":datetime.now(timezone.utc).isoformat(),
          "pretraining_sources":[{"name":n,"repository":"https://huggingface.co/ClementP/FundusDRGrading-"+n,
              "sha256":SOURCES[n],"license":"MIT as listed by publisher","reported_training_datasets":["APTOS","EyePACS","DDR","IDRiD"],
              "dataset_overlap":"NOT_INDEPENDENTLY_VERIFIED"} for n in lock["source_sha256"]],
          "selected_models":lock["selected"],"ensemble_weights":lock["weights"],"inference_backbones":lock["inference_backbones"],
          "validation_metrics":lock["validation"],"validation_candidates":lock["candidates"],
          "validation_selection_metric":lock["selection"],"test_metrics":m,"target_accuracy":.9,"target_reached":bool(m["accuracy"]>=.9),
          "artifact_sha256":marker["model_sha256"],"artifact_bytes":modelpath.stat().st_size,"export_parity_verified":True,
          "export_parity_protocol":lock["export_parity_protocol"],
          "locked_test_protocol":"One locked model, all 601 test cases; resumable immutable per-batch predictions, no test-based selection",
          "runtime":{"torch":str(torch.__version__),"timm":timm.__version__,"numpy":np.__version__,"opencv":cv2.__version__},**config}
    write_json_atomic(cardpath,card)
    print("RESULT",json.dumps(m,indent=2,allow_nan=False),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True);p.add_argument("--output",required=True);p.add_argument("--threads",type=int,default=7)
    a=p.parse_args();run(a.root,a.output,a.threads)
