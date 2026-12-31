"""TRI-Netra grade-accuracy research run (RetinaMNIST+ official splits).

Only train and validation data influence fitting, early stopping, calibration and
ensemble selection. The original test was reported in V3, so this is a repeat
benchmark, NOT a new independent or clinically validated cohort. Do not tune on
the resulting test metrics. Domain transfer uses verified, openly distributed
safetensors; no third-party pickles or dataset downloads are executed here.
"""
import argparse
import copy
import hashlib
import itertools
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F
from torch import nn
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import accuracy_score, f1_score, cohen_kappa_score
from safetensors.torch import load_file
import timm

from .benchmark import dataset, clahe_rgb, evaluate, DATASOURCE, SOURCE_URL, Embedder, MEAN, STD
from .train import fit_temperature

SOURCES = {
    "resnet18": {"repo":"ClementP/FundusDRGrading-resnet18","sha256":"914fceeef5e741d4d6ccb81535239412989a302d63e75c83850570e63ef50ee2"},
    "efficientnet_b0": {"repo":"ClementP/FundusDRGrading-efficientnet_b0","sha256":"0d9a18b0cb6c90d1f30bf2e66153b368bd7ff0bcb45b6690e8d5ce14fa19f69b"},
}
BASELINE_SHA = "f2680e06b6ae68fde820d561ec9570140f4bfac47910803cfd4ca1ed77875390"
SEED = 2026
def digest(file):
    return hashlib.sha256(Path(file).read_bytes()).hexdigest()

def load_domain(name, directory):
    source = SOURCES[name]
    path = Path(directory)/f"{name}-retina.safetensors"
    if digest(path)!=source["sha256"]:
        raise ValueError(f"Invalid pretrained weight checksum: {name}")
    model=timm.create_model(name,pretrained=False,num_classes=1)
    model.load_state_dict(load_file(str(path)),strict=True)
    return model.eval()

def views(images):
    raw=torch.from_numpy(images.transpose(0,3,1,2).copy()).float().div(255)
    enhanced=torch.from_numpy(np.stack([clahe_rgb(x) for x in images]).transpose(0,3,1,2).copy()).float().div(255)
    return raw,enhanced

def score(probs, y):
    pred=probs.argmax(1)
    return (float(accuracy_score(y,pred)),float(f1_score(y,pred,average="macro",zero_division=0)),float(cohen_kappa_score(y,pred,weights="quadratic")))

def report(probs,y):
    a,f,k=score(probs,y)
    return {"accuracy":a,"macro_f1":f,"quadratic_weighted_kappa":k}

def predict(model, raw, enhanced, batch=32):
    with torch.inference_mode():
        return torch.cat([model(raw[i:i+batch],enhanced[i:i+batch]) for i in range(0,len(raw),batch)]).numpy()

def features(model, raw, enhanced, size, batch=32):
    encoder=Embedder(model,size).eval()
    acc=[]
    with torch.inference_mode():
        for i in range(0,len(raw),batch):
            r,e=raw[i:i+batch],enhanced[i:i+batch]
            a=torch.cat([encoder(r),encoder(e)],1)
            b=torch.cat([encoder(r.flip(-1)),encoder(e.flip(-1))],1)
            acc.append(torch.stack([a,b],1).numpy())
    return np.concatenate(acc)

class LinearRetina(nn.Module):
    def __init__(self, model, size, scaler, head, temp):
        super().__init__()
        self.encoder=Embedder(model,size)
        self.register_buffer("mean",torch.tensor(scaler.mean_,dtype=torch.float))
        self.register_buffer("scale",torch.tensor(scaler.scale_,dtype=torch.float))
        self.register_buffer("weight",torch.tensor(head.coef_,dtype=torch.float))
        self.register_buffer("bias",torch.tensor(head.intercept_,dtype=torch.float))
        self.register_buffer("temperature",torch.tensor(float(temp)))
    def forward(self, raw, enhanced):
        a=torch.cat([self.encoder(raw),self.encoder(enhanced)],1)
        b=torch.cat([self.encoder(raw.flip(-1)),self.encoder(enhanced.flip(-1))],1)
        z=F.linear(((a+b)*.5-self.mean)/self.scale,self.weight,self.bias)
        return (z/self.temperature).softmax(1)

