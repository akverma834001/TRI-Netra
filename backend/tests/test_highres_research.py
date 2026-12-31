"""Regression checks for split governance and the published high-resolution results."""
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from backend.app.main import app

ROOT=Path(__file__).resolve().parents[1]/"app"

@pytest.fixture(scope="module")
def research_client():
    with TestClient(app) as client:
        yield client

def test_fdr26_metadata_only_plan(research_client):
    p=research_client.get("/research/status").json()["independent_dataset_plan"]
    assert p["training_performed"] is False and p["test_accuracy"] is None
    assert p["patient_disjoint"] is True
    assert sum(r["images"] for r in p["splits"].values())==3000
    assert sum(r["patients"] for r in p["splits"].values())==1918
    assert all(sum(r["grade_counts"])==r["images"] and min(r["grade_counts"])>0 for r in p["splits"].values())
    assert len(p["split_fingerprint_sha256"])==64


def test_patient_split_permutation_and_rejection():
    pytest.importorskip("sklearn")
    from backend.research.fdr26_split import split_rows
    ids=[f"P{i:07d}{j:02d}" for i in range(100) for j in (1,2)]
    labels=[i%5 for i in range(100) for _ in (1,2)]
    a,s=split_rows(ids,labels)
    b,t=split_rows(ids[::-1],labels[::-1])
    assert s==t and a==b
    groups=[{i[:-2] for i in x} for x in a.values()]
    assert sum(map(len,groups))==len(set.union(*groups))==100
    with pytest.raises(ValueError): split_rows(ids+ids[:1],labels+labels[:1])


def test_highres_card_when_available(research_client):
    c=research_client.get("/research/status").json()["highres_benchmark"]
    if not (ROOT/"research_highres_card.json").exists():
        assert c is None
        return
    assert c["clinical_validation"]=="NOT_VALIDATED"
    assert c["deployment"]=="NOT_PROMOTED_TO_SCREENING"
    assert c["split_counts"]=={"train":1080,"validation":120,"test":400}
    m=c["test_metrics"]; cm=m["confusion_matrix"]
    assert sum(map(sum,cm))==m["count"]==400
    assert math.isclose(sum(cm[i][i] for i in range(5))/400,m["accuracy"])
    assert c["target_reached"]==(m["accuracy"]>=.90)
    assert c["export_parity_verified"]
    assert "not independent" in c["test_reuse"]
    assert math.isclose(sum(c["ensemble_weights"]),1)
    assert len(c["artifact_sha256"])==64
    assert len(c["pretraining_sources"])==3
    assert all(math.isclose(m["per_class_recall"][i],row[i]/sum(row)) for i,row in enumerate(cm))
    assert 0 <= m["abstention_experiment"]["coverage"] <= 1

def test_fdr_archive_index_and_image_shape():
    pytest.importorskip("sklearn")
    from io import BytesIO
    from zipfile import ZipFile
    import cv2
    import numpy as np
    from backend.research.fdr26_archive import index_images, letterbox, read_split
    original=np.full((40,80,3),100,np.uint8)
    b=BytesIO()
    with ZipFile(b,"w") as z:
        z.writestr("Fundus/ABCDEF1201.png",cv2.imencode(".png",original)[1].tobytes())
        z.writestr("Fundus/ABCDEF1202.png",cv2.imencode(".png",original)[1].tobytes())
    with ZipFile(b) as z:
        index=index_images(z,{"ABCDEF1201","ABCDEF1202"})
        assignments={"train":{"ABCDEF1201":0},"test":{"ABCDEF1202":1}}
        seen={}
        x,y=read_split(z,index,assignments,"train",seen)
        assert x.shape==(1,224,224,3) and y.tolist()==[0]
        assert np.all(x[0,:56]==0)
        with pytest.raises(ValueError,match="Duplicate"):
            read_split(z,index,assignments,"test",seen)
        with pytest.raises(ValueError,match="Unexpected"):
            index_images(z,{"ABCDEF1201"})
