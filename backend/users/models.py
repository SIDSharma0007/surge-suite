import re
import secrets
from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver

SURGE_UID_PREFIX = "usr_"
SURGE_UID_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
SURGE_UID_RANDOM_LEN = 6  # len("usr_") + 6 = 10 characters total
SURGE_UID_MAX_LENGTH = 10
SURGE_UID_PATTERN = re.compile(r"^usr_[a-z0-9]{1,6}$")


def normalize_surge_uid(uid: str) -> str:
    if not isinstance(uid, str):
        return ""
    return uid.strip().lower()


def is_valid_surge_uid(uid: str) -> bool:
    normalized = normalize_surge_uid(uid)
    return bool(normalized) and len(normalized) <= SURGE_UID_MAX_LENGTH and bool(SURGE_UID_PATTERN.match(normalized))


def generate_surge_uid() -> str:
    """
    Generate a unique, opaque Surge UID with max length 10 characters.
    Example: usr_a7k9m2
    """
    for _ in range(100):
        candidate = SURGE_UID_PREFIX + "".join(
            secrets.choice(SURGE_UID_ALPHABET) for _ in range(SURGE_UID_RANDOM_LEN)
        )
        if not UserProfile.objects.filter(surge_uid=candidate).exists():
            return candidate
    raise RuntimeError("Unable to generate a unique Surge UID.")


class UserProfile(models.Model):
    """
    Canonical public identity record for a Surge Suite user.
    Separates public identity (surge_uid) from Django internal PKs, MongoDB _id,
    and private biometric embeddings (biometric_ref).
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    surge_uid = models.CharField(
        max_length=SURGE_UID_MAX_LENGTH,
        unique=True,
        db_index=True,
        editable=False,
    )
    biometric_ref = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_index=True,
        help_text="Opaque reference to the private biometric record. Embeddings are never stored here.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["surge_uid"]),
            models.Index(fields=["biometric_ref"]),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            # Enforce immutability of surge_uid once assigned
            existing_uid = (
                UserProfile.objects.filter(pk=self.pk)
                .values_list("surge_uid", flat=True)
                .first()
            )
            if existing_uid:
                self.surge_uid = existing_uid

        if not self.surge_uid:
            self.surge_uid = generate_surge_uid()

        self.surge_uid = normalize_surge_uid(self.surge_uid)
        if len(self.surge_uid) > SURGE_UID_MAX_LENGTH:
            raise ValueError(f"surge_uid must not exceed {SURGE_UID_MAX_LENGTH} characters.")

        super().save(*args, **kwargs)

    @property
    def display_name(self) -> str:
        full_name = f"{self.user.first_name} {self.user.last_name}".strip()
        return full_name or self.user.username

    def __str__(self):
        return f"{self.display_name} ({self.surge_uid})"


def get_or_create_user_profile(user: User, biometric_ref: str = None) -> UserProfile:
    """
    Safely fetch or lazily create the UserProfile for a Django User.
    """
    profile, created = UserProfile.objects.get_or_create(
        user=user,
        defaults={
            "surge_uid": generate_surge_uid(),
            "biometric_ref": biometric_ref if biometric_ref is not None else user.username,
        },
    )
    if biometric_ref and not profile.biometric_ref:
        profile.biometric_ref = biometric_ref
        profile.save(update_fields=["biometric_ref", "updated_at"])
    return profile


@receiver(post_save, sender=User)
def ensure_user_profile(sender, instance, created, **kwargs):
    if created:
        get_or_create_user_profile(instance)