class NetworkRetina(nn.Module):
    def __init__(self, net, temp=1.):
        super().__init__()
        self.encoder=Embedder(net,128)
        self.register_buffer("temperature",torch.tensor(float(temp)))
    def forward(self, raw, enhanced):
        z=(self.encoder(raw)+self.encoder(raw.flip(-1))+self.encoder(enhanced)+self.encoder(enhanced.flip(-1)))*.25
        return (z/self.temperature).softmax(1)

class Mixture(nn.Module):
    def __init__(self,models,weights):
        super().__init__()
        self.models=nn.ModuleList(models)
        self.register_buffer("weights",torch.tensor(weights,dtype=torch.float))
    def forward(self, raw, enhanced):
        return (torch.stack([m(raw,enhanced) for m in self.models])*self.weights[:,None,None]).sum(0)

def candidate_fit(name, weight_dir, train, val, y, vy, sizes):
    # Use domain-specific features, rather than generic ImageNet features.
    model=load_domain(name,weight_dir)
    model.reset_classifier(0)
    best=None
    for size in sizes:
        print(f"Extracting {name} retinal features at {size}",flush=True)
        tf=features(model,*train,size); vf=features(model,*val,size)
        scaler=StandardScaler().fit(tf.reshape(-1,tf.shape[-1]))
        tx=scaler.transform(tf.reshape(-1,tf.shape[-1]))
        vx=scaler.transform(vf.reshape(-1,vf.shape[-1]))
        for c in (.001,.01,.1,1.):
            for cw in (None,"balanced"):
                head=LogisticRegression(C=c,class_weight=cw,random_state=SEED,max_iter=300).fit(tx,np.repeat(y,2))
                logits=head.decision_function(vx).reshape(len(vy),2,5).mean(1)
                t=fit_temperature(torch.tensor(logits,dtype=torch.float),torch.tensor(vy))
                p=(torch.tensor(logits)/t).softmax(1).numpy()
                key=score(p,vy)
                if best is None or key>best[0]:
                    best=(key,p,LinearRetina(copy.deepcopy(model),size,scaler,head,t).eval(),{"input_size":size,"C":c,"class_weight":cw,"temperature":t})
        print(f"{name}, {size} best so far: val acc={best[0][0]:.3f}, F1={best[0][1]:.3f}",flush=True)
    return best[1],best[2],best[3]

def augment(x):
    n=len(x)
    angle=(torch.rand(n)-.5)*.5
    sc=.9+torch.rand(n)*.2
    flip=torch.where(torch.rand(n)>.5,-1.,1.)
    mat=torch.zeros(n,2,3)
    mat[:,0,0]=angle.cos()*sc*flip
    mat[:,0,1]=-angle.sin()*sc
    mat[:,1,0]=angle.sin()*sc*flip
    mat[:,1,1]=angle.cos()*sc
    mat[:,:,2]=(torch.rand(n,2)-.5)*.12
    x=F.grid_sample(x,F.affine_grid(mat,x.shape,align_corners=False),align_corners=False,padding_mode="border")
    return (x*(.85+.30*torch.rand(n,3,1,1)) + (torch.rand(n,1,1,1)-.5)*.055).clamp(0,1)

def ordinal_loss(logits, y, weights):
    ce=F.cross_entropy(logits,y,weight=weights,label_smoothing=.03)
    cum=logits.softmax(1).cumsum(1)[:,:-1]
    target=(y[:,None]<=torch.arange(4)[None,:]).float()
    return ce+.65*F.binary_cross_entropy(cum.clamp(1e-5,1-1e-5),target)

