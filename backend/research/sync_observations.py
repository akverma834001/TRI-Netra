"""Transfer only synthetic review observations to an explicitly selected API.
The original file is never deleted. Duplicate UUIDs yield the original receipt.
No patient records, images, labels, or credentials are exported.
"""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID
from typing import Literal

class Packet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    screening_id: str = Field(pattern=r"^SCR-DEMO-(?:0[1-9]|10)$")
    eye: Literal["OD", "OS"]
    reason: Literal["QUALITY", "UNCERTAINTY", "DISAGREEMENT", "ANNOTATION_REVIEW"]

def transfer(source, target, token=None, transport=None):
    url = urlsplit(target)
    if not url.hostname or url.username or url.password or url.query or url.fragment or not (
        url.scheme == "https" or (url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"})
    ):
        raise ValueError("Use an explicit HTTPS API URL (HTTP is allowed only for localhost testing)")
    path = Path(source)
    if path.stat().st_size > 64_000:
        raise ValueError("Observation packet exceeds 64 KB")
    data = json.loads(path.read_text())
    if not isinstance(data, list) or not 1 <= len(data) <= 100:
        raise ValueError("Provide a JSON array of 1–100 synthetic observations")
    events = [Packet.model_validate(item) for item in data]
    receipts = []
    with httpx.Client(timeout=20, follow_redirects=False, transport=transport, headers={"Authorization": "Bearer " + token} if token else {}) as client:
        for event in events:
            response = client.post(target.rstrip("/") + "/research/observations", json=event.model_dump(mode="json"))
            response.raise_for_status()
            result = response.json()
            if result.get("event_id") != str(event.event_id) or result.get("received") is not True or result.get("scope") != "SYNTHETIC_OBSERVATION_ONLY":
                raise RuntimeError("Invalid server acknowledgement; keep the input for replay")
            receipts.append(result)
    return receipts

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("packet"); p.add_argument("--target", required=True)
    args = p.parse_args()
    print(json.dumps(transfer(args.packet, args.target, os.environ.get("TRINETRA_SYNC_TOKEN")), indent=2))
