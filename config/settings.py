import os
from pathlib import Path
from urllib.parse import unquote, urlparse
BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY','local-development-key-change-before-deploying')
DEBUG = os.getenv('DJANGO_DEBUG','1') == '1'
ALLOWED_HOSTS = os.getenv('DJANGO_ALLOWED_HOSTS','localhost,127.0.0.1').split(',')
if not DEBUG and (not os.getenv('DJANGO_SECRET_KEY') or len(SECRET_KEY) < 50):
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured('Production requires a generated DJANGO_SECRET_KEY of at least 50 characters.')
INSTALLED_APPS = ['django.contrib.admin','django.contrib.auth','django.contrib.contenttypes','django.contrib.sessions','django.contrib.messages','django.contrib.staticfiles','rest_framework','market']
MIDDLEWARE = ['django.middleware.security.SecurityMiddleware','django.contrib.sessions.middleware.SessionMiddleware','django.middleware.common.CommonMiddleware','django.middleware.csrf.CsrfViewMiddleware','django.contrib.auth.middleware.AuthenticationMiddleware','django.contrib.messages.middleware.MessageMiddleware','django.middleware.clickjacking.XFrameOptionsMiddleware']
# Keep CORS outermost so even security redirects and error responses carry CORS headers.
MIDDLEWARE.insert(0, 'market.middleware.ApiCorsMiddleware')
MIDDLEWARE.insert(1, 'market.middleware.ApiRequestIdMiddleware')
ROOT_URLCONF = 'config.urls'
TEMPLATES = [{'BACKEND':'django.template.backends.django.DjangoTemplates','APP_DIRS':True,'OPTIONS':{'context_processors':['django.template.context_processors.request','django.contrib.auth.context_processors.auth','django.contrib.messages.context_processors.messages']}}]
database_url = os.getenv('DATABASE_URL', '')
if database_url:
    database = urlparse(database_url)
    DATABASES = {'default': {'ENGINE': 'django.db.backends.postgresql', 'NAME': unquote(database.path.lstrip('/')), 'USER': unquote(database.username or ''), 'PASSWORD': unquote(database.password or ''), 'HOST': database.hostname or '', 'PORT': database.port or 5432, 'CONN_MAX_AGE': 60, 'CONN_HEALTH_CHECKS': True, 'OPTIONS': {'sslmode': 'require'}}}
else:
    DATABASES = {'default':{'ENGINE':'django.db.backends.postgresql','NAME':os.getenv('POSTGRES_DB','viewbyworld'),'USER':os.getenv('POSTGRES_USER','viewbyworld'),'PASSWORD':os.getenv('POSTGRES_PASSWORD','viewbyworld_dev'),'HOST':os.getenv('POSTGRES_HOST','127.0.0.1'),'PORT':os.getenv('POSTGRES_PORT','5432')}}
