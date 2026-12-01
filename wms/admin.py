from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Location, Pallet, Shuttle, User


@admin.register(User)
class WmsUserAdmin(UserAdmin):
    list_display = ("username", "role", "is_active", "is_staff")
    fieldsets = UserAdmin.fieldsets + (("Warehouse", {"fields": ("role",)}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Warehouse", {"fields": ("role",)}),)


@admin.register(Shuttle)
class ShuttleAdmin(admin.ModelAdmin):
    list_display = ("identifier", "status", "battery_percent", "updated_at")


@admin.register(Pallet)
class PalletAdmin(admin.ModelAdmin):
    list_display = ("pallet_number", "location", "item_name", "quantity", "loaded_at", "unloaded_at")
    list_filter = ("location",)
    search_fields = ("pallet_number", "barcode", "item_name")


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("code", "is_transfer_point")
