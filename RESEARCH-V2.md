# TRI-Netra 2.0 — Research engineering upgrade

**Do not use TRI-Netra to diagnose, triage or treat real patients.** The public Vercel / Railway installation still uses generated cases only. TrinetraNet, the existing neuro-symbolic screening model, remains a prototype. The new compact research model is a separate experiment runner; no new disease probabilities or medical thresholds have been enabled in the clinical-looking screening flow.

## Data acquisition and governance

Obtain approved, de-identified retinal images and matching expert labels from an authorized data provider. Verify each provider's current access, permitted research/commercial use, redistribution, and publication terms; do not put downloaded images, patient identifiers, or weights in GitHub. References (not downloaded):

- [APTOS 2019](https://www.kaggle.com/competitions/aptos2019-blindness-detection/data) — DR grading reference.
- [EyePACS](https://www.eyepacs.com/data-analysis) — request appropriate access; check the applicable competition or dataset terms.
- [Messidor-2](https://www.adcis.net/en/third-party/messidor2/) — provider access instructions; source suitable independent labels separately if needed.

For glaucoma, AMD and hypertensive retinopathy, source separately labelled data with actual eye-level expert labels. Do not convert generic "other abnormality" labels to disease-specific labels or infer negative labels from blank cells. A DR-only dataset does not train the other tasks.

## Reproduce the measured synthetic smoke run

From repository root in a Python environment with `requirements.txt` installed:

```bash
python -m backend.research.synthetic_smoke --output ./research-data --per-class-per-split 6
python -m backend.research.train --root ./research-data --manifest ./research-data/manifest.csv --output ./research-artifact --scope synthetic_smoke --epochs 5
python -m backend.research.edge --artifact ./research-artifact --image ./research-data/fixture-test-0-0.png
```

The reference run has 90 procedural fixtures (30 per split). Generated patient keys are fixture IDs, not people. The generator shares anatomy templates across splits: this is a **pipeline smoke test**, not independent clinical generalization. The measured model card is in `backend/app/research_smoke_result.json`. The test exact-match rate is low; this model is deliberately **not used in screening**. The bundled JSON is a historical experiment record, not a shipped checkpoint or a live score. Weights and the dataset are regenerated locally rather than published.

The TorchScript export and CPU prediction require no connection. Use only artifacts you created or obtained from a trusted authorized source. TorchScript deserialization is not safe for untrusted files. The quality gate can withhold predictions; any remaining probabilities are experimental.

## Train on authorized research data

Manifest columns:

```csv
image,patient_key,split,source,dr_grade,glaucoma,amd,hypertensive_retinopathy
```

- `image`: relative local image path under dataset root. `patient_key`: pseudonymous grouping key consistently mapped across sources, including paired eyes/repeated visits. Never include personal identifiers.
- `split`: train, calibration, or test. Choose splits by patient before training. Prefer independent external test sites/devices. Never use test outcomes to tune models.
- `source`: dataset or cohort label, not patient information.
- `dr_grade`: integer 0–4. Other disease labels: 0/1 only. Blank means *unknown*. An entirely unknown head is omitted. Every class must occur in each split of an enabled task.
- Validation rejects path traversal, duplicate file contents, patients crossing splits, absent classes and invalid labels. Near-duplicates, repeated images under inconsistent keys, cohort bias and label quality require additional manual/independent checks.

```bash
python -m backend.research.train --manifest /private/manifest.csv --root /private/retina --output /private/artifacts --scope authorized_research --confirm-authorized-data --epochs 20
```

The compact model learns only heads with labels via masked cross-entropy. It records separate calibration-split temperatures, held-out test confusion matrix, per-class recall, balanced recall, one-vs-rest AUROC, NLL, Brier and ECE, split counts, source names and artifact digest. Metrics characterize the supplied split only. Calibration does not establish diagnostic safety. Evaluation requires adequate sample size, confidence intervals, external cohorts, device/subgroup testing, adjudicated labels, prospective validation, clinical oversight and applicable regulatory review. No path automatically promotes a checkpoint into the existing TrinetraNet pipeline. TrinetraNet's optional trusted compatible checkpoint configuration remains unchanged.

## Live features

- Research Lab displays model provenance, enabled research tasks/limitations, actual stored smoke metrics, and a printable/exportable research result.
- Image gate now rejects undersized aperture and extreme brightness/clipping as well as blur; heuristic thresholds are not clinically calibrated.
- Longitudinal records compare actual same-eye images across two distinct visits where available: no invented visits, disease-progression estimate, image registration or physiological digital twin.
- Reports show recorded quality, provisional grade, model version, review and referral history; JSON download or browser Print/Save as PDF. No patient name, phone, or unverified diagnoses are in the report response. Local records still require appropriate governance.
- The synthetic research observation outbox is real HTTP delivery (not the older network simulator). It saves bounded enumerated records locally, retries when the browser reconnects or the user clicks Sync, and removes each only once its UUID receipt has been stored by the backend. Replays with the same UUID and content return the original receipt; different content conflicts. No images, notes or patient details enter this outbox; server allows only the ten staged synthetic case IDs. It works while the cached application shell is available. It does not sync full clinical records, transfer images or guarantee server durability if ephemeral storage resets. Use a single tab to manage the small browser-local demo queue.
- Public build caches only immutable asset files and the application shell via a service worker. It does not cache API responses, reports, real records, or media. First online visit required. Training, evaluation and edge inference are local CPU tasks, not Railway tasks.
- English/Hindi support in the new lab extends existing language settings; not a complete translation of all legacy messages.
- Strict private research mode (`TRINETRA_REQUIRE_AUTH=1`) now offers sign-in/sign-out, keeps sign-in token in memory, and bearer-protected image retrieval. Role switch is disabled. Local role checks are limited; real patient access is not authorized by this prototype. Deployment must additionally implement facility/object-level authorization, encrypted persistent storage, secure key management, access logging/retention, independent security review, and operational governance before any clinical data use.
- Public shared demo stays synthetic-only. Hosting plan, sleep settings and resource limits unchanged. For persistence use an explicitly provisioned data volume and `TRINETRA_DATA_DIR` when approved.

## Tests

Run from a fresh temporary data directory as documented in HOSTED-DEMO.md. New regressions cover exposure/aperture rejection, deterministic fixtures, patient leakage, missing multi-task labels, training/calibration/export/edge prediction, report structure, synthetic receipt idempotency and strict authorization. Keep external clinical datasets, generated images, credentials, compiled artifacts and private model files out of GitHub.

For a one-command isolated regression run on a machine with Python/Node dependencies available: `bash scripts/check-research.sh`. It seeds only fresh temporary fixture databases, runs the backend suites in separate modes, and builds the frontend. It does not use deployment credentials or trigger hosting changes.
