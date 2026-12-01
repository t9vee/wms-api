"""Idempotent demo setup: accounts, sample pallets and 7 days of sample history.

Usage:
    EVAL_ADMIN_PASSWORD=... EVAL_AUDITOR_PASSWORD=... EVAL_TECHNICIAN_PASSWORD=... \
        python manage.py seed_demo

Safe to re-run: accounts are updated in place, sample pallets are created once
(recognised by their DEMO- prefix, even after being unloaded), and nothing that
isn't a demo record is ever modified or deleted.
"""
import os
import re
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from wms.models import Location, Pallet, Shuttle, User

ACCOUNTS = [
    ("ADMIN", "demo_admin", User.Role.ADMIN),
    ("AUDITOR", "demo_auditor", User.Role.AUDITOR),
    ("TECHNICIAN", "demo_technician", User.Role.TECHNICIAN),
]

# (pallet no., location, item, quantity, loaded N days ago, unloaded N days ago | None)
# Hand-designed so the 7-day chart is varied and today's count equals the live map
# (10 pallets still in stock: P001, P002, P004, P006, P008, P010, P011, P012, P013, P014).
SAMPLE_PALLETS = [
    ("DEMO-P001", "B2", "Cement bags (50 kg)", 120, 6, None),
    ("DEMO-P002", "C3", "Steel rods 12 mm", 300, 6, None),
    ("DEMO-P003", "D4", "PVC pipes 2 in", 180, 6, 3),
    ("DEMO-P004", "E5", "LED panel lights", 240, 5, None),
    ("DEMO-P005", "A2", "Copper wire spools", 60, 5, 2),
    ("DEMO-P006", "B3", "Solar inverters", 24, 4, None),
    ("DEMO-P007", "C1", "Safety helmets", 400, 4, 1),
    ("DEMO-P008", "D2", "Battery packs 48 V", 48, 3, None),
    ("DEMO-P009", "E1", "Sensor modules", 500, 3, 0),
    ("DEMO-P010", "A5", "Server rack rails", 36, 2, None),
    ("DEMO-P011", "B5", "Ceramic tiles", 150, 2, None),
    ("DEMO-P012", "C4", "Cable trays", 90, 1, None),
    ("DEMO-P013", "D5", "Water pumps", 20, 1, None),
    ("DEMO-P014", "E3", "Insulation rolls", 75, 0, None),
]


def _when(now, days_ago, hour, minutes_ago):
    """A timestamp `days_ago` days back. For today, 'minutes_ago' before now (never before 00:01)."""
    tz = timezone.get_current_timezone()
    today = timezone.localtime(now).date()
    if days_ago == 0:
        midnight = datetime.combine(today, time.min, tzinfo=tz)
        return max(midnight + timedelta(minutes=1), now - timedelta(minutes=minutes_ago))
    day = today - timedelta(days=days_ago)
    return datetime.combine(day, time(hour=hour, minute=(hour * 7) % 60), tzinfo=tz)


class Command(BaseCommand):
    help = "Create/update demo accounts from EVAL_* variables and seed sample warehouse data."

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-sample-data",
            action="store_true",
            help="Only create/update accounts; do not create sample pallets/history.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        self._ensure_reference_data()
        self._seed_accounts()
        if not options["skip_sample_data"]:
            self._seed_sample_data()

    # -- reference data (normally already created by migration 0002) ----------
    def _ensure_reference_data(self):
        if Location.objects.count() != 25:
            raise CommandError("Floor plan missing - run `python manage.py migrate` first.")
        Shuttle.objects.get_or_create(
            identifier="SHUTTLE-01", defaults={"status": "IDLE", "battery_percent": 87}
        )

    # -- accounts --------------------------------------------------------------
    def _seed_accounts(self):
        plan = []
        for prefix, default_username, role in ACCOUNTS:
            username = os.environ.get(f"EVAL_{prefix}_USERNAME") or default_username
            password = os.environ.get(f"EVAL_{prefix}_PASSWORD")
            plan.append((prefix, username, password, role))

        usernames = [p[1].lower() for p in plan]
        if len(set(usernames)) != len(usernames):
            raise CommandError("The three demo usernames must be different.")

        for prefix, username, password, role in plan:
            if not password:
                self.stderr.write(
                    self.style.WARNING(f"EVAL_{prefix}_PASSWORD is not set - skipped '{username}'.")
                )
                continue
            if not (12 <= len(password) <= 128) or re.search(r"\s", password):
                raise CommandError(
                    f"EVAL_{prefix}_PASSWORD must be 12-128 characters with no whitespace."
                )
            user = User.objects.filter(username=username).first()
            created = user is None
            if created:
                user = User(username=username)
            user.role = role
            user.is_active = True
            # Only the demo admin may open the Django admin site (to edit the shuttle).
            user.is_staff = user.is_superuser = role == User.Role.ADMIN
            if created or not user.check_password(password):
                user.set_password(password)
            user.save()
            self.stdout.write(f"{'Created' if created else 'Updated'} {role} account '{username}'.")

    # -- sample data -----------------------------------------------------------
    def _seed_sample_data(self):
        if Pallet.objects.filter(pallet_number__startswith="DEMO-").exists():
            self.stdout.write("Sample pallets already present - left untouched.")
            return

        now = timezone.now()
        created = skipped = 0
        for index, (number, code, item, qty, loaded_ago, unloaded_ago) in enumerate(SAMPLE_PALLETS, 1):
            loaded_at = _when(now, loaded_ago, 8 + index % 6, 90)
            unloaded_at = (
                _when(now, unloaded_ago, 14 + index % 4, 30) if unloaded_ago is not None else None
            )
            if unloaded_at is None and Pallet.objects.filter(
                location_id=code, unloaded_at__isnull=True
            ).exists():
                self.stderr.write(self.style.WARNING(f"{code} is occupied - skipped {number}."))
                skipped += 1
                continue
            Pallet.objects.create(
                pallet_number=number,
                barcode=f"89012345{index:05d}",
                item_name=item,
                quantity=qty,
                location_id=code,
                loaded_at=loaded_at,
                loaded_by_name="seed",
                unloaded_at=unloaded_at,
                unloaded_by_name="seed" if unloaded_at else "",
            )
            created += 1
        self.stdout.write(f"Sample data: {created} pallets created, {skipped} skipped.")
