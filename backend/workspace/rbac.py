"""
Centralized Workspace-Specific Role-Based Access Control (RBAC).

Single source of truth for:
  - Workspace roles (OWNER, ADMIN, MEMBER, VIEWER)
  - Granular permissions per role
  - Allowed UI modules per role
  - Member-management & ownership-transfer authorization rules
  - Odin & MCP tool authorization checks

Roles are strictly scoped to (user, workspace) memberships — never global accounts
and never trusted from frontend payloads.
"""
from typing import Optional, Tuple

ROLE_OWNER = "OWNER"
ROLE_ADMIN = "ADMIN"
ROLE_MEMBER = "MEMBER"
ROLE_VIEWER = "VIEWER"
ROLE_NONE = "NONE"

ASSIGNABLE_MEMBER_ROLES = (ROLE_ADMIN, ROLE_MEMBER, ROLE_VIEWER)
ADMIN_ASSIGNABLE_ROLES = (ROLE_MEMBER, ROLE_VIEWER)

ROLE_HIERARCHY = {
    ROLE_NONE: 0,
    ROLE_VIEWER: 1,
    ROLE_MEMBER: 2,
    ROLE_ADMIN: 3,
    ROLE_OWNER: 4,
}

# Granular permission identifiers
PERM_WORKSPACE_VIEW = "workspace.view"
PERM_WORKSPACE_RENAME = "workspace.rename"
PERM_WORKSPACE_ARCHIVE = "workspace.archive"
PERM_WORKSPACE_TRANSFER_OWNERSHIP = "workspace.transfer_ownership"
PERM_SETTINGS_VIEW = "workspace.settings.view"
PERM_SETTINGS_EDIT = "workspace.settings.edit"
PERM_MEMBERS_VIEW = "workspace.members.view"
PERM_MEMBERS_MANAGE = "workspace.members.manage"
PERM_MEMBERS_MANAGE_ADMINS = "workspace.members.manage_admins"
PERM_AUDIT_VIEW = "workspace.audit.view"
PERM_SKILLS_MANAGE = "workspace.skills.manage"
PERM_CONTEXT_READ = "workspace.context.read"
PERM_CONTEXT_WRITE = "workspace.context.write"
PERM_CONTEXT_DELETE = "workspace.context.delete"
PERM_TASKS_VIEW = "tasks.view"
PERM_TASKS_CREATE = "tasks.create"
PERM_TASKS_EXECUTE = "tasks.execute"
PERM_REQUESTS_VIEW = "requests.view"
PERM_REQUESTS_CREATE = "requests.create"
PERM_REVIEW_CENTER_ACCESS = "review_center.access"
PERM_REVIEW_CENTER_DECIDE = "review_center.decide"
PERM_DM_AGENT_USE = "dm_agent.use"
PERM_ODIN_READ = "odin.read"
PERM_ODIN_WRITE = "odin.write"
PERM_ODIN_ADMIN = "odin.admin"
PERM_PROVIDERS_MANAGE = "providers.manage"
PERM_POLICIES_MANAGE = "policies.manage"

