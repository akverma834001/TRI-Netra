# TRI-Netra high-resolution retinal research
**Research only. Not approved or validated for diagnosis, referral or treatment.** The original SEE → UNDERSTAND → ACT logic, screening model and hosting configuration are unchanged. The goal remains 90% exact five-grade accuracy, not a promise.

## Dataset and protocol

- Source: [MedMNIST+ RetinaMNIST (DeepDRiD)](https://doi.org/10.5281/zenodo.10519652), CC BY 4.0. This experiment uses the [224×224 WebP Parquet encoding](https://huggingface.co/datasets/danjacobellis/retinamnist_224) of its original 1,080 training, 120 validation, 400 test images, **not an independent new test cohort**. The previous 128px views used the same underlying images. WebP compression may affect the results.
- Each split is checksum-verified, image count/grade/RGB dimensions are checked, and decoded duplicate images spanning the splits are rejected. Patient-level separation cannot be independently checked because the image archive does not include patient identifiers.
- Frozen fundus-specific ResNet18, EfficientNet-B2, and small DINOv2 vision transformer source weights from [ClementP](https://huggingface.co/ClementP) (MIT as labelled by publisher; reported training sets APTOS, EyePACS, DDR, IDRiD; actual patient overlap unaudited). Load only verified safetensors.
- Extract the learned retinal representations from raw, horizontal-flipped and luminance-CLAHE images. Preserve the transferred ordinal severity score and full feature vectors. Train regularized multiclass and cumulative-ordinal logistic heads (including score-only options); enforce monotonic cumulative probabilities. Select head and small fixed mixture on validation accuracy + 0.5×macro-F1 + 0.2×quadratic weighted kappa. Calibrate on validation only. 
- Write the selection lock, prune unused inference backbones, export the model, and verify eager/TorchScript/cached prediction parity on eight validation images in two batch sizes before loading test images/grades. Evaluate all 400 images once using the exported artifact, with no class merging, abstention, or sample exclusions for exact grading. Never adjust the model or thresholds using reported test results.
- Research models are not promoted to the screening workflow. Binary and confidence-subset metrics are distinct and cannot be represented as the five-grade accuracy.

## Reproduce locally

Install the required CPU/CUDA PyTorch pair and research requirements. Fetch the three split parquet files from the linked mirror into a private directory named `train.parquet`, `validation.parquet`, and `test.parquet`; their SHA-256 hashes are in `backend/research/highres_accuracy.py`. Fetch source `model.safetensors` from each of the three publisher repositories named `ClementP/FundusDRGrading-resnet18`, `ClementP/FundusDRGrading-efficientnet_b2`, and `ClementP/FundusDRGrading-vit_small_patch14_dinov2` (name files `resnet18-retina.safetensors`, `efficientnet_b2-retina.safetensors`, `vit_small_patch14_dinov2-retina.safetensors`). The script checks the expected source hashes before use.

```sh
python -m pip install -r requirements-research.txt
python -m backend.research.highres_accuracy \
  --data /local/retina224-parquet --weights /local/verified-weights \
  --output /local/highres-research --threads 6
```

The model accepts two RGB NCHW float tensors in [0,1]: 224×224 original and luminance-CLAHE views. The ZIP artifact contains the TorchScript checkpoint, selection lock, and model card. These are kept private; no raw retinal images or patient metadata are committed. Production does not load the checkpoint.

## Measured results (V3.2) — 400 RetinaMNIST images

| Metric | V3.1, 128px | V3.2, 224px WebP |
|---|---:|---:|
| Exact 5-grade test accuracy | 66.25% | 69.25% |
| Correct / all test images | 265/400 | 277/400 |
| Validation exact grade accuracy | 70.00% | 76.67% |
| Macro F1 | 0.465 | 0.551 |
| Balanced accuracy | 46.90% | 54.12% |
| Quadratic weighted kappa | 0.751 | 0.819 |
| Binary grade 2+ vs 0–1 accuracy | 88.25% | 90.25% |
| Binary AUROC | 0.950 | 0.969 |
| Mild grade 1 recall | 4.35% | 17.39% |
| Proliferative grade 4 recall | 10.00% | 30.00% |
| High-confidence subset accuracy only | 94.59% | 91.72% |
| High-confidence subset coverage | 27.75% | 42.25% |

The validation-selected 50/50 ResNet18 + EfficientNet-B2 ordinal-head
ensemble classified **277/400 (69.25%)** images into their exact grade,
a 3.00 percentage-point improvement over V3.1. Its image-level bootstrap
95% CI is 65.00–73.76%; this is not a patient-level interval. Its separately
defined, fixed-threshold binary grade 2+ vs 0–1 research endpoint classified
**361/400 (90.25%)**, with 84.44% sensitivity and 95.00% specificity. These
are not the same metric. Mild and proliferative recall remain weak
(17.39% and 30.00%). The **90% exact five-grade target remains unmet**.
The high-confidence subset accuracy is 91.72% on only 169/400 images.
All grades and all 400 images are included in exact and binary headline results.

The original RetinaMNIST test cohort was already reported in V3 and V3.1;
these numbers are a repeat benchmark with different input resolution and
encoding, not an independently validated clinical result. Do not promote
the research checkpoint into screening or tune based on this test. The
DINOv2 candidate was not selected, and the exported model omits it.
See [the complete model card](backend/app/research_highres_card.json).

## New independent cohort preparation

[FDR26 v3, Lamti et al. (2026)](https://doi.org/10.5281/zenodo.23101200), CC BY 4.0, supplies 3,000 retinal images from 1,918 patients with five ophthalmologist-graded ALFEDIAM stages. These correspond to broad diabetic-retinopathy severity categories, but are **not an identical ICDR grading benchmark**. Its metadata spreadsheet was verified against the publisher's MD5 hash. Only image ID and grade were used to form the stratified group partitions, not demographics or other clinical metadata.

| Fixed split | Images | Distinct patients | Grade 0 / 1 / 2 / 3 / 4 |
|---|---:|---:|---|
| Train | 1,919 | 1,227 | 323 / 448 / 372 / 405 / 371 |
| Validation | 480 | 308 | 81 / 112 / 93 / 101 / 93 |
| Independent held-out test | 601 | 383 | 101 / 141 / 118 / 126 / 115 |

The split is deterministic and patient-disjoint, pinned to scikit-learn 1.8.0 and checked against its recorded assignment fingerprint. The image archive (1.7 GB) timed out on download. This is **metadata-only preparation**, not completed independent training or test accuracy. The plan is reproduced with:

```sh
python -m backend.research.fdr26_split \
  --metadata /local/metadata_classification_DR.xlsx --output /local/fdr26-plan.json
```

The aggregate plan is available at `backend/app/research_fdr26_plan.json`. No pseudonymous patient or image identifier is published. Once the original image archive is available, verify its published MD5, match every image to its grading record, check duplicate content and patient separation, then use only development patients for training/selection. Keep 601 test images untouched until the new experiment is locked. Do not compare the FDR26 result directly with RetinaMNIST+ as if they were the same cohort.


When the original fundus ZIP is available, a separate runner validates the
publisher's archive checksum, indexes image IDs against the spreadsheet (no
archive extraction), checks duplicates across the fixed patient splits and
letterboxes full-field images without changing grade labels:

```sh
python -m backend.research.fdr26_archive \
  --metadata /local/metadata_classification_DR.xlsx \
  --archive /local/Fundus_FDR26.zip \
  --weights /local/verified-weights --output /local/fdr26-first-run --threads 6
```

The archive loader has synthetic-format regression tests; the actual FDR26 ZIP
has not been available, so its original file layout and images have not yet
been exercised. This runner is not a measured result.



## FDR26 shared-copy single-attempt research runner (336px)

The FDR26 original metadata checksum and fixed patient-grouped split are
required. The shared-directory route supports one missing **training** image
only and byte-identical alternate filename copies, with no missing validation
or test images. It must be marked as a user-shared copy; its source ZIP MD5 is
not certified. It audits raw bytes, decoded RGB, and losslessly normalized
336px pixels, drops entire development patient groups that match test or
validation content, and deduplicates/conflict-filters development images.
All original 601 test images remain. Exact-content groups are weighted equally
in a supplementary test metric, and source pretraining overlap and near
duplicates are not independently ruled out.

The private development-only cache can be rebuilt incrementally using
the precompute_fdr26 module, with the same three retinal source backbones
and raw, horizontal flip, and CLAHE features. The extended research runner
compares regularized logistic/ordinal heads and small ordinal-regularized MLPs,
then selects a fixed pairwise ensemble using validation exact grade accuracy
with macro-F1 and quadratic weighted kappa as tie-breakers. Test inference
is allowed once, after selection lock and export parity. The 90% goal is not
an achieved metric until measured. FDR26 ALFEDIAM grades are not identical to
RetinaMNIST ICDR grade labels; compare only within the same cohort/protocol.

Use a private root holding the official metadata, matching user-shared file
manifest, source weights and image files or verified lossless processed copies:

    python -m backend.research.precompute_fdr26 --root PRIVATE_DATA --threads 7
    python -m backend.research.fdr26_shared --root PRIVATE_DATA --output PRIVATE_OUTPUT --threads 7

Neither raw images nor patient IDs belong in the public repository. The clinical
screening workflow, its prototype status, and its previous benchmark card are
unchanged. The standalone tests in test_fdr26_shared_research.py use synthetic
inputs only, and do not establish clinical accuracy.

Once the complete immutable image-content audit has been saved privately,
the precompute_fdr26 --audited mode can skip quarantined development rows
without changing the selection or test protocol. Candidate heads are
checkpointed only for development data: source-code/runtime versions,
exact selected feature/label bytes, and candidate indices are hashed before
reuse. This lets a resumed experiment retain actual completed training and
validation work rather than repeating it. No test outcome is cached for
candidate selection.

For a resumable single-attempt evaluation, use the stronger two-phase boundary:

    python -m backend.research.fdr26_shared --root PRIVATE_DATA --output PRIVATE_OUTPUT --threads 7 --prepare-only
    python -m backend.research.fdr26_locked_eval --root PRIVATE_DATA --output PRIVATE_OUTPUT --threads 7

The first command stops after the selection is locked and eager/cached/exported
predictions pass validation parity, before any test image is loaded. The second
command binds the frozen artifact, selection lock, integrity record, exact test
order, preprocessing implementation and runtime to immutable private batch
predictions. It can resume the remaining batches of the same model after an
interruption, refuses mismatched fragments or a completed test card, and never
fits a model or selects a candidate. The synthetic regression test simulates an
interrupted 601-case test and verifies that completed batches are not repeated.
