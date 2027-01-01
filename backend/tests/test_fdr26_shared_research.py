"""Synthetic checks; no retinal images and no actual benchmark inference."""
import hashlib
import json
from pathlib import Path
import numpy as np
import pytest
import cv2
from backend.research.fdr26_shared import (content_groups,quarantine,grouped_metrics,
    index_manifest,preprocess_one,get_pixels,feature_token)

def image_id(patient,suffix=1):
    return f"P{patient:07d}{suffix:02d}"

def fixture_rows():
    return {s:{image_id(j):j%5 for j in range(start,start+20)}
            for s,start in (("train",0),("validation",20),("test",40))}

def test_patient_quarantine_and_conflicting_labels():
    a=fixture_rows()
    a["train"][image_id(0,2)]=2
    hashes={i:{k:i for k in ("raw","native","resized")} for rows in a.values() for i in rows}
    hashes[image_id(0)]["native"]=hashes[image_id(40)]["native"]
    hashes[image_id(20)]["raw"]=hashes[image_id(41)]["raw"]
    hashes[image_id(1)]["resized"]=hashes[image_id(21)]["resized"]
    hashes[image_id(2)]["raw"]=hashes[image_id(7)]["raw"]
    hashes[image_id(3)]["raw"]=hashes[image_id(9)]["raw"]
    g=content_groups(hashes)
    clean,audit=quarantine(a,g,set())
    assert image_id(0) not in clean["train"] and image_id(0,2) not in clean["train"]
    assert image_id(20) not in clean["validation"] and image_id(1) not in clean["train"]
    assert image_id(7) not in clean["train"] and image_id(2) in clean["train"]
    assert image_id(3) not in clean["train"] and image_id(9) not in clean["train"]
    assert clean["test"]==a["test"] and audit["test_images_excluded"]==0
    assert audit["original_cross_split_content_groups"]==3

def test_group_weighted_metric_retains_all_labels():
    groups={"a":"a","b":"a","c":"c"}
    y=np.array([0,1,2]);p=np.eye(5)[[0,0,2]]
    m=grouped_metrics(y,p,["a","b","c"],groups)
    assert m["unique_content_group_weighted_accuracy"]==.75
    assert m["unique_content_group_count"]==2
    assert m["test_content_groups_with_conflicting_grade_labels"]==1

def test_shared_manifest_missing_development_only(tmp_path):
    a=fixture_rows();ids=set().union(*(set(x) for x in a.values()))
    missing=image_id(0)
    def write(ids):
        f=tmp_path/"manifest.json"
        f.write_text(json.dumps([{"path":i+".jpg"} for i in sorted(ids)]+[{"path":image_id(2)+" (2).jpg"}]))
        return f
    index,missing_set=index_manifest(write(ids-{missing}),a)
    assert missing_set=={missing} and len(index[image_id(2)])==2
    with pytest.raises(ValueError):index_manifest(write(ids-{image_id(40)}),a)
    with pytest.raises(ValueError):index_manifest(write(ids|{image_id(999)}),a)

def test_lossless_checkpoint_roundtrip_and_tamper_detection(tmp_path):
    (tmp_path/"images").mkdir()
    name=image_id(0)+".jpg"
    src=tmp_path/"images"/name
    image=np.full((96,128,3),123,dtype=np.uint8)
    assert cv2.imwrite(str(src),image)
    h=preprocess_one(tmp_path,name)
    x=get_pixels(tmp_path,name,h)
    assert x.shape==(336,336,3) and x.dtype==np.uint8
    assert preprocess_one(tmp_path,name)==h
    src.unlink()
    assert preprocess_one(tmp_path,name)==h
    p=tmp_path/"processed"/(name+".png");p.write_bytes(p.read_bytes()+b"tampered")
    with pytest.raises(ValueError):get_pixels(tmp_path,name,h)