ROLE_PERMISSIONS = {
    ROLE_OWNER: frozenset({
        PERM_WORKSPACE_VIEW,
        PERM_WORKSPACE_RENAME,
        PERM_WORKSPACE_ARCHIVE,
        PERM_WORKSPACE_TRANSFER_OWNERSHIP,
        PERM_SETTINGS_VIEW,
        PERM_SETTINGS_EDIT,
        PERM_MEMBERS_VIEW,
        PERM_MEMBERS_MANAGE,
        PERM_MEMBERS_MANAGE_ADMINS,
        PERM_AUDIT_VIEW,
        PERM_SKILLS_MANAGE,
        PERM_CONTEXT_READ,
        PERM_CONTEXT_WRITE,
        PERM_CONTEXT_DELETE,
        PERM_TASKS_VIEW,
        PERM_TASKS_CREATE,
        PERM_TASKS_EXECUTE,
        PERM_REQUESTS_VIEW,
        PERM_REQUESTS_CREATE,
        PERM_REVIEW_CENTER_ACCESS,
        PERM_REVIEW_CENTER_DECIDE,
        PERM_DM_AGENT_USE,
        PERM_ODIN_READ,
        PERM_ODIN_WRITE,
        PERM_ODIN_ADMIN,
        PERM_PROVIDERS_MANAGE,
        PERM_POLICIES_MANAGE,
    }),
    ROLE_ADMIN: frozenset({
        PERM_WORKSPACE_VIEW,
        PERM_SETTINGS_VIEW,
        PERM_SETTINGS_EDIT,
        PERM_MEMBERS_VIEW,
        PERM_MEMBERS_MANAGE,
        PERM_AUDIT_VIEW,
        PERM_SKILLS_MANAGE,
        PERM_CONTEXT_READ,
        PERM_CONTEXT_WRITE,
        PERM_CONTEXT_DELETE,
        PERM_TASKS_VIEW,
        PERM_TASKS_CREATE,
        PERM_TASKS_EXECUTE,
        PERM_REQUESTS_VIEW,
        PERM_REQUESTS_CREATE,
        PERM_REVIEW_CENTER_ACCESS,
        PERM_REVIEW_CENTER_DECIDE,
        PERM_DM_AGENT_USE,
        PERM_ODIN_READ,
        PERM_ODIN_WRITE,
        PERM_ODIN_ADMIN,
        PERM_PROVIDERS_MANAGE,
        PERM_POLICIES_MANAGE,
    }),
    ROLE_MEMBER: frozenset({
        PERM_WORKSPACE_VIEW,
        PERM_MEMBERS_VIEW,
        PERM_CONTEXT_READ,
        PERM_CONTEXT_WRITE,
        PERM_CONTEXT_DELETE,
        PERM_TASKS_VIEW,
        PERM_TASKS_CREATE,
        PERM_TASKS_EXECUTE,
        PERM_REQUESTS_VIEW,
        PERM_REQUESTS_CREATE,
        PERM_DM_AGENT_USE,
        PERM_ODIN_READ,
        PERM_ODIN_WRITE,
    }),
    ROLE_VIEWER: frozenset({
        PERM_WORKSPACE_VIEW,
        PERM_MEMBERS_VIEW,
        PERM_CONTEXT_READ,
        PERM_TASKS_VIEW,
        PERM_DM_AGENT_USE,
        PERM_ODIN_READ,
    }),
    ROLE_NONE: frozenset(),
}

# Navigation modules authorized per workspace role
ROLE_MODULES = {
    ROLE_OWNER: [
        "Workspaces",
        "Spreadsheets",
        "Notes",
        "Tasks",
        "My Requests",
        "Review Center",
        "DM Agent",
        "Shared Files",
        "Settings",
        "Members",
    ],
    ROLE_ADMIN: [
        "Workspaces",
        "Spreadsheets",
        "Notes",
        "Tasks",
        "My Requests",
        "Review Center",
        "DM Agent",
        "Shared Files",
        "Settings",
        "Members",
    ],
    ROLE_MEMBER: [
        "Workspaces",
        "Spreadsheets",
        "Notes",
        "Tasks",
        "My Requests",
        "DM Agent",
        "Shared Files",
    ],
    ROLE_VIEWER: [
        "Workspaces",
        "Spreadsheets",
        "Notes",
        "Tasks",
        "DM Agent",
        "Shared Files",
    ],
    ROLE_NONE: [
        "Workspaces",
    ],
}


def get_user_workspace_role(user, workspace) -> str:
    """
    Determine the authoritative role of `user` in `workspace` from the database.
    Returns ROLE_NONE if unauthenticated, missing, or not an active member/owner.
    """
    if not user or not getattr(user, "is_authenticated", False) or not workspace:
        return ROLE_NONE
    if workspace.owner_id == user.id:
        return ROLE_OWNER
    membership = (
        workspace.memberships.filter(user=user, status="ACTIVE")
        .values_list("role", flat=True)
        .first()
    )
    if membership in ROLE_HIERARCHY:
        return membership
    return ROLE_NONE


