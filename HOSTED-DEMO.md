# TRI-Netra hosted research demo

The original local application, model, image processing and referral logic are retained. `Dockerfile.railway` runs the FastAPI backend with CPU-only PyTorch and a fresh SQLite database seeded from the original procedural demonstration cases. It deliberately excludes existing databases and storage. Hosted demo data is shared, synthetic and disposable on replacement of the container. No clinical validation or trained model checkpoint is implied. The original model is initialized with prototype weights.

Set `TRINETRA_PUBLIC_DEMO=1` and `CORS_ORIGINS` to the exact Vercel production origin. Set the frontend's `VITE_API_BASE_URL` to the HTTPS backend URL and `VITE_PUBLIC_DEMO=true`. Public demo mode blocks patient registration, image uploads, manual free-text clinical data persistence, and demo deletion but retains synthetic case browsing, review/referral demonstrations, and network/synchronization simulation. For full local research workflow keep the public-demo flags off and follow the original setup. Do not use either deployment for actual clinical diagnosis or patient data.

Health check: /health. Public demo protection is not a clinical security or compliance implementation.
