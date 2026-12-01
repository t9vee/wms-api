from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from wms.auth import issue_token
from wms.models import User

FAST_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
PASSWORD = "S3cure-test-pass!"


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class BaseTestCase(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user("admin1", password=PASSWORD, role=User.Role.ADMIN)
        self.auditor = User.objects.create_user("audit1", password=PASSWORD, role=User.Role.AUDITOR)
        self.tech = User.objects.create_user("tech1", password=PASSWORD, role=User.Role.TECHNICIAN)

    def as_user(self, user):
        raw, _ = issue_token(user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
        return raw

    def anonymous(self):
        self.client.credentials()

    def load_payload(self, **overrides):
        payload = {
            "pallet_number": "P-100",
            "barcode": "8901234500001",
            "item_name": "Cement bags",
            "quantity": 10,
            "location": "B2",
        }
        payload.update(overrides)
        return payload
