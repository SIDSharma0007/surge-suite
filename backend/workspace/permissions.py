from rest_framework import permissions, exceptions, status
from .rbac import (
    ROLE_OWNER,
    ROLE_ADMIN,
    ROLE_MEMBER,
    ROLE_VIEWER,
    ROLE_NONE,
    get_user_workspace_role,
    has_minimum_workspace_role,
)


class Explicit401Exception(exceptions.APIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = 'Authentication credentials were not provided.'
    default_code = 'not_authenticated'


class IsAuthenticatedOr401(permissions.BasePermission):
    """
    Enforces HTTP 401 Unauthorized for unauthenticated requests.
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            raise Explicit401Exception()
        return True


class IsWorkspaceOwner(permissions.BasePermission):
    """
    Permission checking that request.user is the OWNER of the workspace.
    """
    def has_object_permission(self, request, view, obj):
        return get_user_workspace_role(request.user, obj) == ROLE_OWNER


class IsWorkspaceMember(permissions.BasePermission):
    """
    Permission checking that request.user has an active membership (or ownership) in the workspace.
    """
    def has_object_permission(self, request, view, obj):
        return get_user_workspace_role(request.user, obj) != ROLE_NONE


class IsWorkspaceAdminOrOwner(permissions.BasePermission):
    """
    Permission checking that request.user is an ADMIN or OWNER of the workspace.
    """
    def has_object_permission(self, request, view, obj):
        return has_minimum_workspace_role(request.user, obj, ROLE_ADMIN)


class IsWorkspaceWriter(permissions.BasePermission):
    """
    Permission checking that request.user is an OWNER, ADMIN, or MEMBER (not VIEWER).
    """
    def has_object_permission(self, request, view, obj):
        return has_minimum_workspace_role(request.user, obj, ROLE_MEMBER)
