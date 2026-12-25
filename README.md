# View By World API

Django REST API and PostgreSQL data layer for View By World.

## Local setup

From this repository root, start the local database with `docker compose up -d db`, create a virtual environment, install `requirements.txt`, then run:

```powershell
python manage.py migrate
python manage.py runserver
```

The Compose database is published at `127.0.0.1:55432`. Set `POSTGRES_PORT=55432` when running Django locally. Set `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_HOST` for another local database. `DATABASE_URL` is supported for hosted PostgreSQL.

## Render web service

Create a Docker web service from this repository. Render detects `Dockerfile`. Attach a Render PostgreSQL database and set `DATABASE_URL` to its internal URL. The Docker startup command applies migrations before starting Waitress, so a locked Free-plan pre-deploy field can stay empty.

Set these environment variables in Render:

- `DJANGO_DEBUG=0`
- `DJANGO_SECRET_KEY` to a generated private value
- `DJANGO_ALLOWED_HOSTS` to the API service hostname
- `CORS_ALLOWED_ORIGINS` to the exact frontend origin, including `https://`
- `CSRF_TRUSTED_ORIGINS` to that same exact frontend origin
- `PUBLIC_APP_URL` to the frontend URL
- `DJANGO_SSL_REDIRECT=0` on Render (Render redirects public HTTP to HTTPS at its edge)

`CORS_ALLOWED_ORIGINS` may list comma-separated exact frontend origins; if omitted or empty, the backend uses `PUBLIC_APP_URL`. CORS middleware runs before Django's security middleware so allowed frontend requests also receive CORS headers on redirects and error responses. After changing these variables, save/redeploy the backend service.

Optional mail, Razorpay, OAuth, Redis, and media-storage credentials belong in the Render environment settings. Do not commit credentials. Render Free blocks outbound SMTP ports 25, 465, and 587, so Gmail SMTP cannot deliver OTP mail from a Free web service. For Free, create a Resend API key and set `RESEND_API_KEY` plus `DEFAULT_FROM_EMAIL` to a sender address verified with Resend. The backend automatically switches to `market.email_backends.ResendEmailBackend` when `RESEND_API_KEY` is present and sends through HTTPS. `RESEND_TIMEOUT` defaults to 12 seconds. Remove or ignore the old Gmail SMTP variables when switching; they are not used while the Resend key is configured. On paid Render compute, Gmail SMTP on port 587 can remain in use.

For persistent user image uploads, add `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET` (from the Cloudinary Console) to Render. Alternatively, set `CLOUDINARY_URL`. Cloudinary takes precedence over S3 when configured; otherwise S3 is used when `AWS_STORAGE_BUCKET_NAME` is set, and local media is used as a fallback. Approved, watermarked previews use Cloudinary's transformed CDN URLs to reduce backend bandwidth; private/unapproved previews and original downloads remain behind API access checks. Existing images in local media are not copied automatically; only new uploads use the selected storage.

The production Docker build downloads the pinned `u2netp.onnx` and `super-resolution-10.onnx` weights into `/app/models` and verifies SHA-256 before completing. This keeps neural background removal and 3× super-resolution available on Render without committing model binaries. The production Compose overlay uses the models baked into the image; it does not mount an empty host model folder over them. Rebuild/redeploy the backend after changing the Dockerfile.

### Seed an initial public catalog safely

The local `seed_demo` command creates accounts with shared demo passwords and is for isolated development only. Do not run it against a public production database. To publish the bundled generated sample images in production, first create or select a real photographer account, then run this idempotent command in the Render Shell. It creates no users, changes no roles, and writes nothing unless `--apply` is supplied:

```sh
python manage.py seed_public_catalog --creator-email photographer@example.com
python manage.py seed_public_catalog --creator-email photographer@example.com --apply
```

The bundled images are marked as generated demonstration photographs, and this command publishes them as approved listings. Confirm the creator account and sample content before applying. If Cloudinary is configured, new original and preview files are stored there; otherwise they use the configured media storage backend.

Authentication uses Django database-backed sessions and CSRF-protected requests, not JWT. Registration and email changes require email OTP; password login does not, while optional authenticator 2FA remains available. Password recovery uses a time-limited reset link. Production uses secure cookies, HTTPS redirect/HSTS defaults, per-IP auth throttles, PostgreSQL indexes for common catalog/history queries, and connection health checks. `WAITRESS_THREADS` controls API concurrency (default 4). For paid Render SMTP deployments, set `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, and `DEFAULT_FROM_EMAIL`. For Render Free, set `RESEND_API_KEY` and a Resend-verified `DEFAULT_FROM_EMAIL` instead.

The API origin used by the frontend is configured at frontend build time through `VBW_API_ORIGIN`.

Render's Health Check Path should be `/healthz`. It performs a small PostgreSQL readiness query and returns HTTP 503 when the database is unreachable. Public catalog caching and common query indexes reduce repeated work; approved watermarked previews can be served from Cloudinary's transformed CDN URLs. Keep the original-download and private-gallery routes behind the API authorization checks.

For a release verification, check `GET /healthz`, `GET /api/categories`, and `GET /api/photos?page=1&sort=relevance&mode=ai` from the deployed frontend origin. The API includes `X-Request-ID` on API responses; use that ID when matching a frontend server-error reference to Render logs. Keep browser DevTools open during the registration, upload, cart, checkout, and retry walkthrough to capture provider/network failures.

For a self-hosted single backend stack, copy `.env.production.example` to `.env.production`, fill the secret values, and run `docker compose -f compose.yaml -f compose.production.yaml up --build -d` behind a TLS proxy. If that proxy does not redirect public HTTP itself, set `DJANGO_SSL_REDIRECT=1` and keep `DJANGO_TRUST_PROXY_HTTPS=1`. The Compose overlay runs the API, worker, scheduler, PostgreSQL, and Redis.

For the current production roadmap and operational follow-ups, see [`docs/PRODUCTION_ROADMAP.md`](docs/PRODUCTION_ROADMAP.md).
