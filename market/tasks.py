from config.celery import app
from django.core.management import call_command

@app.task(ignore_result=True)
def scan_copyright():
    call_command('scan_web_copyright')

@app.task(ignore_result=True, autoretry_for=(OSError,), retry_backoff=True, retry_kwargs={'max_retries':3})
def index_uploaded_photo(photo_id):
    from .models import Photo
    from .ai import visual_metadata
    photo=Photo.objects.filter(pk=photo_id).first()
    if photo:
        visual_metadata(photo)

