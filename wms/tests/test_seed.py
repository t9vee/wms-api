import os
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from wms.models import Pallet, User

from .base import FAST_HASHERS

ENV = {
    "EVAL_ADMIN_USERNAME": "demo_admin",
    "EVAL_ADMIN_PASSWORD": "admin-disposable-pass-1",
    "EVAL_AUDITOR_USERNAME": "demo_auditor",
    "EVAL_AUDITOR_PASSWORD": "auditor-disposable-pass-2",
    "EVAL_TECHNICIAN_USERNAME": "demo_technician",
    "EVAL_TECHNICIAN_PASSWORD": "technician-disposable-pass-3",
}


def seed(env=ENV, **kwargs):
    with mock.patch.dict(os.environ, env, clear=False):
        call_command("seed_demo", stdout=StringIO(), stderr=StringIO(), **kwargs)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class SeedTests(TestCase):
    def test_creates_accounts_with_roles_and_working_passwords(self):
        seed()
        roles = dict(User.objects.values_list("username", "role"))
        self.assertEqual(roles, {"demo_admin": "admin", "demo_auditor": "auditor", "demo_technician": "technician"})
        for prefix in ("ADMIN", "AUDITOR", "TECHNICIAN"):
            user = User.objects.get(username=ENV[f"EVAL_{prefix}_USERNAME"])
            self.assertTrue(user.check_password(ENV[f"EVAL_{prefix}_PASSWORD"]))

    def test_rerun_is_idempotent(self):
        seed()
        pallets = Pallet.objects.count()
        seed()
        seed()
        self.assertEqual(User.objects.count(), 3)
        self.assertEqual(Pallet.objects.count(), pallets)

    def test_rerun_updates_changed_password_and_reenables_account(self):
        seed()
        User.objects.filter(username="demo_auditor").update(is_active=False, role="technician")
        seed({**ENV, "EVAL_AUDITOR_PASSWORD": "rotated-auditor-pass-9"})
        user = User.objects.get(username="demo_auditor")
        self.assertTrue(user.is_active)
        self.assertEqual(user.role, "auditor")
        self.assertTrue(user.check_password("rotated-auditor-pass-9"))

    def test_does_not_resurrect_unloaded_sample_pallets_or_touch_real_data(self):
        seed()
        sample = Pallet.objects.filter(pallet_number="DEMO-P001").get()
        real = Pallet.objects.create(
            pallet_number="REAL-1", barcode="real-1", item_name="x", quantity=1, location_id="A3"
        )
        from django.utils import timezone
        sample.unloaded_at = timezone.now()
        sample.save()
        before = Pallet.objects.count()
        seed()
        self.assertEqual(Pallet.objects.count(), before)
        real.refresh_from_db()
        self.assertIsNone(real.unloaded_at)

    def test_sample_history_ends_at_live_count(self):
        from rest_framework.test import APIClient

        from wms.auth import issue_token

        seed()
        admin = User.objects.get(username="demo_admin")
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {issue_token(admin)[0]}")
        body = client.get("/api/dashboard/").json()
        counts = [h["occupied"] for h in body["history"]]
        self.assertEqual(counts, [3, 5, 7, 8, 9, 10, 10])
        self.assertEqual(body["summary"]["occupied"], 10)

    def test_password_rules_enforced(self):
        for bad in ("short", "has a space in it!!", "x" * 129):
            with self.assertRaises(CommandError):
                seed({**ENV, "EVAL_ADMIN_PASSWORD": bad})

    def test_missing_password_skips_only_that_account(self):
        env = {k: v for k, v in ENV.items() if k != "EVAL_AUDITOR_PASSWORD"}
        with mock.patch.dict(os.environ, env, clear=False):
            os.environ.pop("EVAL_AUDITOR_PASSWORD", None)
            call_command("seed_demo", stdout=StringIO(), stderr=StringIO())
        self.assertEqual(set(User.objects.values_list("username", flat=True)), {"demo_admin", "demo_technician"})

    def test_skip_sample_data_flag(self):
        seed(skip_sample_data=True)
        self.assertEqual(Pallet.objects.count(), 0)


class HealthTests(TestCase):
    def test_health_and_root_are_public(self):
        self.assertEqual(self.client.get("/health/").json(), {"status": "ok"})
        self.assertEqual(self.client.get("/").status_code, 200)
