# TRI-Netra hosted research demo

The original local application, model, image processing and referral logic are retained. `Dockerfile.railway` runs the FastAPI backend with CPU-only PyTorch and a fresh SQLite database seeded from the original procedural demonstration cases. It deliberately excludes existing databases and storage. Hosted demo data is shared, synthetic and disposable on replacement of the container. No clinical validation or trained model checkpoint is implied. The original model is initialized with prototype weights.

Set `TRINETRA_PUBLIC_DEMO=1` and `CORS_ORIGINS` to the exact Vercel production origin. Set the frontend's `VITE_API_BASE_URL` to the HTTPS backend URL and `VITE_PUBLIC_DEMO=true`. Public demo mode blocks patient registration, image uploads, manual free-text clinical data persistence, and demo deletion but retains synthetic case browsing, review/referral demonstrations, and network/synchronization simulation. For full local research workflow keep the public-demo flags off and follow the original setup. Do not use either deployment for actual clinical diagnosis or patient data.

Health check: /health. Public demo protection is not a clinical security or compliance implementation.

## Integrity and local configuration

- Validation reports compare stored predictions with the ten generated severity-reference eyes from cases A–E. Abstentions and missing results are counted separately. No clinical accuracy, training experiment, or independently fitted calibration is claimed. Other synthetic cases exercise different pipeline branches.
- The deployed screening model remains untrained. A separate experimental local training path is documented in RESEARCH-V2.md. To load an explicitly supplied compatible PyTorch state dict for local research, set `TRINETRA_MODEL_CHECKPOINT=/path/to/checkpoint.pt` (ignored in public-demo mode). Loading a checkpoint does not establish clinical validity. Use only trusted, licensed, labelled datasets and evaluate patient-disjoint splits before publishing metrics.
- Keep `TRINETRA_PUBLIC_DEMO=1` for the hosted app. Its role selector is a synthetic demo convenience, not identity verification. Optional `TRINETRA_REQUIRE_AUTH=1` disables anonymous fallback and role switching in non-public API research mode; it skips default demo accounts, so provision non-demo accounts first. Use a strong `TRINETRA_SECRET_KEY` for stable sessions. The browser research UI now supports strict sign-in and authenticated retinal images. This optional mode is not a complete secure clinical application.
- The default container storage is disposable. To enable a persistent volume later, mount it at `/data` and set `TRINETRA_DATA_DIR=/data`. The database will be stored separately from media in that root. Moving the data root does not copy the old database. Back up any data that matters before changing the setting. The current low-cost hosted configuration remains unchanged.
- The network center simulates a local queue only. Its synced state is not proof of remote delivery. No external clinical synchronization service is configured. The new Research Lab can actually send enumerated synthetic observations from a browser-local queue to the backend and verify idempotent receipts; see RESEARCH-V2.md.

In a fresh private research data root, provision an authenticated API account using
`TRINETRA_REQUIRE_AUTH=1 python -m backend.app.provision_user researcher ophthalmologist --name "Research User"`.
The command prompts for the password without echoing it. Do not reuse the demonstration usernames or passwords. This mode does not make the application suitable for real patient information.
