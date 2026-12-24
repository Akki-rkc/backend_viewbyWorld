from django.core.management.base import BaseCommand
from market.models import Photo
from market.media import build_preview

class Command(BaseCommand):
    help='Regenerate watermarked preview derivatives without changing original photographs.'
    def handle(self,*args,**options):
        for photo in Photo.objects.all():
            old=photo.preview.name
            with photo.original.open('rb') as original:
                replacement,_,_=build_preview(original)
            photo.preview.save('preview.jpg',replacement,save=False)
            photo.save(update_fields=['preview'])
            # Old preview derivatives may still be referenced by an in-flight request.
            # Keep them as private media until routine storage housekeeping.
            self.stdout.write(f'Regenerated preview for {photo.title}')
