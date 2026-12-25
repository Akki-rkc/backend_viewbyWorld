from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.conf import settings

from market.media import build_preview
from market.models import Category, Photo, Profile


SAMPLE_PHOTOS = [
    ('Tokyo after the rain', 'Architecture', 'Warm city lights reflected on a rain-wet street. Generated demonstration photograph.', '399.00', 'tokyo.jpg'),
    ('Forest in morning light', 'Nature', 'Fern leaves and soft light in a rainforest. Generated demonstration photograph.', '249.00', 'fern.jpg'),
    ('Where the sea meets stone', 'Coast', 'Turquoise water meeting a dramatic rocky coast. Generated demonstration photograph.', '499.00', 'coast.jpg'),
    ('The silent summit', 'Wildlife', 'A snow leopard in a Himalayan landscape. Generated demonstration photograph.', '649.00', 'leopard.jpg'),
    ('Geometry of light', 'Architecture', 'Sculptural concrete forms and sharp shadows. Generated demonstration photograph.', '379.00', 'concrete.jpg'),
    ('Desert in amber', 'Travel', 'Golden light across a broad desert landscape. Generated demonstration photograph.', '459.00', 'dunes.jpg'),
    ('Into the mist', 'Nature', 'A quiet mountain lake beside a misty forest. Generated demonstration photograph.', '549.00', 'lake.jpg'),
    ('The last light keeper', 'Coast', 'A lighthouse facing a stormy blue sea. Generated demonstration photograph.', '529.00', 'lighthouse.jpg'),
    ('Quiet afternoon', 'Portraits', 'A fictional environmental portrait in soft window light. Generated demonstration photograph.', '349.00', 'portrait.jpg'),
]


class Command(BaseCommand):
    help = 'Idempotently add the bundled generated sample catalog for an existing photographer.'

    def add_arguments(self, parser):
        parser.add_argument('--creator-email', required=True, help='Email of an existing photographer account that owns the sample listings.')
        parser.add_argument('--apply', action='store_true', help='Write categories and photo files. Without this flag, only report the planned changes.')

    def handle(self, *args, **options):
        email = options['creator_email'].strip().lower()
        user = get_user_model().objects.filter(email__iexact=email, is_active=True).first()
        if user is None:
            raise CommandError('No active account was found for that email. Create the account first.')
        try:
            profile = user.profile
        except Profile.DoesNotExist:
            profile = None
        if profile is None or profile.role != 'photographer':
            raise CommandError('The selected account must already have a photographer profile. This command does not change account roles.')

        asset_dir = Path(settings.BASE_DIR) / 'demo_assets'
        missing = [filename for *_, filename in SAMPLE_PHOTOS if not (asset_dir / filename).is_file()]
        if missing:
            raise CommandError('Bundled catalog assets are missing: ' + ', '.join(missing))

        existing = sum(Photo.objects.filter(owner=user, title=title).exists() for title, *_ in SAMPLE_PHOTOS)
        planned = len(SAMPLE_PHOTOS) - existing
        if not options['apply']:
            self.stdout.write(f'Dry run for {email}: {planned} sample photos to add; {existing} already exist. No database or storage writes were made.')
            self.stdout.write('Re-run with --apply after reviewing the creator and generated sample content.')
            return

        categories = {
            name: Category.objects.get_or_create(name=name)[0]
            for name in sorted({category for _, category, *_ in SAMPLE_PHOTOS})
        }
        added = 0
        for title, category, description, price, filename in SAMPLE_PHOTOS:
            if Photo.objects.filter(owner=user, title=title).exists():
                continue
            with (asset_dir / filename).open('rb') as source:
                original = File(source, name=filename)
                preview, width, height = build_preview(original)
                Photo.objects.create(
                    owner=user,
                    category=categories[category],
                    title=title,
                    description=description,
                    price=Decimal(price),
                    original=original,
                    preview=preview,
                    width=width,
                    height=height,
                    rights_confirmed=True,
                    status='approved',
                )
            added += 1

        self.stdout.write(self.style.SUCCESS(
            f'Public sample catalog ready for {email}: added {added} approved generated photos; skipped {existing} existing photos.'
        ))
