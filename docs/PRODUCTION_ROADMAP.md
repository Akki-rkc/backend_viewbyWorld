# View By World: production status and improvement roadmap

Updated: 25 December 2026

This document records the production-oriented changes currently present in the source and the next improvements that would make the marketplace more reliable under real traffic. “Implemented” means code exists in this workspace; it does not mean the change has been pushed to GitHub or deployed to Render.

## Implemented in the current source

- **Health check:** `GET /healthz` performs a `SELECT 1` against PostgreSQL. It returns `200` with a small JSON response when the database is reachable, otherwise `503`. Set Render's Health Check Path to `/healthz`.
- **Credentialed CORS:** allowed API origins are read from `CORS_ALLOWED_ORIGINS` (falling back to `PUBLIC_APP_URL`), and middleware runs before security redirects so approved origins receive headers on every API response.
- **Render HTTPS handling:** application-level SSL redirect defaults off because Render redirects public HTTP at its edge; secure cookies and HSTS remain enabled in production. Self-hosted deployments can explicitly turn app redirects on when their TLS proxy setup requires them.
- **Database and API load:** frequently used photo and viewing-history lookups have PostgreSQL indexes; catalog responses use short browser caching with stale-while-revalidate; serializers eager-load related owner/category data and aggregate review counts in fewer queries.
- **Image delivery:** approved watermarked previews can use Cloudinary transformation URLs and its CDN. API-protected originals, private-gallery images, and non-public previews continue to use access-checked routes. New storage configuration does not automatically migrate old local uploads.
- **Neural image models:** the backend Docker build downloads and SHA-256 verifies the pinned U²-Net-p and 3× super-resolution ONNX files into `/app/models`. The production Compose overlay no longer masks image-bundled models with an empty host directory.
- **Runtime concurrency:** the Waitress thread count is configurable with `WAITRESS_THREADS` (default `4`). PostgreSQL connections configured through `DATABASE_URL` use connection health checks.
- **User feedback and CSRF recovery:** success and error notices disappear after three seconds and can be dismissed immediately. API failures show returned validation details where available and clearer fallbacks for offline/network, expired session, permission, missing item, rate limiting, and server errors. The frontend bootstraps a missing CSRF token and retries once after a response that Django identifies as a stale/missing CSRF token.
- **Authentication protections:** Django session authentication, CSRF protection, secure production cookies, email OTP for registration and email changes, optional authenticator 2FA, and per-IP authentication throttles are already present. The app does not use JWT.
- **Cold-start and catalog feedback:** Explore displays accessible loading skeletons, a persistent retry action after catalog request failures, and separate filtered-empty and genuinely-empty messages. A photographer receives a studio link; a signed-out visitor can start photographer registration.
- **Production sample catalog:** `seed_public_catalog` idempotently publishes the bundled generated demo photos under an existing photographer account. It only reports a dry run until `--apply` is passed and does not create accounts or change roles.

## Recommended next steps, in order

### 1. Deploy and run the sample catalog command

Push and deploy the backend and frontend source to their separate Git repositories. Confirm `/healthz` reports `200`, then run the documented `seed_public_catalog` dry run and apply it for an existing photographer account to populate the public catalog. Confirm the frontend build has the correct `VBW_API_ORIGIN` and that CORS/CSRF origins exactly match the deployed frontend domain.

### 2. Add deployment checks to CI

Run Django system checks and the existing targeted backend tests on each backend change; run Angular production build and existing smoke checks on each frontend change. Fail the deployment when these checks fail. This catches configuration and build regressions before Render serves the new version.

### 3. Make large collections scale predictably

Keep every list endpoint paginated, including creator portfolios, map results, private galleries and admin queues. Add explicit page limits and stable ordering, then add “load more” or incremental map loading in the UI. This avoids returning thousands of photo records and image URLs in one response. Preserve existing response contracts or version any API shape change.

### 4. Add operational visibility and backup recovery

Track request latency, 4xx/5xx rates, database connection pressure, storage failures, and email/payment callback failures. Keep structured logs free of secrets and personal data. Schedule PostgreSQL backups, store them outside the application container, and periodically verify that a backup can be restored. Add alerts for failed health checks and sustained error spikes.

### 5. Scale visual search when catalog size warrants it

The current local CLIP model and similarity ranking are suitable for the prototype, but scanning and ranking large candidate sets will eventually become CPU-bound. Benchmark with representative catalog sizes first. If needed, move embeddings to PostgreSQL `pgvector` with an approximate-nearest-neighbor index, retain metadata filters in SQL, and move expensive image analysis to the existing worker path. Confirm the target PostgreSQL plan supports the extension before adopting it.

### 6. Harden external services before accepting real payments

Use a verified production email sender, protect Cloudinary and payment secrets in Render only, configure upload limits and abuse monitoring, and test provider webhooks with retries and idempotency. Keep Razorpay live mode disabled until account approval, live credentials, webhook configuration, refund handling and reconciliation have all been verified.

## Current production limits

The marketplace still needs account-specific deployment verification. Several advanced experiences are explicitly simulations or heuristic tools (for example, simulated payouts, CSS 3D exhibition, image quality estimation and copyright candidate matching). The current code does not provide a formal uptime/SLO target, automated alerting, tested disaster-recovery process, or load-test results. Treat these as remaining operational work before making public availability or scale claims.

The current Render backend is on a Free instance, which can spin down and add 50 seconds or more to the first request after inactivity. The frontend retry state helps a failed request recover, but it cannot remove that platform cold-start delay. Live OTP delivery must use a sender reachable from Render; Gmail SMTP is blocked on Render Free, so configure a Resend key and verified sender before treating email verification as production-ready. Cloudinary integration is implemented; validate a real upload and redeploy persistence with the configured account before relying on it for uploads.

## Deployment checklist

- Backend Render Health Check Path: `/healthz`.
- Backend environment: production secret, allowed host, database URL, frontend public URL, matching CORS and CSRF origins, and intended SMTP/Cloudinary credentials.
- Frontend build environment: `VBW_API_ORIGIN` set to the backend origin with no `/api` suffix.
- Confirm media previews load from the expected Cloudinary account and private/original media still requires application authorization.
- Check Render deploy logs and live browser flows after both repositories finish deploying.
- Confirm the backend Docker build log includes successful verification for both `u2netp.onnx` and `super-resolution-10.onnx`; then retry 3× neural super-resolution and neural background segmentation.
- In Render Shell, run `python manage.py seed_public_catalog --creator-email <photographer-email>` first, inspect the count, then add `--apply` to publish generated sample listings.
- Verify one real upload in Cloudinary and confirm its preview and original remain available after a backend redeploy.
- On Render Free, set `RESEND_API_KEY` and a verified `DEFAULT_FROM_EMAIL`; then test registration OTP and email-change OTP end to end.
- Verify catalog retry, registration/login, upload, cart, checkout, and payment retry on the deployed frontend. Record provider failures with their `X-Request-ID`.
- Do not commit environment files, API secrets, SMTP app passwords, database URLs or generated secret keys.
