from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from wms.models import Location, Pallet

from .base import BaseTestCase


class MapTests(BaseTestCase):
    def test_requires_authentication(self):
        self.anonymous()
        self.assertEqual(self.client.get("/api/locations/").status_code, 401)

    def test_all_roles_see_25_cells_with_a1_as_transfer_point(self):
        for user in (self.admin, self.auditor, self.tech):
            self.as_user(user)
            body = self.client.get("/api/locations/").json()
            self.assertEqual(len(body["locations"]), 25)
            a1 = next(l for l in body["locations"] if l["code"] == "A1")
            self.assertEqual(a1["status"], "transfer")
            self.assertEqual(body["summary"], {"occupied": 0, "free": 24, "capacity": 24})

    def test_shuttle_visible_to_every_role(self):
        for user in (self.admin, self.auditor, self.tech):
            self.as_user(user)
            body = self.client.get("/api/shuttle/").json()
            self.assertEqual(body["identifier"], "SHUTTLE-01")
            self.assertEqual(body["battery_percent"], 87)


class LoadTests(BaseTestCase):
    def test_technician_and_admin_can_load(self):
        self.as_user(self.tech)
        r = self.client.post("/api/pallets/load/", self.load_payload(), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["warehouse"]["summary"]["occupied"], 1)
        self.as_user(self.admin)
        r = self.client.post(
            "/api/pallets/load/",
            self.load_payload(pallet_number="P-101", barcode="8901234500002", location="C3"),
            format="json",
        )
        self.assertEqual(r.status_code, 201)

    def test_auditor_and_anonymous_cannot_load(self):
        self.as_user(self.auditor)
        self.assertEqual(self.client.post("/api/pallets/load/", self.load_payload(), format="json").status_code, 403)
        self.anonymous()
        self.assertEqual(self.client.post("/api/pallets/load/", self.load_payload(), format="json").status_code, 401)
        self.assertEqual(Pallet.objects.count(), 0)

    def test_normalises_input(self):
        self.as_user(self.tech)
        r = self.client.post(
            "/api/pallets/load/",
            self.load_payload(pallet_number="  p-7 ", location=" b2 ", item_name="  Bolts  "),
            format="json",
        )
        self.assertEqual(r.status_code, 201, r.content)
        pallet = r.json()["pallet"]
        self.assertEqual((pallet["pallet_number"], pallet["location"], pallet["item_name"]), ("P-7", "B2", "Bolts"))

    def test_rejects_transfer_point_and_unknown_cells(self):
        self.as_user(self.tech)
        r = self.client.post("/api/pallets/load/", self.load_payload(location="A1"), format="json")
        self.assertEqual((r.status_code, r.json()["code"]), (400, "not_storage_location"))
        for bad in ("Z9", "B6", "", "BB2"):
            r = self.client.post("/api/pallets/load/", self.load_payload(location=bad), format="json")
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn("location", r.json()["fields"])

    def test_rejects_bad_fields(self):
        self.as_user(self.tech)
        cases = {
            "quantity": [0, -5, "abc", 1.5, 100_001, True],
            "pallet_number": ["", "has space", "x" * 33, "-lead"],
            "barcode": ["", "bad barcode", "x" * 65],
            "item_name": ["", "   ", "x" * 121],
        }
        for field, values in cases.items():
            for value in values:
                r = self.client.post("/api/pallets/load/", self.load_payload(**{field: value}), format="json")
                self.assertEqual(r.status_code, 400, (field, value))
                self.assertIn(field, r.json()["fields"], (field, value))
        self.assertEqual(Pallet.objects.count(), 0)

    def test_missing_fields_reported_per_field(self):
        self.as_user(self.tech)
        r = self.client.post("/api/pallets/load/", {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(set(r.json()["fields"]), {"pallet_number", "barcode", "item_name", "quantity", "location"})

    def test_conflicts(self):
        self.as_user(self.tech)
        self.assertEqual(self.client.post("/api/pallets/load/", self.load_payload(), format="json").status_code, 201)
        cases = [
            (dict(pallet_number="P-200", barcode="BC-200"), "location_occupied"),
            (dict(location="C3", barcode="BC-200"), "duplicate_pallet_number"),
            (dict(location="C3", pallet_number="P-200"), "duplicate_barcode"),
        ]
        for overrides, code in cases:
            r = self.client.post("/api/pallets/load/", self.load_payload(**overrides), format="json")
            self.assertEqual((r.status_code, r.json()["code"]), (409, code))
        self.assertEqual(Pallet.objects.filter(unloaded_at__isnull=True).count(), 1)

    def test_database_blocks_double_booking_even_if_app_checks_are_bypassed(self):
        loc = Location.objects.get(pk="B2")
        Pallet.objects.create(pallet_number="X1", barcode="b1", item_name="i", quantity=1, location=loc)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pallet.objects.create(pallet_number="X2", barcode="b2", item_name="i", quantity=1, location=loc)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pallet.objects.create(
                pallet_number="X3", barcode="b3", item_name="i", quantity=1, location_id="A1"
            )


class UnloadTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.as_user(self.tech)
        self.client.post("/api/pallets/load/", self.load_payload(), format="json")

    def test_unload_frees_location_and_keeps_history(self):
        r = self.client.post("/api/locations/B2/unload/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["warehouse"]["summary"]["occupied"], 0)
        pallet = Pallet.objects.get()
        self.assertIsNotNone(pallet.unloaded_at)
        self.assertEqual(pallet.unloaded_by_name, "tech1")

    def test_cannot_unload_twice_or_from_empty_cell(self):
        self.assertEqual(self.client.post("/api/locations/B2/unload/").status_code, 200)
        r = self.client.post("/api/locations/B2/unload/")
        self.assertEqual((r.status_code, r.json()["code"]), (409, "location_empty"))
        self.assertEqual(self.client.post("/api/locations/C3/unload/").status_code, 409)

    def test_a1_unknown_and_lowercase_codes(self):
        self.assertEqual(self.client.post("/api/locations/A1/unload/").status_code, 400)
        self.assertEqual(self.client.post("/api/locations/Z9/unload/").status_code, 400)
        self.assertEqual(self.client.post("/api/locations/b2/unload/").status_code, 200)

    def test_auditor_cannot_unload(self):
        self.as_user(self.auditor)
        self.assertEqual(self.client.post("/api/locations/B2/unload/").status_code, 403)
        self.assertEqual(Pallet.objects.filter(unloaded_at__isnull=True).count(), 1)

    def test_pallet_number_and_barcode_reusable_after_unload(self):
        self.client.post("/api/locations/B2/unload/")
        r = self.client.post("/api/pallets/load/", self.load_payload(location="C3"), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Pallet.objects.count(), 2)


class DashboardTests(BaseTestCase):
    def test_roles(self):
        for user, expected in ((self.admin, 200), (self.auditor, 200), (self.tech, 403)):
            self.as_user(user)
            self.assertEqual(self.client.get("/api/dashboard/").status_code, expected)
        self.anonymous()
        self.assertEqual(self.client.get("/api/dashboard/").status_code, 401)

    def test_history_is_reconstructed_from_load_and_unload_times(self):
        now = timezone.now()
        two_days_ago = now - timedelta(days=2)
        loc = Location.objects.get
        # in stock since 2 days ago
        Pallet.objects.create(pallet_number="A", barcode="a", item_name="i", quantity=5,
                              location=loc(pk="B2"), loaded_at=two_days_ago)
        # in stock 3 days ago, unloaded 1 day ago
        Pallet.objects.create(pallet_number="B", barcode="b", item_name="i", quantity=7,
                              location=loc(pk="C3"), loaded_at=now - timedelta(days=3),
                              unloaded_at=now - timedelta(days=1))
        self.as_user(self.auditor)
        body = self.client.get("/api/dashboard/").json()
        history = body["history"]
        self.assertEqual(len(history), 7)
        self.assertTrue(history[-1]["is_today"])
        self.assertEqual(history[-1]["occupied"], body["summary"]["occupied"], "today == live map")
        self.assertEqual(body["summary"]["occupied"], 1)
        self.assertEqual(body["summary"]["total_units"], 5)
        self.assertTrue(all(h["occupied"] + h["free"] == 24 for h in history))
        by_offset = [h["occupied"] for h in history]  # oldest -> today
        self.assertEqual(by_offset[:3], [0, 0, 0])      # before either was loaded
        self.assertEqual(by_offset[3], 1)               # 3 days ago: only B
        self.assertEqual(by_offset[4], 2)               # 2 days ago: A + B
        self.assertEqual(by_offset[5], 1)               # yesterday: B left
        self.assertEqual(by_offset[6], 1)               # today
        self.assertIn("end of that calendar day", body["history_definition"])

    def test_dashboard_reflects_new_operations(self):
        self.as_user(self.tech)
        self.client.post("/api/pallets/load/", self.load_payload(), format="json")
        self.as_user(self.auditor)
        body = self.client.get("/api/dashboard/").json()
        self.assertEqual(body["summary"]["occupied"], 1)
        self.assertEqual(body["summary"]["loaded_today"], 1)
        self.assertEqual(body["pallets"][0]["pallet_number"], "P-100")
        self.assertEqual(body["recent_activity"][0]["type"], "load")
