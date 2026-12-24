from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from django.db.models import Q
from market.models import WebMonitor
from market.integrations import scan_monitor

class Command(BaseCommand):
    help='Scan explicitly opted-in approved photos using configured Cloud Vision Web Detection.'
    def handle(self,*args,**options):
        cutoff=timezone.now()-timedelta(days=1)
        for monitor in WebMonitor.objects.filter(enabled=True,photo__status='approved').filter(Q(last_scan__isnull=True)|Q(last_scan__lt=cutoff)).select_related('photo','photo__owner'):
            try:self.stdout.write(f'Photo {monitor.photo_id}: {scan_monitor(monitor)} new candidates')
            except Exception:
                monitor.last_error='Web detection unavailable; check provider configuration.';monitor.save(update_fields=['last_error']);self.stderr.write(f'Photo {monitor.photo_id}: scan failed')