def finetune(weight_dir, train, val, y, vy, epochs):
    # Fine-tune top two residual stages. Preserve the source ordinal head as
    # initialization; scores are real-valued 0..4, grade centres yield logits.
    net=load_domain("resnet18",weight_dir)
    old=net.get_classifier()
    w,b=old.weight.detach().clone(),old.bias.detach().clone()
    net.reset_classifier(5)
    with torch.no_grad():
        k=torch.arange(5.).reshape(5,1)
        net.fc.weight.copy_(2*k*w)
        net.fc.bias.copy_(2*k.flatten()*b-k.flatten().square())
    for pname,p in net.named_parameters():
        p.requires_grad=pname.startswith(("layer3.","layer4.","fc."))
    opt=torch.optim.AdamW([{"params":[p for n,p in net.named_parameters() if p.requires_grad and not n.startswith("fc.")],"lr":.00012},{"params":net.fc.parameters(),"lr":.0006}],weight_decay=.01)
    anneal=torch.optim.lr_scheduler.CosineAnnealingLR(opt,max(1,epochs),eta_min=1e-5)
    wts=torch.tensor(np.bincount(y,minlength=5)**(-.30),dtype=torch.float);wts=wts/wts.mean()
    Y=torch.tensor(y)
    wrapper=NetworkRetina(net).eval()
    best=None
    for epoch in range(epochs):
        net.train()
        # Freeze batch-normalization stats in frozen early stages.
        for n,m in net.named_modules():
            if isinstance(m,nn.BatchNorm2d) and not n.startswith(("layer3.","layer4.")): m.eval()
        for ids in torch.randperm(len(Y)).split(32):
            x=torch.where((torch.rand(len(ids),1,1,1)<.3),train[1][ids],train[0][ids])
            x=augment(x)
            z=wrapper.encoder(x)
            loss=ordinal_loss(z,Y[ids],wts)
            opt.zero_grad(set_to_none=True);loss.backward();opt.step()
        anneal.step()
        wrapper.eval()
        p=predict(wrapper,*val)
        # Temperature changes confidence, not argmax; calibrate once selected.
        key=score(p,vy)
        print(f"fine-tune epoch {epoch+1}/{epochs}: val accuracy {key[0]:.4f} macroF1 {key[1]:.4f} QWK {key[2]:.4f}",flush=True)
        if best is None or key>best[0]:
            best=(key,copy.deepcopy(wrapper),epoch+1,p)
    key,selected,epoch,p=best
    temp=fit_temperature(torch.tensor(np.log(p.clip(1e-8)),dtype=torch.float),torch.tensor(vy))
    selected.temperature.fill_(float(temp))
    return predict(selected,*val),selected,{"epoch":epoch,"epochs_run":epochs,"temperature":temp,"loss":"class-weighted CE + cumulative ordinal BCE","trainable_stages":["layer3","layer4","fc"]}

