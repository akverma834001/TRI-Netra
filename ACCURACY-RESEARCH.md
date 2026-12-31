# TRI-Netra 3.1 — five-grade accuracy optimisation

**Research experiment only. Do not use for diagnosis, referral or patient care.** The original SEE → UNDERSTAND → ACT demo and screening weights remain unchanged. The goal is 90% exact five-grade diabetic-retinopathy classification, not a guarantee. No image exclusions, grade merging, synthetic test cases, test-set optimisation or confidence filtering are used to calculate headline accuracy.

## Data and provenance

- Official [RetinaMNIST+ 128×128 (MedMNIST v3.0)](https://doi.org/10.5281/zenodo.10519652), derived from DeepDRiD, CC BY 4.0. Fixed official split: 1,080 training, 120 validation, 400 test. SHA-256 and duplicate checking follow the V3 benchmark. Patient IDs are not in the archive, so patient-level separation cannot be verified.
- Retinal-specific pretrained [ResNet18](https://huggingface.co/ClementP/FundusDRGrading-resnet18) and [EfficientNet-B0](https://huggingface.co/ClementP/FundusDRGrading-efficientnet_b0) from ClementP's Fundus Grading collection, as labelled MIT by the publisher. The publisher reports training with APTOS, EyePACS, DDR and IDRiD; source-patient overlap has not been independently audited. Both safetensors files were SHA-256 checked against the publisher.
- Original TRI-Netra V3 trained checkpoint preserved as a reference candidate.

## What changed

1. Extract retinal-specific features from two pretrained networks at 128 and 224 input sizes. The source images are 128×128; 224 is an interpolation, not a higher-resolution data source.
2. Train regularized five-class linear heads over raw and luminance-CLAHE retinal features, with horizontal flip averaging. Choose head on validation.
3. Fine-tune the last two ResNet18 residual stages and an ordinal-initialized head over ten epochs using class-weighted cross-entropy and cumulative ordinal loss. Augment only training images; select checkpoint using validation.
4. Select a single candidate or fixed-grid probability mixture by validation exact accuracy, then macro-F1 and quadratic weighted kappa. Lock the selection first. Run the official full 400-image test once for the selected experiment and check TorchScript export parity.
5. Keep V3 and new results separate in the Research Lab. The V3 test was already published, so the new test run is a repeat benchmark rather than independent confirmation. No automatic promotion to the screening model is performed.

## Reproduce (CPU)

Obtain the original V3 checkpoint from its saved research artifact and the two publisher safetensors (do not commit binaries or data). Check the card's hashes before running.

```sh
python -m pip install -r requirements-research.txt
python -m backend.research.accuracy_upgrade \
  --npz /local/retinamnist_128.npz \
  --weights /local/verified-retina-weights \
  --baseline /local/retinamnist-research.pt \
  --output research-artifact/accuracy-upgrade --epochs 10 --threads 6
```

In the weights directory, name the two files `resnet18-retina.safetensors` and `efficientnet_b0-retina.safetensors` respectively; the runner checks their published SHA-256 values and rejects a mismatch.

The generated JSON card lists validation candidates, locked mixture, full-test metrics and the 90% target flag. A local TorchScript model takes raw and luminance CLAHE RGB NCHW tensors in [0,1] scaled to 128×128; the internal model may rescale inputs to 224. Only trusted exported checkpoints should be loaded. The production demo exposes metrics only; it does not load these weights.

## Measured results — same 400 official test images

| Metric | V3 baseline | New validation-selected ensemble |
|---|---:|---:|
| Exact five-grade accuracy | 55.75% (223/400) | **66.25% (265/400)** |
| Validation accuracy | 67.50% | 70.00% |
| Macro F1 | 0.443 | 0.465 |
| Quadratic weighted kappa | 0.629 | 0.751 |
| Balanced accuracy | 45.55% | 46.90% |
| Macro one-vs-rest AUROC | 0.807 | 0.875 |
| Grade 2+ vs 0–1 accuracy, fixed 0.5 threshold | 79.25% | 88.25% (353/400) |
| Grade 2+ vs 0–1 AUROC | 0.876 | 0.950 |
| Grade 2+ sensitivity / specificity | 75.00% / 82.73% | 79.44% / 95.45% |
| High-confidence subset accuracy (confidence ≥ 0.70) | 82.50% | 94.59% |
| High-confidence subset coverage | 30.00% | **27.75% (111/400)** |

**90% exact-grade target not reached.** Validation selected a 50/50 probability ensemble of retinal EfficientNet-B0 (linear head on retinal features at interpolated 224) and retinal ResNet18 ordinal fine-tune (best validation epoch 7 of 10). The image-level bootstrap 95% interval of the new exact accuracy is 61.50–70.75%; it is not patient-level.

Per-grade recall changed from 75.86%, 47.83%, 32.61%, 51.47%, and 20.00% to 91.95%, **4.35%**, 57.61%, 70.59%, and **10.00%** for grades 0 through 4. Mild and proliferative grades are substantially worse. The additional binary and confidence-subset results are distinct metrics, not a 90% overall accuracy result; the subset assesses only 111/400 images. Neither grade threshold nor confidence threshold is clinically validated. Retain both cards and do not deploy the model in screening.

Full [machine-readable experiment card](backend/app/research_accuracy_card.json) and trained-weight hash are included. Source data and checkpoint binary are not committed to the repository.

## Next credible experiment

Larger, genuinely high-resolution labelled fundus images, a CUDA GPU for fine-tuning stronger models, patient-grouped training/validation and a fully new, untouched, independent evaluation cohort. The current small sample cannot establish clinical accuracy, even if a future model achieves 90% on this benchmark. Do not select a model or adjust thresholds based on the reported test results.
