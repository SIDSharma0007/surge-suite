"""
MongoDB Identity, Workspace, and Membership Sync Service.

Maintains clean, separated collections in MongoDB with proper indexes and
uniqueness constraints while never exposing biometric face embeddings:
  - users: _id, surgeUid (unique), name, authIdentity, biometricRef, createdAt
  - workspaces: _id, workspaceId (unique), name, ownerId, settings, isArchived, createdAt
  - workspace_memberships: _id, workspaceId, userId, role, status, joinedAt
    (unique compound index on workspaceId + userId)

Operates gracefully when MongoDB is unavailable or during isolated unit tests.
"""
import logging
from datetime import datetime, timezone
from decouple import config as env_config
from django.conf import settings

logger = logging.getLogger(__name__)


class MongoIdentityStore:
    def __init__(self):
        self._client = None
        self._db = None
        self._indexes_ensured = False
        self._unavailable = False

    def _get_db(self):
        if getattr(settings, "TESTING", False):
            return None
        if self._unavailable:
            return None
        if self._db is not None:
            return self._db
        try:
            import pymongo

            mongo_uri = env_config("MONGO_URI", default="mongodb://localhost:27017/")
            db_name = env_config("DATABASE_NAME", default="surge_suite")
            self._client = pymongo.MongoClient(mongo_uri, serverSelectionTimeoutMS=1500)
            self._client.server_info()
            self._db = self._client[db_name]
            self.ensure_indexes()
            return self._db
        except Exception as err:
            logger.debug("MongoIdentityStore unavailable (falling back to relational DB): %s", err)
            self._unavailable = True
            return None

    def ensure_indexes(self, db=None):
        target_db = db if db is not None else self._db
        if target_db is None or self._indexes_ensured:
            return
        try:
            import pymongo

            # Users: unique surgeUid and auth username lookup
            target_db["users"].create_index([("surgeUid", pymongo.ASCENDING)], unique=True, name="uniq_surge_uid")
            target_db["users"].create_index(
                [("authIdentity.username", pymongo.ASCENDING)],
                unique=True,
                sparse=True,
                name="uniq_auth_username",
            )

            # Workspaces: unique workspaceId and ownerId index
            target_db["workspaces"].create_index(
                [("workspaceId", pymongo.ASCENDING)], unique=True, name="uniq_workspace_id"
            )
            target_db["workspaces"].create_index([("ownerId", pymongo.ASCENDING)], name="idx_workspace_owner")

            # Workspace Memberships: unique (workspaceId, userId) scoped to active workspace
            target_db["workspace_memberships"].create_index(
                [("workspaceId", pymongo.ASCENDING), ("userId", pymongo.ASCENDING)],
                unique=True,
                name="uniq_workspace_member",
            )
            target_db["workspace_memberships"].create_index(
                [("userId", pymongo.ASCENDING)], name="idx_membership_user"
            )
            self._indexes_ensured = True
        except Exception as err:
            logger.warning("Failed to ensure MongoDB indexes: %s", err)

    def sync_user(self, user, profile, db=None):
        """
        Upsert public user identity document in MongoDB `users` collection.
        Never stores or exposes biometric embeddings.
        """
        target_db = db if db is not None else self._get_db()
        if target_db is None or not user or not profile:
            return False
        try:
            now = datetime.now(timezone.utc)
            created_at = getattr(profile, "created_at", None) or now
            doc = {
                "surgeUid": profile.surge_uid,
                "name": profile.display_name,
                "authIdentity": {
                    "username": user.username,
                    "isActive": user.is_active,
                },
                "biometricRef": profile.biometric_ref or user.username,
                "updatedAt": now,
            }
            target_db["users"].update_one(
                {"surgeUid": profile.surge_uid},
                {"$set": doc, "$setOnInsert": {"createdAt": created_at}},
                upsert=True,
            )
            return True
        except Exception as err:
            logger.debug("Mongo sync_user skipped: %s", err)
            return False

    def sync_workspace(self, workspace, db=None):
        target_db = db if db is not None else self._get_db()
        if target_db is None or not workspace:
            return False
        try:
            from users.models import get_or_create_user_profile

            owner_profile = get_or_create_user_profile(workspace.owner)
            now = datetime.now(timezone.utc)
            doc = {
                "workspaceId": str(workspace.id),
                "name": workspace.name,
                "ownerId": owner_profile.surge_uid,
                "isArchived": workspace.is_archived,
                "settings": {
                    "aiProvider": workspace.ai_provider,
                    "aiModel": workspace.ai_model,
                    "contextWindowLimit": workspace.context_window_limit,
                    "institutionalKnowledgeEnabled": workspace.institutional_knowledge_enabled,
                    "policyEngineEnabled": workspace.policy_engine_enabled,
                    "workflowExecutionEnabled": workspace.workflow_execution_enabled,
                    "allowAdminMemberManagement": getattr(workspace, "allow_admin_member_management", True),
                },
                "updatedAt": now,
            }
            target_db["workspaces"].update_one(
                {"workspaceId": str(workspace.id)},
                {"$set": doc, "$setOnInsert": {"createdAt": workspace.created_at or now}},
                upsert=True,
            )
            # Ensure owner membership record is mirrored cleanly
            target_db["workspace_memberships"].update_one(
                {"workspaceId": str(workspace.id), "userId": owner_profile.surge_uid},
                {
                    "$set": {"role": "OWNER", "status": "ACTIVE"},
                    "$setOnInsert": {"joinedAt": workspace.created_at or now},
                },
                upsert=True,
            )
            return True
        except Exception as err:
            logger.debug("Mongo sync_workspace skipped: %s", err)
            return False

    def sync_membership(self, membership, db=None):
        target_db = db if db is not None else self._get_db()
        if target_db is None or not membership:
            return False
        try:
            from users.models import get_or_create_user_profile

            member_profile = get_or_create_user_profile(membership.user)
            now = datetime.now(timezone.utc)
            target_db["workspace_memberships"].update_one(
                {"workspaceId": str(membership.workspace_id), "userId": member_profile.surge_uid},
                {
                    "$set": {
                        "role": membership.role,
                        "status": getattr(membership, "status", "ACTIVE"),
                    },
                    "$setOnInsert": {"joinedAt": membership.created_at or now},
                },
                upsert=True,
            )
            return True
        except Exception as err:
            logger.debug("Mongo sync_membership skipped: %s", err)
            return False

    def delete_membership(self, workspace_id, user, db=None):
        target_db = db if db is not None else self._get_db()
        if target_db is None or not user:
            return False
        try:
            from users.models import get_or_create_user_profile

            member_profile = get_or_create_user_profile(user)
            target_db["workspace_memberships"].delete_one(
                {"workspaceId": str(workspace_id), "userId": member_profile.surge_uid}
            )
            return True
        except Exception as err:
            logger.debug("Mongo delete_membership skipped: %s", err)
            return False


mongo_store = MongoIdentityStore()
