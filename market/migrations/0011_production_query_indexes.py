from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ('market', '0010_photo_search_trigram_indexes'),
    ]

    operations = [
        AddIndexConcurrently(
            model_name='photo',
            index=models.Index(fields=['status', '-created_at', 'id'], name='photo_status_newest_ix'),
        ),
        AddIndexConcurrently(
            model_name='photo',
            index=models.Index(fields=['owner', 'status', '-created_at'], name='photo_owner_status_new_ix'),
        ),
        AddIndexConcurrently(
            model_name='photoview',
            index=models.Index(fields=['user', '-viewed_at'], name='photoview_user_recent_ix'),
        ),
    ]
