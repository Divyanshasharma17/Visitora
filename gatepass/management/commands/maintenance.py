from django.core.management.base import BaseCommand
from gatepass.services.maintenance import run_maintenance


class Command(BaseCommand):
    help = "Expire passes, mark missed visits and send upcoming-visit reminders."

    def handle(self, *a, **k):
        run_maintenance()
        self.stdout.write("Maintenance complete.")
