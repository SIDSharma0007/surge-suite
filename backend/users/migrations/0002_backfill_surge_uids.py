import secrets
from django.db import migrations


SURGE_UID_PREFIX = "usr_"
SURGE_UID_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
SURGE_UID_RANDOM_LEN = 6


def _generate_unique_uid(UserProfile):
    for _ in range(100):
        candidate = SURGE_UID_PREFIX + "".join(
            secrets.choice(SURGE_UID_ALPHABET) for _ in range(SURGE_UID_RANDOM_LEN)
        )
        if not UserProfile.objects.filter(surge_uid=candidate).exists():
            return candidate
    raise RuntimeError("Unable to generate unique Surge UID during migration.")


def backfill_surge_uids(apps, schema_editor):
    User = apps.get_model("auth", "User")
    UserProfile = apps.get_model("users", "UserProfile")

    existing_user_ids = set(UserProfile.objects.values_list("user_id", flat=True))
    for user in User.objects.all().order_by("id"):
        if user.id not in existing_user_ids:
            UserProfile.objects.create(
                user=user,
                surge_uid=_generate_unique_uid(UserProfile),
                biometric_ref=user.username,
            )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(backfill_surge_uids, noop_reverse),
    ]
