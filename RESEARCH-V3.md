# TRI-Netra 3.0 — research engineering and real-image benchmark

**Not a medical device. Not clinically validated.** The hosted three-eye workflow remains a synthetic demonstration. The new checkpoint is an independent retinal disease severity **research** experiment, not a promoted screening model.

## Real benchmark

Source: RetinaMNIST+ 128×128 (MedMNIST v3.0, derived from DeepDRiD), official archive [Zenodo DOI 10.5281/zenodo.10519652](https://doi.org/10.5281/zenodo.10519652), RetinaMNIST images licensed CC BY 4.0. Credit the MedMNIST and DeepDRiD authors. Dataset checksum and full results are recorded in [the benchmark card](backend/app/research_benchmark_card.json). No raw images or downloaded dataset are committed. Public benchmark data are not a license to use this system for patient care.

1,080 official train, 120 validation, 400 test images. Exact cross-split image duplicates were checked; patient identities are unavailable in the NPZ, so patient-level independence cannot be verified. ImageNet frozen ResNet18 and EfficientNet-B0 features, raw and luminance CLAHE views; flip-based augmentation and test-time averaging. Regularized linear heads selected by validation macro F1 and quadratic weighted kappa, with temperature calibration on validation. ResNet18 was selected. No test-based hyperparameter modifications were performed.

| Held-out metric | Actual result |
|---|---:|
| Exact five-grade accuracy | 55.75% (223/400) |
| Image-level bootstrap 95% interval | 51.0–60.8% |
| Balanced accuracy | 45.55% |
| Macro F1 | 0.443 |
| Quadratic weighted kappa | 0.629 |
| Macro one-vs-rest AUROC | 0.807 |
| Grade 2+ vs grade 0–1 AUROC | 0.876 |
| Grade 2+ sensitivity at threshold 0.5 | 75.0% |
| Grade 2+ specificity at threshold 0.5 | 82.73% |
| Confidence >=0.70: accuracy among assessed | 82.5%, **only 30% coverage** |

Neither the binary grade threshold nor the abstention experiment constitutes clinical validation or complete test accuracy. Grade 4 recall is only 20%. Do not use it to reassure or triage patients. No evaluation for glaucoma, AMD or hypertensive retinopathy was performed. Real improvements require more representative disease-labelled data, larger/fine-tuned models, patient-grouped tuning and a genuinely independent final cohort. An 85–90% five-grade target is aspirational, not a guarantee.

## Reproduce locally

Download the exact `retinamnist_128.npz` from the DOI above; do not put the archive or model into git. Set up a local CPU or GPU torch/torchvision pair and install `requirements-research.txt`.

```sh
python -m backend.research.benchmark --npz /path/to/retinamnist_128.npz --output research-artifact --threads 6
```

The output is a TorchScript checkpoint (44,937,436 bytes in this run) and a JSON card with SHA-256, confusion matrix, calibration, class-wise performance and limitations. The exported weights are verified against held-out probabilities; the trained artifact is not shipped to Railway/Vercel. Keep test data locked for reporting; do not tune against its results. TorchScript accepts two float32 NCHW tensors of RGB 128×128 images normalized to [0,1], raw and luminance CLAHE as defined by the benchmark. Use only trusted checkpoints. V2 synthetic smoke and original workflow remain separate.

## Operational upgrades

- Research Lab presents full benchmark accuracy, per-grade recall, confusion table, AUROC, coverage and limitations. API `/research/status` returns the real card, not fabricated clinical metrics.
- Recent-process API telemetry tracks bounded p50/p95 latency and response error counts; no raw URLs, image content or IDs. Restarts reset metrics; clinical drift requires labelled outcomes.
- Public demo refuses to start with non-demo patient/screening/image IDs. Public media paths are allowlisted to known synthetic artifact names. Private mode uses shorter tokens, login throttling and role gates for sensitive endpoints; printable referral fields are HTML escaped and frame sizes are bounded. This is defense-in-depth, **not** complete multi-tenant or patient-level authorization. Private mode assumes a single trusted research organization; do not onboard patient data without access and compliance review.
- SQLite default: WAL, busy timeout, indexes and explicit schema migrations. Optional private `TRINETRA_DATABASE_URL=postgresql+psycopg://...` and `pip install -r requirements-postgres.txt`; no paid DB is provisioned, no automatic migration of data. PostgreSQL connections require `TRINETRA_REQUIRE_AUTH=1`; production PostgreSQL restore/migration still needs deployment-specific testing.
- Keep `TRINETRA_DATA_DIR` private, optionally mount persistent storage. For a consistent local SQLite DB backup: `python scripts/backup-sqlite.py /private/trinetra.db /private/snapshot.db`. This does not copy images/media; back those up separately under the same governance controls. Never upload a private database to public hosting or git.
- Browser offline queue automatically retries on reconnect and every 30 seconds when visible; acknowledged items only are deleted. The new `python -m backend.research.sync_observations packet.json --target https://YOUR_RESEARCH_API` transfers structured synthetic event batches over HTTPS. Private research endpoint needs a specialist or ML account token passed through `TRINETRA_SYNC_TOKEN`. Input is a JSON array of 1–100 objects, each containing exactly event_id (UUID), screening_id (SCR-DEMO-01 through SCR-DEMO-10), eye (OD/OS), reason (QUALITY, UNCERTAINTY, DISAGREEMENT or ANNOTATION_REVIEW). Source stays unchanged; replays use idempotent receipts. No patient data or images transfer; legacy sync is still explicitly a simulation.
- Regression suite: `bash scripts/check-research.sh`. A manual/PR GitHub Actions configuration is provided; no secrets, large model, benchmark data or hosting-plan changes are required.

The original SEE → UNDERSTAND → ACT research workflow and English/Hindi interface remain.
