# Security notes

## Account protection

New accounts and password resets require a password of at least 12 characters. Django also rejects common passwords, passwords made only of digits, and passwords too similar to account details. Existing passwords are not changed automatically; users can update them through the password reset flow. Login, registration, OTP, password reset, and email change endpoints have per-IP throttles. Registration and email changes require email OTP verification, and authenticator-app 2FA is available.

Browser authentication uses Django sessions and CSRF protection. Production session and CSRF cookies are secure-only and HTTP-only where applicable. Keep `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` limited to exact trusted origins. Do not enable wildcard credentialed CORS.

## Uploads and private files

Photo uploads accept JPEG, PNG, and WebP up to 10 MB and 40 million pixels. The backend decodes and re-encodes watermarked previews. Original files are served only by entitlement-checked download views; private media storage must not expose originals as public URLs. Review storage bucket permissions before enabling S3 or Cloudinary.

## Payments and roles

Prices and order totals are calculated on the server. Provider payments are verified against signed callbacks and captured provider data before licenses are issued. Razorpay test mode is the default; live payments require explicit configuration. Keep simulated payments disabled in production. Admin actions check staff access, and creator actions check ownership and role.

## Production configuration

- Set `DJANGO_DEBUG=0` and a private `DJANGO_SECRET_KEY` with at least 50 characters.
- Set exact `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, and `CSRF_TRUSTED_ORIGINS` values.
- Serve through HTTPS. Keep proxy HTTPS handling aligned with the trusted hosting proxy. HSTS defaults to one year when `DEBUG=0`; only enable it when every public route is HTTPS.
- Use managed PostgreSQL credentials and private media storage. Restrict database and Redis network access.
- Keep provider, email, OAuth, vision, and storage credentials in the host's secret manager, never in frontend assets or source control.
- The catalog starts empty. Do not add shared demonstration credentials or sample listings to a public deployment.

Run the backend suite with `python manage.py test market`, the frontend production build with `npm run build`, and Django's deployment checks with `python manage.py check --deploy` under production environment settings. A deployment check with local defaults (`DEBUG=1`, development secret, HTTP) intentionally reports security warnings and does not represent a production configuration.

## Audit limitations

Dependency advisory checks need access to the package registries. If network access is unavailable, `npm audit` and Python advisory scanners cannot establish whether installed dependency versions have current advisories. Run them in CI or another environment with registry access before a public release. A successful local test suite does not replace provider, hosting, bucket-policy, backup-restore, or live HTTPS checks.
