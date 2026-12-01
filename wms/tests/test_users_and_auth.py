from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from wms.models import AuthToken, User

from .base import PASSWORD, BaseTestCase


class AuthTests(BaseTestCase):
    def login(self, username="tech1", password=PASSWORD):
        return self.client.post("/api/auth/login/", {"username": username, "password": password}, format="json")

    def test_login_me_logout(self):
        r = self.login()
        self.assertEqual(r.status_code, 200, r.content)
        token = r.json()["token"]
        self.assertEqual(r.json()["user"]["role"], "technician")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(self.client.get("/api/auth/me/").json()["username"], "tech1")
        self.assertEqual(self.client.post("/api/auth/logout/").status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)

    def test_tokens_are_hashed_and_per_session(self):
        a = self.login().json()["token"]
        b = self.login().json()["token"]
        self.assertNotEqual(a, b)
        self.assertEqual(AuthToken.objects.count(), 2)
        self.assertFalse(AuthToken.objects.filter(key_hash=a).exists())
        # logging out one session leaves the other valid
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {a}")
        self.client.post("/api/auth/logout/")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {b}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)

    def test_bad_credentials(self):
        self.assertEqual(self.login(password="wrong").status_code, 401)
        self.assertEqual(self.login(username="nobody").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login/", {}, format="json").status_code, 400)

    def test_inactive_user_cannot_log_in(self):
        self.tech.is_active = False
        self.tech.save()
        self.assertEqual(self.login().status_code, 401)

    def test_expired_token_rejected(self):
        raw = self.as_user(self.tech)
        AuthToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        self.assertIsNotNone(raw)

    def test_garbage_token_rejected(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")
        self.assertEqual(self.client.get("/api/locations/").status_code, 401)

    def test_login_is_throttled(self):
        from django.test import override_settings
        from rest_framework.settings import api_settings

        cache.clear()
        rates = dict(api_settings.DEFAULT_THROTTLE_RATES, login="3/min")
        with override_settings(REST_FRAMEWORK={**__import__("django.conf").conf.settings.REST_FRAMEWORK,
                                               "DEFAULT_THROTTLE_RATES": rates}):
            from rest_framework.throttling import ScopedRateThrottle
            ScopedRateThrottle.THROTTLE_RATES = rates
            codes = [self.login(password="x").status_code for _ in range(5)]
        ScopedRateThrottle.THROTTLE_RATES = api_settings.DEFAULT_THROTTLE_RATES
        self.assertIn(429, codes)


class UserAdminTests(BaseTestCase):
    def test_only_admin_can_manage_users(self):
        for user in (self.auditor, self.tech):
            self.as_user(user)
            self.assertEqual(self.client.get("/api/users/").status_code, 403)
            self.assertEqual(
                self.client.post("/api/users/", {"username": "x", "password": PASSWORD, "role": "auditor"}, format="json").status_code,
                403,
            )
        self.anonymous()
        self.assertEqual(self.client.get("/api/users/").status_code, 401)

    def test_admin_creates_user_who_can_log_in(self):
        self.as_user(self.admin)
        r = self.client.post("/api/users/", {"username": "newtech", "password": "Another-Good-1!", "role": "technician"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertNotIn("password", r.json())
        self.anonymous()
        r = self.client.post("/api/auth/login/", {"username": "newtech", "password": "Another-Good-1!"}, format="json")
        self.assertEqual(r.status_code, 200)

    def test_create_validation(self):
        self.as_user(self.admin)
        post = lambda **kw: self.client.post("/api/users/", {"username": "u1", "password": PASSWORD, "role": "auditor", **kw}, format="json")
        self.assertIn("password", post(password="short").json()["fields"])
        self.assertIn("password", post(password="1234567890123").json()["fields"])
        self.assertIn("role", post(role="admin").json()["fields"], "admin role is not assignable via API")
        self.assertIn("username", post(username="TECH1").json()["fields"], "case-insensitive uniqueness")
        self.assertIn("username", post(username="bad name!").json()["fields"])

    def test_change_role_takes_effect_immediately(self):
        self.as_user(self.tech)
        self.assertEqual(self.client.get("/api/dashboard/").status_code, 403)
        self.as_user(self.admin)
        r = self.client.patch(f"/api/users/{self.tech.id}/", {"role": "auditor"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.as_user(self.tech)
        self.assertEqual(self.client.get("/api/dashboard/").status_code, 200)
        self.assertEqual(self.client.post("/api/pallets/load/", self.load_payload(), format="json").status_code, 403)

    def test_password_reset_ends_existing_sessions(self):
        old = self.as_user(self.tech)
        self.as_user(self.admin)
        r = self.client.patch(f"/api/users/{self.tech.id}/", {"password": "Brand-New-Pass-9"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {old}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        self.client.credentials()
        ok = self.client.post("/api/auth/login/", {"username": "tech1", "password": "Brand-New-Pass-9"}, format="json")
        self.assertEqual(ok.status_code, 200)

    def test_deactivate_and_delete_remove_access(self):
        raw = self.as_user(self.tech)
        self.as_user(self.admin)
        self.assertEqual(self.client.patch(f"/api/users/{self.tech.id}/", {"is_active": False}, format="json").status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        self.as_user(self.admin)
        self.assertEqual(self.client.delete(f"/api/users/{self.auditor.id}/").status_code, 204)
        self.assertFalse(User.objects.filter(pk=self.auditor.pk).exists())

    def test_deleting_user_keeps_pallet_audit_trail(self):
        self.as_user(self.tech)
        self.client.post("/api/pallets/load/", self.load_payload(), format="json")
        self.as_user(self.admin)
        self.client.delete(f"/api/users/{self.tech.id}/")
        body = self.client.get("/api/locations/").json()
        b2 = next(l for l in body["locations"] if l["code"] == "B2")
        self.assertEqual(b2["pallet"]["loaded_by_name"], "tech1")

    def test_admin_accounts_are_protected(self):
        other_admin = User.objects.create_user("admin2", password=PASSWORD, role=User.Role.ADMIN)
        self.as_user(self.admin)
        for target in (self.admin, other_admin):
            r = self.client.patch(f"/api/users/{target.id}/", {"role": "auditor"}, format="json")
            self.assertEqual((r.status_code, r.json()["code"]), (403, "admin_protected"))
            self.assertEqual(self.client.delete(f"/api/users/{target.id}/").status_code, 403)
        self.assertEqual(User.objects.filter(role="admin").count(), 2)

    def test_empty_patch_rejected(self):
        self.as_user(self.admin)
        self.assertEqual(self.client.patch(f"/api/users/{self.tech.id}/", {}, format="json").status_code, 400)
