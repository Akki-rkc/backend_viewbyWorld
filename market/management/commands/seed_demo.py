from pathlib import Path
from decimal import Decimal
from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand
from django.core.management import call_command
from django.contrib.auth.models import User
from market.models import Category, Profile, Photo, Coupon
from market.media import build_preview

class Command(BaseCommand):
    help = 'Create fictional demo accounts, categories and generated demo photographs.'
    def handle(self,*args,**options):
        categories = {name:Category.objects.get_or_create(name=name)[0] for name in ['Nature','Travel','Architecture','Coast','Wildlife','Portraits']}
        accounts=[('creator@example.test','Alex Morgan','photographer',False),('creator2@example.test','Mira Sen','photographer',False),('buyer@example.test','Jamie Rao','customer',False),('admin@example.test','Marketplace Admin','customer',True)]
        for email,name,role,staff in accounts:
            user,created = User.objects.get_or_create(username=email,defaults={'email':email,'is_staff':staff,'is_superuser':staff})
            if created:
                user.set_password('ViewWorldDemo!2026'); user.save()
                Profile.objects.create(user=user,display_name=name,role=role,email_verified=True)
            profile,_=Profile.objects.get_or_create(user=user,defaults={'display_name':name,'role':role,'email_verified':True})
            if role=='photographer' and not profile.bio:
                profile.bio='Exploring nature, architecture and the human world through an editorial lens. Fictional demonstration portfolio.'
                profile.location='India' if email.startswith('creator2') else 'Independent / Worldwide'
                profile.save(update_fields=['bio','location'])
        creator=User.objects.get(username='creator@example.test')
        creator2=User.objects.get(username='creator2@example.test')
        records=[(creator,'Tokyo after the rain','Architecture','A luminous city street with warm evening lights and reflected color. Generated demonstration image.','399.00','tokyo.jpg'),(creator,'Forest in morning light','Nature','Luminous green fern and rainforest atmosphere. Generated demonstration image.','249.00','fern.jpg'),(creator,'Where the sea meets stone','Coast','Turquoise water and dramatic rocky coastal cliffs. Generated demonstration image.','499.00','coast.jpg'),(creator2,'The silent summit','Wildlife','A snow leopard among Himalayan peaks. Generated demonstration image.','649.00','leopard.jpg'),(creator,'Geometry of light','Architecture','Concrete architecture and sculptural shadows. Generated demonstration image.','379.00','concrete.jpg'),(creator2,'Desert in amber','Travel','Sunlit orange desert dunes at golden hour. Generated demonstration image.','459.00','dunes.jpg'),(creator2,'Into the mist','Nature','A lone traveller in a yellow raincoat beside a misty forest lake. Generated demonstration image.','549.00','lake.jpg'),(creator,'The last light keeper','Coast','Blue lighthouse amid stormy ocean waves. Generated demonstration image.','529.00','lighthouse.jpg'),(creator2,'Quiet afternoon','Portraits','Environmental portrait of a fictional person in soft window light. Generated demonstration image.','349.00','portrait.jpg')]
        for owner,title,category,description,price,name in records:
            if Photo.objects.filter(owner=owner,title=title).exists(): continue
            with (Path(settings.BASE_DIR)/'demo_assets'/name).open('rb') as raw:
                original=File(raw,name=name); preview,width,height=build_preview(original)
                Photo.objects.create(owner=owner,category=categories[category],title=title,description=description,price=Decimal(price),original=original,preview=preview,width=width,height=height,rights_confirmed=True,status='approved')
        Coupon.objects.get_or_create(code='WELCOME10',defaults={'percent':10})
        call_command('seed_discovery')
        self.stdout.write(self.style.SUCCESS('Demo marketplace ready.'))
