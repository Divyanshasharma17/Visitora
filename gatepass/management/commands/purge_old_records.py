from django.core.management.base import BaseCommand
from gatepass.services.maintenance import purge_old_records


class Command(BaseCommand):
    help = "Anonymise visitor records past the retention period."

    def add_arguments(self, p):
        p.add_argument("--days", type=int, default=None)

    def handle(self, *a, days=None, **k):
        self.stdout.write(f"Anonymised {purge_old_records(days)} visitor(s).")
