from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('market', '0009_adminaudit_externalidentity_fulfillment_giftcard_and_more')]

    operations = [
        TrigramExtension(),
        migrations.AddIndex('photo', GinIndex(fields=['title'], name='photo_title_trgm_ix', opclasses=['gin_trgm_ops'])),
        migrations.AddIndex('photo', GinIndex(fields=['description'], name='photo_desc_trgm_ix', opclasses=['gin_trgm_ops'])),
        migrations.AddIndex('profile', GinIndex(fields=['display_name'], name='profile_name_trgm_ix', opclasses=['gin_trgm_ops'])),
    ]
