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

Optional mail, Razorpay, OAuth, Redis, and media-storage credentials belong in the Render environment settings. Do not commit credentials. For persistent user image uploads, add `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET` (from the Cloudinary Console) to Render. Alternatively, set `CLOUDINARY_URL`. Cloudinary takes precedence over S3 when configured; otherwise S3 is used when `AWS_STORAGE_BUCKET_NAME` is set, and local media is used as a fallback. Existing images in local media are not copied automatically; only new uploads use the selected storage.

The API origin used by the frontend is configured at frontend build time through `VBW_API_ORIGIN`.

For a self-hosted single backend stack, copy `.env.production.example` to `.env.production`, fill the secret values, and run `docker compose -f compose.yaml -f compose.production.yaml up --build -d` behind a TLS proxy. The Compose overlay runs the API, worker, scheduler, PostgreSQL, and Redis.
