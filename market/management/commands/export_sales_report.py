from pathlib import Path
from django.core.management.base import BaseCommand,CommandError
from market.management_tools import sales_csv

class Command(BaseCommand):
    help='Export a date-filtered sales report for manual or scheduled use.'
    def add_arguments(self,parser):
        parser.add_argument('--days',type=int,default=30);parser.add_argument('--output',required=True)
    def handle(self,*args,**options):
        if options['days'] not in (7,30,90,365):raise CommandError('Choose 7, 30, 90, or 365 days.')
        target=Path(options['output']);target.parent.mkdir(parents=True,exist_ok=True);target.write_text(sales_csv(options['days']),encoding='utf-8-sig');self.stdout.write(f'Sales report exported to {target}')
