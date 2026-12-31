"""Bounded, process-local aggregate telemetry; never retain a URL, IP, identifier or image."""
from collections import deque
from threading import Lock
from time import perf_counter
import math

_lock = Lock()
_samples = deque(maxlen=2048)

def record_request(status: int, elapsed: float):
    with _lock:
        _samples.append((int(status), max(0.0, elapsed * 1000)))

def operational_snapshot():
    with _lock:
        samples = list(_samples)
    latencies = sorted(ms for _, ms in samples)
    def percentile(q):
        return round(latencies[max(0, math.ceil(q * len(latencies))-1)], 1) if latencies else None
    return {
        "scope": "RECENT_PROCESS_REQUESTS",
        "sample_count": len(samples),
        "max_samples": 2048,
        "server_errors": sum(status >= 500 for status, _ in samples),
        "client_errors": sum(400 <= status < 500 for status, _ in samples),
        "p50_ms": percentile(.5), "p95_ms": percentile(.95),
        "clinical_drift": "NOT_MEASURABLE_WITHOUT_LABELLED_PRODUCTION_COHORT",
        "resets_on_process_restart": True,
    }
