from django.db import migrations

COLUMNS = "ABCDE"
ROWS = range(1, 6)


def create_reference_data(apps, schema_editor):
    """The 5x5 floor plan and the single shuttle are structural data, not demo data:
    the app cannot work without them, so they ship with the schema."""
    Location = apps.get_model("wms", "Location")
    Shuttle = apps.get_model("wms", "Shuttle")
    for row in ROWS:
        for column in COLUMNS:
            code = f"{column}{row}"
            Location.objects.get_or_create(
                code=code,
                defaults={"column": column, "row": row, "is_transfer_point": code == "A1"},
            )
    Shuttle.objects.get_or_create(
        identifier="SHUTTLE-01", defaults={"status": "IDLE", "battery_percent": 87}
    )


class Migration(migrations.Migration):
    dependencies = [("wms", "0001_initial")]

    operations = [migrations.RunPython(create_reference_data, migrations.RunPython.noop)]
