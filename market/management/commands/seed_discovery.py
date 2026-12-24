from decimal import Decimal
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.contrib.auth.models import User
from market.models import Photo,Competition,PhotographyService,Collection,CollectionItem

DEMO_LOCATIONS={
    'Tokyo after the rain':('Tokyo, Japan','35.6586','139.7454'),
    'Forest in morning light':('Sinharaja rainforest, Sri Lanka','6.407','80.483'),
    'Where the sea meets stone':('Algarve coast, Portugal','37.091','-8.423'),
    'The silent summit':('Himalayan region, Nepal','28.59','84.17'),
    'Geometry of light':('Berlin, Germany','52.52','13.405'),
    'Desert in amber':('Sahara, Morocco','31.10','-4.01'),
    'Into the mist':('Scottish Highlands, UK','57.15','-4.70'),
    'The last light keeper':('Icelandic coast','64.85','-23.78'),
    'Quiet afternoon':('Mumbai, India','19.07','72.88'),
}

class Command(BaseCommand):
    help='Seed explicitly illustrative world-map pins, a demo competition, public albums and creator services.'
    def handle(self,*args,**options):
        for title,(loc,lat,lon) in DEMO_LOCATIONS.items():
            Photo.objects.filter(title=title,owner__username__in=['creator@example.test','creator2@example.test'],latitude__isnull=True).update(location_name=loc,latitude=Decimal(lat),longitude=Decimal(lon),location_kind='illustrative')
        now=timezone.now()
        Competition.objects.get_or_create(title='A world worth exploring',defaults={'description':'A fictional demonstration challenge for approved photographs celebrating nature, travel and local perspectives.','starts_at':now,'ends_at':now+timedelta(days=30)})
        for email,title,desc,price,location in [('creator@example.test','City photo walk','A guided editorial city photography session (demonstration service).','1800','Mumbai'),('creator2@example.test','Outdoor portrait session','A natural-light portrait shoot request (demonstration service).','2500','Pune')]:
            creator=User.objects.filter(username=email).first()
            if not creator:continue
            PhotographyService.objects.get_or_create(creator=creator,title=title,defaults={'description':desc,'price':Decimal(price),'duration_minutes':90,'location':location})
            album,_=Collection.objects.get_or_create(owner=creator,title='Selected work',defaults={'description':'Fictional showcase of generated sample photography.','public':True})
            for photo in Photo.objects.filter(owner=creator,status='approved'):CollectionItem.objects.get_or_create(collection=album,photo=photo)
            profile=creator.profile
            if not profile.story:profile.story='Exploring visual storytelling through light, places and everyday moments. This is a fictional demonstration portfolio.';profile.save(update_fields=['story'])
        self.stdout.write('Illustrative map and community fixtures ready.')