def test_development_head_checkpoint_roundtrip(tmp_path):
    torch=pytest.importorskip("torch")
    pytest.importorskip("timm")
    pytest.importorskip("safetensors")
    from backend.research.highres_accuracy import fit_or_restore,exact_order
    torch.set_num_threads(1)
    r=np.random.default_rng(3)
    y=np.tile(np.arange(5),10);vy=np.tile(np.arange(5),3)
    a=np.eye(5)[y]+.1*r.normal(size=(len(y),5))
    b=np.eye(5)[vy]+.1*r.normal(size=(len(vy),5))
    for kind in ("linear","mlp"):
        _,p,i=fit_or_restore(a,b,y,vy,list(range(5)),"synthetic",kind,exact_order,tmp_path)
        _,q,j=fit_or_restore(a,b,y,vy,list(range(5)),"synthetic",kind,exact_order,tmp_path)
        assert np.array_equal(p,q) and i==j

def test_locked_test_resumes_same_model_without_repeating_completed_batches(tmp_path,monkeypatch):
    torch=pytest.importorskip("torch")
    pytest.importorskip("timm")
    pytest.importorskip("safetensors")
    from backend.research import fdr26_locked_eval as ev
    from backend.research.fdr26_shared import canonical_hash
    from backend.research.fdr26_archive import _sha
    root=tmp_path/"data";out=tmp_path/"out";root.mkdir();out.mkdir()
    ids=[image_id(j) for j in range(601)]
    clean={"train":{},"validation":{},"test":{i:j%5 for j,i in enumerate(ids)}}
    hashes={i:{k:i for k in ("raw","native","resized")} for i in ids}
    groups={i:i for i in ids}
    (root/"metadata_classification_DR.xlsx").write_bytes(b"synthetic metadata")
    sha={"metadata_sha256":_sha(root/"metadata_classification_DR.xlsx"),
         "effective_patient_content_split_sha256":canonical_hash(clean)}
    config={"dataset_sha256":sha,"clinical_validation":"NOT_VALIDATED"}
    audit={"hashes":hashes,"groups":groups,"config":config,"effective":clean}
    (root/"integrity.private.json").write_text(json.dumps(audit))
    (out/"retina-highres-research.pt").write_bytes(b"synthetic locked artifact")
    lock={"data_sha256":sha,"source_sha256":{},"selected":["synthetic"],"weights":[1.],
          "inference_backbones":["synthetic"],"validation":{},"candidates":[],
          "selection":"synthetic selection only","export_parity_protocol":"synthetic"}
    (out/"selection-lock.json").write_text(json.dumps(lock))
    marker={"status":"LOCKED_EXPORT_PARITY_VERIFIED_TEST_NOT_ACCESSED","input_size":336,"test_count":601,
            "selection_sha256":_sha(out/"selection-lock.json"),"model_sha256":_sha(out/"retina-highres-research.pt"),
            "integrity_sha256":_sha(root/"integrity.private.json"),"dataset_sha256":sha,
            "runtime":{"torch":str(torch.__version__),"opencv":cv2.__version__,"numpy":np.__version__,"threads":1}}
    (out/"pretest-lock.json").write_text(json.dumps(marker))
    monkeypatch.setattr(ev,"assignments",lambda p:(clean,{}))
    monkeypatch.setattr(ev,"index_manifest",lambda p,a:({i:[i+".jpg"] for i in ids},set()))
    monkeypatch.setattr(ev,"quarantine",lambda a,g,m:(clean,{"effective_split_sha256":canonical_hash(clean)}))
    monkeypatch.setattr(ev,"get_pixels",lambda *args:np.zeros((8,8,3),dtype=np.uint8))
    monkeypatch.setattr(ev,"clahe_rgb",lambda x:x)
    class MockModel:
        def __init__(self,fail=False):self.calls=0;self.fail=fail
        def eval(self):return self
        def __call__(self,x,y):
            if self.fail and self.calls==2:raise RuntimeError("synthetic pause")
            self.calls+=1
            return torch.full((len(x),5),.2)
    first=MockModel(True)
    monkeypatch.setattr(torch.jit,"load",lambda *a,**k:first)
    with pytest.raises(RuntimeError,match="synthetic pause"):ev.run(root,out,1)
    assert len(list((out/"private-test-predictions").glob("*.npz")))==2
    assert not (out/"accuracy-card.json").exists()
    second=MockModel()
    monkeypatch.setattr(torch.jit,"load",lambda *a,**k:second)
    ev.run(root,out,1)
    assert second.calls==36
    assert json.loads((out/"accuracy-card.json").read_text())["test_metrics"]["count"]==601
    with pytest.raises(ValueError,match="already completed"):ev.run(root,out,1)
