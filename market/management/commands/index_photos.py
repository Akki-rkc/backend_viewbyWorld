from django.core.management.base import BaseCommand
from market.ai import available, visual_metadata
from market.models import Photo, Coupon
from market.discovery import matches_for

class Command(BaseCommand):
    help='Generate real CLIP visual embeddings, tags and color metadata for the catalog.'
    def handle(self,*args,**options):
        self.stdout.write(f'Local CLIP models available: {available()}')
        for photo in Photo.objects.all():
            visual_metadata(photo)
            self.stdout.write(f'{photo.id}: {photo.title} | {photo.tags} | {len(photo.embedding)} dimensions')
        photos=list(Photo.objects.all())
        for photo in photos:
            photo.duplicate_info=matches_for(photo.file_hash,photo.perceptual_hash,photo.embedding,[p for p in photos if p.id!=photo.id])
            photo.save(update_fields=['duplicate_info'])
        Coupon.objects.get_or_create(code='WELCOME10',defaults={'percent':10})
