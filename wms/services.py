"""Warehouse business logic. Views stay thin; every state change goes through here."""
from datetime import datetime, time, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .exceptions import ConflictError, DomainError
from .models import TRANSFER_POINT, Location, Pallet
from .serializers import LocationSerializer, PalletSerializer

HISTORY_DAYS = 7
HISTORY_DEFINITION = (
    "Each past day shows the number of pallets in stock at the end of that calendar day "
    "(23:59:59 local warehouse time), reconstructed from each pallet's load and unload "
    "timestamps. Today's point is the live count right now, so it always matches the map. "
    "Free = storage capacity - occupied."
)


def active_pallets():
    return Pallet.objects.filter(unloaded_at__isnull=True)


def storage_capacity():
    return Location.objects.filter(is_transfer_point=False).count()


def warehouse_state():
    """Full map snapshot used by the UI (polled every few seconds)."""
    active = {p.location_id: p for p in active_pallets()}
    locations = LocationSerializer(Location.objects.all(), many=True, context={"active": active}).data
    capacity = storage_capacity()
    return {
        "locations": locations,
        "summary": {
            "occupied": len(active),
            "free": capacity - len(active),
            "capacity": capacity,
        },
        "server_time": timezone.now(),
    }


def _lock_storage_location(code):
    location = Location.objects.select_for_update().filter(pk=code).first()
    if location is None:
        raise DomainError(
            f"Location {code} does not exist.",
            code="unknown_location",
            fields={"location": [f"Location {code} does not exist."]},
        )
    if location.is_transfer_point or location.code == TRANSFER_POINT:
        raise DomainError(
            f"{TRANSFER_POINT} is the transfer point, not a storage location.",
            code="not_storage_location",
            fields={"location": [f"{TRANSFER_POINT} is the transfer point; choose a storage location."]},
        )
    return location


def load_pallet(*, user, pallet_number, barcode, item_name, quantity, location_code):
    """Palletise at A1 and shuttle the pallet to `location_code` (atomic)."""
    with transaction.atomic():
        location = _lock_storage_location(location_code)

        if active_pallets().filter(location=location).exists():
            raise ConflictError(
                f"Location {location.code} is already occupied.",
                code="location_occupied",
                fields={"location": [f"{location.code} is already occupied."]},
            )
        if active_pallets().filter(pallet_number=pallet_number).exists():
            raise ConflictError(
                f"Pallet {pallet_number} is already in the warehouse.",
                code="duplicate_pallet_number",
                fields={"pallet_number": ["This pallet number is already in stock."]},
            )
        if active_pallets().filter(barcode=barcode).exists():
            raise ConflictError(
                f"Barcode {barcode} is already assigned to a pallet in stock.",
                code="duplicate_barcode",
                fields={"barcode": ["This barcode is already on a pallet in stock."]},
            )

        try:
            return Pallet.objects.create(
                pallet_number=pallet_number,
                barcode=barcode,
                item_name=item_name,
                quantity=quantity,
                location=location,
                loaded_by=user,
                loaded_by_name=user.get_username(),
            )
        except IntegrityError:
            # Defence in depth: the partial unique indexes caught a race the checks missed.
            raise ConflictError(
                "The warehouse changed while saving. Refresh and try again.", code="conflict"
            )


def unload_pallet(*, user, location_code):
    """Return the pallet at `location_code` to A1; it leaves warehouse stock (atomic)."""
    with transaction.atomic():
        location = _lock_storage_location(location_code)
        pallet = active_pallets().select_for_update().filter(location=location).first()
        if pallet is None:
            raise ConflictError(
                f"Location {location.code} is already empty.",
                code="location_empty",
            )
        pallet.unloaded_at = timezone.now()
        pallet.unloaded_by = user
        pallet.unloaded_by_name = user.get_username()
        pallet.save(update_fields=["unloaded_at", "unloaded_by", "unloaded_by_name"])
        return pallet


def _occupied_at(moment):
    return (
        Pallet.objects.filter(loaded_at__lte=moment)
        .filter(Q(unloaded_at__isnull=True) | Q(unloaded_at__gt=moment))
        .count()
    )


def occupancy_history(now=None):
    now = now or timezone.now()
    tz = timezone.get_current_timezone()
    today = timezone.localtime(now).date()
    capacity = storage_capacity()
    history = []
    for offset in range(HISTORY_DAYS - 1, -1, -1):
        day = today - timedelta(days=offset)
        moment = now if offset == 0 else datetime.combine(day, time.max, tzinfo=tz)
        occupied = _occupied_at(moment)
        history.append(
            {
                "date": day.isoformat(),
                "occupied": occupied,
                "free": capacity - occupied,
                "is_today": offset == 0,
            }
        )
    return history


def _recent_activity(limit=10):
    events = []
    for p in Pallet.objects.order_by("-loaded_at")[:limit]:
        events.append(
            {
                "type": "load",
                "at": p.loaded_at,
                "pallet_number": p.pallet_number,
                "location": p.location_id,
                "item_name": p.item_name,
                "quantity": p.quantity,
                "by": p.loaded_by_name or "unknown",
            }
        )
    for p in Pallet.objects.filter(unloaded_at__isnull=False).order_by("-unloaded_at")[:limit]:
        events.append(
            {
                "type": "unload",
                "at": p.unloaded_at,
                "pallet_number": p.pallet_number,
                "location": p.location_id,
                "item_name": p.item_name,
                "quantity": p.quantity,
                "by": p.unloaded_by_name or "unknown",
            }
        )
    events.sort(key=lambda e: e["at"], reverse=True)
    return events[:limit]


def dashboard_data(now=None):
    now = now or timezone.now()
    capacity = storage_capacity()
    stock = active_pallets().select_related("location").order_by("location__row", "location__column")
    pallets = list(stock)
    occupied = len(pallets)
    midnight = datetime.combine(
        timezone.localtime(now).date(), time.min, tzinfo=timezone.get_current_timezone()
    )
    oldest = min(pallets, key=lambda p: p.loaded_at) if pallets else None
    return {
        "summary": {
            "occupied": occupied,
            "free": capacity - occupied,
            "capacity": capacity,
            "utilisation_percent": round(100 * occupied / capacity, 1) if capacity else 0,
            "total_units": active_pallets().aggregate(total=Sum("quantity"))["total"] or 0,
            "loaded_today": Pallet.objects.filter(loaded_at__gte=midnight).count(),
            "unloaded_today": Pallet.objects.filter(unloaded_at__gte=midnight).count(),
            "oldest_pallet": PalletSerializer(oldest).data if oldest else None,
        },
        "history": occupancy_history(now),
        "history_definition": HISTORY_DEFINITION,
        "pallets": PalletSerializer(pallets, many=True).data,
        "recent_activity": _recent_activity(),
        "server_time": now,
    }
