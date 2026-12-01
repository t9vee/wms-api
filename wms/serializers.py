import re

from django.contrib.auth import password_validation
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Location, Pallet, Shuttle, User

PALLET_NUMBER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
BARCODE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
LOCATION_RE = re.compile(r"^[A-Ea-e][1-5]$")
MAX_QUANTITY = 100_000

ASSIGNABLE_ROLES = [User.Role.AUDITOR, User.Role.TECHNICIAN]


class PalletSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location_id", read_only=True)
    status = serializers.SerializerMethodField()

    class Meta:
        model = Pallet
        fields = [
            "id",
            "pallet_number",
            "barcode",
            "item_name",
            "quantity",
            "location",
            "status",
            "loaded_at",
            "loaded_by_name",
            "unloaded_at",
            "unloaded_by_name",
        ]
        read_only_fields = fields

    def get_status(self, obj):
        return "stored" if obj.unloaded_at is None else "unloaded"


class LocationSerializer(serializers.ModelSerializer):
    """Needs context['active'] = {location_code: Pallet} to avoid N+1 queries."""

    status = serializers.SerializerMethodField()
    pallet = serializers.SerializerMethodField()

    class Meta:
        model = Location
        fields = ["code", "column", "row", "is_transfer_point", "status", "pallet"]
        read_only_fields = fields

    def get_status(self, obj):
        if obj.is_transfer_point:
            return "transfer"
        return "occupied" if obj.code in self.context["active"] else "free"

    def get_pallet(self, obj):
        pallet = self.context["active"].get(obj.code)
        return PalletSerializer(pallet).data if pallet else None


class LoadSerializer(serializers.Serializer):
    pallet_number = serializers.CharField(max_length=32)
    barcode = serializers.CharField(max_length=64)
    item_name = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY)
    location = serializers.CharField(max_length=3)

    def validate_pallet_number(self, value):
        if not PALLET_NUMBER_RE.match(value):
            raise serializers.ValidationError(
                "Use letters, digits, '-' or '_' (max 32 characters, starting with a letter or digit)."
            )
        return value.upper()

    def validate_barcode(self, value):
        if not BARCODE_RE.match(value):
            raise serializers.ValidationError(
                "Use letters, digits, '.', '-' or '_' only (max 64 characters, no spaces)."
            )
        return value

    def validate_item_name(self, value):
        if any(ord(ch) < 32 for ch in value):
            raise serializers.ValidationError("Item name contains control characters.")
        return value

    def validate_location(self, value):
        if not LOCATION_RE.match(value):
            raise serializers.ValidationError("Use a grid location such as B2 (columns A-E, rows 1-5).")
        return value.upper()


class ShuttleSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = Shuttle
        fields = ["identifier", "status", "status_label", "battery_percent", "updated_at"]
        read_only_fields = fields


# --- Users -----------------------------------------------------------------
class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "last_login", "date_joined"]
        read_only_fields = fields


def _check_password(password, user):
    try:
        password_validation.validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({"password": list(exc.messages)})


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)
    role = serializers.ChoiceField(choices=ASSIGNABLE_ROLES)

    def validate_username(self, value):
        try:
            UnicodeUsernameValidator()(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages))
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("A user with that username already exists.")
        return value

    def validate(self, attrs):
        _check_password(attrs["password"], User(username=attrs["username"]))
        return attrs

    def create(self, validated_data):
        return User.objects.create_user(
            username=validated_data["username"],
            password=validated_data["password"],
            role=validated_data["role"],
        )


class UserUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=ASSIGNABLE_ROLES, required=False)
    is_active = serializers.BooleanField(required=False)
    password = serializers.CharField(
        max_length=128, write_only=True, required=False, trim_whitespace=False
    )

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide at least one of: role, is_active, password.")
        if "password" in attrs:
            _check_password(attrs["password"], self.context["target"])
        return attrs