def run(npz, weights, baseline, output, epochs, threads):
    torch.manual_seed(SEED);np.random.seed(SEED);torch.set_num_threads(threads);cv2.setNumThreads(1)
    if digest(baseline)!=BASELINE_SHA: raise ValueError("Baseline checksum mismatch")
    data, ds_sha=dataset(npz)
    tx,y=data["train"];vx,vy=data["val"]
    train,val=views(tx),views(vx)
    candidates=[]
    prev=torch.jit.load(str(baseline),map_location="cpu").eval()
    p=predict(prev,*val)
    candidates.append(("v3_frozen_imagenet",p,prev,{"kind":"existing model"}))
    print("V3 validation",report(p,vy),flush=True)
    for name in ("resnet18","efficientnet_b0"):
        p,m,details=candidate_fit(name,weights,train,val,y,vy,[128,224])
        candidates.append((f"retina_{name}_linear",p,m,details))
    p,m,details=finetune(weights,train,val,y,vy,epochs)
    candidates.append(("retina_resnet18_ordinal_finetune",p,m,details))
    # Fixed small ensemble search; validation-only accuracy, then F1 and QWK.
    configs=[([i],[1.],p) for i,(_,p,_,_) in enumerate(candidates)]
    for i,j in itertools.combinations(range(len(candidates)),2):
        for w in (.25,.5,.75):
            configs.append(([i,j],[w,1-w],w*candidates[i][1]+(1-w)*candidates[j][1]))
    ids=list(range(len(candidates))); configs.append((ids,[1/len(ids)]*len(ids),np.mean([c[1] for c in candidates],axis=0)))
    choice=max(configs,key=lambda x:score(x[2],vy))
    ixs,ws,valp=choice
    out=Path(output);out.mkdir(parents=True,exist_ok=True)
    selected=[candidates[i][0] for i in ixs]
    val_info=[dict(name=name,**report(p,vy),details=details) for name,p,_,details in candidates]
    lock={"selected":selected,"weights":ws,"validation":report(valp,vy),"candidate_metrics":val_info,"selection":"validation accuracy, then macro-F1 and QWK; fixed mixtures"}
    (out/"selection-lock.json").write_text(json.dumps(lock,indent=2)+"\n")
    print("FROZEN selection",json.dumps(lock),flush=True)
    # At this point selection is fixed; test is used ONCE for the new model.
    ensemble=Mixture([candidates[i][2] for i in ixs],ws).eval()
    example=(torch.zeros(1,3,128,128),torch.zeros(1,3,128,128))
    traced=torch.jit.trace(ensemble,example,strict=True)
    path=out/"retina-accuracy-research.pt";traced.save(str(path))
    test,ytest=data["test"]; testv=views(test)
    probs=predict(ensemble,*testv)
    model=torch.jit.load(str(path),map_location="cpu").eval()
    p2=predict(model,testv[0][:2],testv[1][:2])
    if not np.allclose(probs[:2],p2,atol=2e-4,rtol=2e-4): raise RuntimeError("Export parity failed")
    metrics=evaluate(np.log(probs.clip(1e-8)),ytest,1.)
    card={"schema_version":4,"scope":"PUBLIC_BENCHMARK_RESEARCH","clinical_validation":"NOT_VALIDATED","deployment":"NOT_PROMOTED_TO_SCREENING","dataset":DATASOURCE,"dataset_url":SOURCE_URL,"dataset_license":"CC BY 4.0","dataset_sha256":ds_sha,"split_counts":{"train":len(y),"validation":len(vy),"test":len(ytest)},"created_at":datetime.now(timezone.utc).isoformat(),"test_reuse":"V3 reported this same official test previously; V4 selection was validation-only. This is not an independent final cohort.","patient_disjoint":"NOT_VERIFIABLE_FROM_NPZ","external_validation":"NOT_PERFORMED","pretraining_sources":[dict(name=name,repository="https://huggingface.co/"+info["repo"],sha256=info["sha256"],license="MIT as listed by publisher",reported_training_datasets=["APTOS","EyePACS","DDR","IDRiD"],dataset_overlap="NOT_INDEPENDENTLY_VERIFIED") for name,info in SOURCES.items()],"selected_models":selected,"ensemble_weights":ws,"validation_metrics":lock["validation"],"validation_candidates":val_info,"validation_selection_metric":lock["selection"],"test_metrics":metrics,"artifact_sha256":digest(path),"artifact_bytes":path.stat().st_size,"export_parity_verified":True,"target_accuracy":.90,"target_reached":bool(metrics["accuracy"]>=.90),"warning":"Five-grade retinal severity benchmark only. No clinical validation, no patient-level independence proof, no deployment; do not tune further on this test."}
    (out/"accuracy-card.json").write_text(json.dumps(card,indent=2,allow_nan=False)+"\n")
    print("RESULT",json.dumps(metrics,indent=2),flush=True)
    return card

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--npz",required=True);p.add_argument("--weights",required=True)
    p.add_argument("--baseline",required=True);p.add_argument("--output",required=True)
    p.add_argument("--epochs",type=int,default=10);p.add_argument("--threads",type=int,default=6)
    a=p.parse_args();run(a.npz,a.weights,a.baseline,a.output,a.epochs,a.threads)