AUTH_PASSWORD_VALIDATORS = [
    {'NAME':'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME':'django.contrib.auth.password_validation.MinimumLengthValidator','OPTIONS':{'min_length':12}},
    {'NAME':'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME':'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
TIME_ZONE = 'Asia/Kolkata'
USE_TZ = True
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR/'staticfiles'
MEDIA_ROOT = BASE_DIR/'media'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
REST_FRAMEWORK = {'DEFAULT_AUTHENTICATION_CLASSES':['rest_framework.authentication.SessionAuthentication'],'DEFAULT_PERMISSION_CLASSES':['rest_framework.permissions.IsAuthenticated'],'DEFAULT_PAGINATION_CLASS':'rest_framework.pagination.PageNumberPagination','PAGE_SIZE':24,'EXCEPTION_HANDLER':'market.api_errors.api_exception_handler','NUM_PROXIES':1,'DEFAULT_THROTTLE_RATES':{'auth_login':'10/minute','auth_register':'5/hour','auth_otp':'8/minute','auth_password_reset':'5/hour','auth_email_change':'5/hour'}}
CSRF_TRUSTED_ORIGINS = os.getenv('CSRF_TRUSTED_ORIGINS','http://localhost:4200,http://127.0.0.1:4200').split(',')
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = int(os.getenv('SESSION_COOKIE_AGE','604800'))
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = 'None' if not DEBUG else 'Lax'
DATA_UPLOAD_MAX_MEMORY_SIZE = 12*1024*1024
PUBLIC_APP_URL = os.getenv('PUBLIC_APP_URL','http://127.0.0.1:8000')
CORS_ALLOWED_ORIGINS = (os.getenv('CORS_ALLOWED_ORIGINS') or PUBLIC_APP_URL).split(',')
RESEND_API_KEY = os.getenv('RESEND_API_KEY','').strip()
RESEND_TIMEOUT = int(os.getenv('RESEND_TIMEOUT','12'))
# Prefer Resend when its API key is present. Its HTTPS API works on Render Free,
# where outbound SMTP ports are blocked. Without a key, retain the existing local
# console and production SMTP defaults.
EMAIL_BACKEND = ('market.email_backends.ResendEmailBackend' if RESEND_API_KEY else os.getenv('EMAIL_BACKEND','django.core.mail.backends.console.EmailBackend' if DEBUG else 'django.core.mail.backends.smtp.EmailBackend'))
EMAIL_TIMEOUT = int(os.getenv('EMAIL_TIMEOUT','12'))
EMAIL_HOST = os.getenv('EMAIL_HOST','localhost' if DEBUG else 'smtp.gmail.com')
EMAIL_PORT = int(os.getenv('EMAIL_PORT','587'))
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER','')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD','')
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS','1') == '1'
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL') or (EMAIL_HOST_USER or 'View By World <noreply@example.test>')
RAZORPAY_KEY_ID = os.getenv('RAZORPAY_KEY_ID','')
RAZORPAY_KEY_SECRET = os.getenv('RAZORPAY_KEY_SECRET','')
RAZORPAY_WEBHOOK_SECRET = os.getenv('RAZORPAY_WEBHOOK_SECRET','')
ALLOW_SIMULATED_PAYMENTS = os.getenv('ALLOW_SIMULATED_PAYMENTS','1' if DEBUG and not RAZORPAY_KEY_ID else '0') == '1'
REQUIRE_VERIFIED_EMAIL = os.getenv('REQUIRE_VERIFIED_EMAIL','0' if DEBUG else '1') == '1'
AI_MODEL_DIR = Path(os.getenv('VBW_AI_MODEL_DIR',str(BASE_DIR.parent/'.ai-model')))
RAZORPAY_LIVE_ENABLED = os.getenv('RAZORPAY_LIVE_ENABLED','0') == '1'
GOOGLE_CLIENT_ID = os.getenv('GOOGLE_CLIENT_ID','')
GOOGLE_CLIENT_SECRET = os.getenv('GOOGLE_CLIENT_SECRET','')
GOOGLE_REDIRECT_URI = os.getenv('GOOGLE_REDIRECT_URI',PUBLIC_APP_URL+'/api/auth/google/callback')
GOOGLE_VISION_API_KEY = os.getenv('GOOGLE_VISION_API_KEY','')
REDIS_URL = os.getenv('REDIS_URL','')
if REDIS_URL:
    CACHES = {'default':{'BACKEND':'django.core.cache.backends.redis.RedisCache','LOCATION':REDIS_URL}}
CELERY_BROKER_URL = os.getenv('CELERY_BROKER_URL',REDIS_URL or 'memory://')
CELERY_TASK_ALWAYS_EAGER = os.getenv('CELERY_TASK_ALWAYS_EAGER','0') == '1'
CELERY_BEAT_SCHEDULE = {'copyright-web-scan':{'task':'market.tasks.scan_copyright','schedule':3600.0}}
cloudinary_url = os.getenv('CLOUDINARY_URL', '').strip()
cloudinary_values = {
    'CLOUD_NAME': os.getenv('CLOUDINARY_CLOUD_NAME', '').strip(),
    'API_KEY': os.getenv('CLOUDINARY_API_KEY', '').strip(),
    'API_SECRET': os.getenv('CLOUDINARY_API_SECRET', '').strip(),
}
cloudinary_parts_set = [bool(value) for value in cloudinary_values.values()]
if cloudinary_url or any(cloudinary_parts_set):
    if not cloudinary_url and not all(cloudinary_parts_set):
        from django.core.exceptions import ImproperlyConfigured
        raise ImproperlyConfigured('Set all of CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, and CLOUDINARY_API_SECRET, or set CLOUDINARY_URL.')
    INSTALLED_APPS += ['cloudinary_storage', 'cloudinary']
    if not cloudinary_url:
        CLOUDINARY_STORAGE = cloudinary_values
    STORAGES = {
        'default': {'BACKEND': 'cloudinary_storage.storage.MediaCloudinaryStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    }
elif os.getenv('AWS_STORAGE_BUCKET_NAME'):
    STORAGES = {
        'default':{'BACKEND':'storages.backends.s3.S3Storage','OPTIONS':{'bucket_name':os.environ['AWS_STORAGE_BUCKET_NAME'],'endpoint_url':os.getenv('AWS_S3_ENDPOINT_URL') or None,'region_name':os.getenv('AWS_REGION') or None,'default_acl':None,'file_overwrite':False}},
        'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'},
    }
# Render terminates TLS and redirects public HTTP at its edge. Avoid a second
# app-level redirect loop unless a self-hosted proxy explicitly requires it.
SECURE_SSL_REDIRECT = os.getenv('DJANGO_SSL_REDIRECT','0') == '1'
SECURE_HSTS_SECONDS = int(os.getenv('DJANGO_HSTS_SECONDS','0' if DEBUG else '31536000'))
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
X_FRAME_OPTIONS = 'DENY'
if os.getenv('DJANGO_TRUST_PROXY_HTTPS','0' if DEBUG else '1') == '1':
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO','https')
if os.getenv('VBW_TEST_DB'):
    DATABASES['default']['TEST'] = {'NAME':os.environ['VBW_TEST_DB']}
if not DEBUG:
    MIDDLEWARE.insert(1,'whitenoise.middleware.WhiteNoiseMiddleware')
VBW_ASYNC_INDEXING = os.getenv('VBW_ASYNC_INDEXING','0') == '1'