def get_role_permissions(role: str, workspace=None) -> frozenset:
    """
    Return the effective permission set for a role in a workspace, respecting
    owner-configured workspace restrictions (such as allow_admin_member_management).
    """
    perms = set(ROLE_PERMISSIONS.get(role, frozenset()))
    if role == ROLE_ADMIN and workspace is not None:
        if not getattr(workspace, "allow_admin_member_management", True):
            perms.discard(PERM_MEMBERS_MANAGE)
    return frozenset(perms)


def get_role_modules(role: str, workspace=None) -> list:
    modules = list(ROLE_MODULES.get(role, ROLE_MODULES[ROLE_NONE]))
    if role == ROLE_ADMIN and workspace is not None:
        if not getattr(workspace, "allow_admin_member_management", True) and "Members" in modules:
            modules.remove("Members")
    return modules


def has_workspace_permission(user, workspace, permission: str) -> bool:
    role = get_user_workspace_role(user, workspace)
    if role == ROLE_NONE:
        return False
    return permission in get_role_permissions(role, workspace=workspace)


def has_minimum_workspace_role(user, workspace, minimum_role: str) -> bool:
    role = get_user_workspace_role(user, workspace)
    return ROLE_HIERARCHY.get(role, 0) >= ROLE_HIERARCHY.get(minimum_role, 99)


def can_manage_member_action(
    actor,
    workspace,
    action: str,
    target_user=None,
    target_current_role: Optional[str] = None,
    desired_role: Optional[str] = None,
) -> Tuple[bool, str, int]:
    """
    Server-enforced authorization check for adding, updating, or removing a workspace member.
    Returns (is_allowed, error_message, http_status_code).
    """
    actor_role = get_user_workspace_role(actor, workspace)

    if actor_role == ROLE_NONE:
        return False, "You do not have access to this workspace.", 403

    if not has_workspace_permission(actor, workspace, PERM_MEMBERS_MANAGE):
        if actor_role == ROLE_ADMIN:
            return (
                False,
                "Member management by Admins is disabled by the workspace owner.",
                403,
            )
        return False, "Only the workspace owner or authorized admins can manage workspace members.", 403

    # Owner protection — owner can never be added, modified, demoted, or removed via member endpoints
    if target_user is not None and target_user.id == workspace.owner_id:
        if action == "add":
            return False, "Workspace owner cannot be added as a member.", 400
        verb = "modify the role of" if action == "update" else "remove"
        return False, f"Cannot {verb} the workspace owner.", 400

    # Role validation for add / update
    if action in ("add", "update"):
        if not desired_role:
            return False, "Role is required.", 400
        if desired_role == ROLE_OWNER:
            return (
                False,
                "Cannot assign OWNER role through member management. Use the Transfer Ownership operation instead.",
                400,
            )
        if desired_role not in ASSIGNABLE_MEMBER_ROLES:
            return (
                False,
                f"Invalid role: '{desired_role}'. Valid roles are: {', '.join(ASSIGNABLE_MEMBER_ROLES)}.",
                400,
            )

    # Admin-specific restrictions (cannot manage OWNER or other ADMINs, cannot assign ADMIN role)
    if actor_role == ROLE_ADMIN:
        if target_current_role in (ROLE_OWNER, ROLE_ADMIN):
            return (
                False,
                "Admins cannot modify or remove the workspace owner or other Admins.",
                403,
            )
        if action in ("add", "update") and desired_role not in ADMIN_ASSIGNABLE_ROLES:
            return (
                False,
                "Admins can only assign MEMBER or VIEWER roles. Only the workspace owner can assign ADMIN.",
                403,
            )

    return True, "", 200
