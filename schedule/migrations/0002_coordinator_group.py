from django.conf import settings
from django.db import migrations


def create_coordinator_group(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.get_or_create(name="coordinators")


def remove_coordinator_group(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.filter(name="coordinators").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("schedule", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(create_coordinator_group, remove_coordinator_group),
    ]
