"""Resume lossless data preparation; test images are integrity-checked, never inferred here."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time
import uuid
import cv2
from .fdr26_shared import assignments,index_manifest,preprocess_one

def run(root):
    cv2.setNumThreads(1)
    root=Path(root)
    a,_=assignments(root/"metadata_classification_DR.xlsx")
    index,_=index_manifest(root/"drive-filelist.private.json",a)
    names=sorted(n for ns in index.values() for n in ns)
    done=set()
    while len(done)<len(names):
        ready=[n for n in names if n not in done and ((root/"images"/n).exists() or (root/"processed"/(n+".json")).exists())]
        if not ready:
            if (root/"download-failures.private.json").exists() and json.loads((root/"download-failures.private.json").read_text()):raise RuntimeError("Download incomplete")
            time.sleep(3);continue
        with ThreadPoolExecutor(max_workers=2) as pool:
            for n,_ in zip(ready,pool.map(lambda n:preprocess_one(root,n),ready)):
                done.add(n)
                if len(done)%100==0:print("Lossless preprocessing",len(done),"/",len(names),flush=True)
    print("Lossless preprocessing finished",len(done),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",required=True);a=p.parse_args();run(a.root)
