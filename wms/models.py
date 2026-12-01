from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as DjangoUserManager
from django.core.validators import MaxValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

TRANSFER_POINT = "A1"


class UserManager(DjangoUserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("role", "admin")
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    """Application user. `role` drives every permission check on the backend."""

    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        AUDITOR = "auditor", "Auditor"
        TECHNICIAN = "technician", "Technician"

    # Least privilege by default: a user with no explicit role is read-only.
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.AUDITOR)

    objects = UserManager()

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)


class AuthToken(models.Model):
    """Opaque bearer token. Only a SHA-256 hash is stored; one row per session."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="auth_tokens")
    key_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(db_index=True)


class Location(models.Model):
    """One cell of the 5x5 grid. A1 is the transfer point; the rest store pallets."""

    code = models.CharField(max_length=3, primary_key=True)
    column = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField()
    is_transfer_point = models.BooleanField(default=False)

    class Meta:
        ordering = ["row", "column"]
        constraints = [
            models.UniqueConstraint(
                fields=["is_transfer_point"],
                condition=Q(is_transfer_point=True),
                name="single_transfer_point",
            )
        ]

    def __str__(self):
        return self.code


class Pallet(models.Model):
    """A pallet's full life in the warehouse.

    A pallet is *in stock* while `unloaded_at` is NULL. Unloading stamps
    `unloaded_at` instead of deleting the row, so history (and the dashboard
    chart) can be derived from real events. Partial unique indexes guarantee
    at the database level that active pallets never share a location, pallet
    number or barcode, even under concurrent requests.
    """

    pallet_number = models.CharField(max_length=32)
    barcode = models.CharField(max_length=64)
    item_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="pallets")

    loaded_at = models.DateTimeField(default=timezone.now, db_index=True)
    loaded_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    loaded_by_name = models.CharField(max_length=150, blank=True)

    unloaded_at = models.DateTimeField(null=True, blank=True, db_index=True)
    unloaded_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    unloaded_by_name = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["-loaded_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["location"],
                condition=Q(unloaded_at__isnull=True),
                name="uniq_active_pallet_per_location",
            ),
            models.UniqueConstraint(
                fields=["pallet_number"],
                condition=Q(unloaded_at__isnull=True),
                name="uniq_active_pallet_number",
            ),
            models.UniqueConstraint(
                fields=["barcode"],
                condition=Q(unloaded_at__isnull=True),
                name="uniq_active_barcode",
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="pallet_quantity_positive"),
            models.CheckConstraint(
                condition=~Q(location=TRANSFER_POINT), name="pallet_not_stored_at_transfer_point"
            ),
            models.CheckConstraint(
                condition=Q(unloaded_at__isnull=True) | Q(unloaded_at__gte=F("loaded_at")),
                name="pallet_unloaded_after_loaded",
            ),
        ]

    @property
    def is_stored(self):
        return self.unloaded_at is None

    def __str__(self):
        return f"{self.pallet_number} @ {self.location_id}"


class Shuttle(models.Model):
    """The single shuttle. Values are read-only in the app (editable in Django admin)."""

    class Status(models.TextChoices):
        IDLE = "IDLE", "Idle"
        MOVING = "MOVING", "Moving"
        CHARGING = "CHARGING", "Charging"
        FAULT = "FAULT", "Fault"
        OFFLINE = "OFFLINE", "Offline"

    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.IDLE)
    battery_percent = models.PositiveSmallIntegerField(validators=[MaxValueValidator(100)])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(battery_percent__lte=100), name="shuttle_battery_max_100"
            )
        ]

    def __str__(self):
        return self.identifier
