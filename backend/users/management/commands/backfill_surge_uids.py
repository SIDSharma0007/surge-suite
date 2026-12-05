from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from users.models import get_or_create_user_profile
from users.services.mongo_sync import mongo_store
from workspace.models import Workspace, WorkspaceMembership


class Command(BaseCommand):
    help = "Safely assign unique Surge UIDs (<= 10 chars) to all existing users and sync identity records to MongoDB."

    def handle(self, *args, **options):
        created_count = 0
        total_users = 0

        for user in User.objects.all().order_by("id"):
            total_users += 1
            existed = hasattr(user, "profile")
            profile = get_or_create_user_profile(user)
            if not existed:
                created_count += 1
            mongo_store.sync_user(user, profile)

        for ws in Workspace.objects.select_related("owner").all():
            mongo_store.sync_workspace(ws)

        for membership in WorkspaceMembership.objects.select_related("user", "workspace").all():
            mongo_store.sync_membership(membership)

        self.stdout.write(
            self.style.SUCCESS(
                f"Surge UID backfill complete: {total_users} total users processed, {created_count} new profiles assigned."
            )
        )
