from rest_framework import permissions
from workspace.permissions import Explicit401Exception
from workspace.rbac import ROLE_NONE, get_user_workspace_role


class IsWorkspaceMemberForTask(permissions.BasePermission):
    """
    Enforces that the user has active membership/ownership in the workspace associated with the task.
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            raise Explicit401Exception()
        return True

    def has_object_permission(self, request, view, obj):
        workspace = obj.workspace if hasattr(obj, 'workspace') else obj
        return get_user_workspace_role(request.user, workspace) != ROLE_NONE
