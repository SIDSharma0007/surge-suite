/**
 * Centralized Frontend RBAC Helpers.
 *
 * Mirrors backend/workspace/rbac.py and consumes authoritative `role`,
 * `permissions`, and `allowed_modules` returned by the server for the active workspace.
 * Frontend checks control navigation/UI visibility only; backend enforces all rules independently.
 */

export const ROLES = {
  OWNER: 'OWNER',
  ADMIN: 'ADMIN',
  MEMBER: 'MEMBER',
  VIEWER: 'VIEWER',
  NONE: 'NONE',
};

export const ROLE_MODULES = {
  OWNER: [
    'Workspaces',
    'Spreadsheets',
    'Notes',
    'Tasks',
    'My Requests',
    'Review Center',
    'DM Agent',
    'Shared Files',
    'Settings',
    'Members',
  ],
  ADMIN: [
    'Workspaces',
    'Spreadsheets',
    'Notes',
    'Tasks',
    'My Requests',
    'Review Center',
    'DM Agent',
    'Shared Files',
    'Settings',
    'Members',
  ],
  MEMBER: [
    'Workspaces',
    'Spreadsheets',
    'Notes',
    'Tasks',
    'My Requests',
    'DM Agent',
    'Shared Files',
  ],
  VIEWER: [
    'Workspaces',
    'Spreadsheets',
    'Notes',
    'Tasks',
    'DM Agent',
    'Shared Files',
  ],
  NONE: ['Workspaces'],
};

export const ROLE_PERMISSIONS = {
  OWNER: [
    'workspace.view',
    'workspace.rename',
    'workspace.archive',
    'workspace.transfer_ownership',
    'workspace.settings.view',
    'workspace.settings.edit',
    'workspace.members.view',
    'workspace.members.manage',
    'workspace.members.manage_admins',
    'workspace.audit.view',
    'workspace.skills.manage',
    'workspace.context.read',
    'workspace.context.write',
    'workspace.context.delete',
    'tasks.view',
    'tasks.create',
    'tasks.execute',
    'requests.view',
    'requests.create',
    'review_center.access',
    'review_center.decide',
    'dm_agent.use',
    'odin.read',
    'odin.write',
    'odin.admin',
    'providers.manage',
    'policies.manage',
  ],
  ADMIN: [
    'workspace.view',
    'workspace.settings.view',
    'workspace.settings.edit',
    'workspace.members.view',
    'workspace.members.manage',
    'workspace.audit.view',
    'workspace.skills.manage',
    'workspace.context.read',
    'workspace.context.write',
    'workspace.context.delete',
    'tasks.view',
    'tasks.create',
    'tasks.execute',
    'requests.view',
    'requests.create',
    'review_center.access',
    'review_center.decide',
    'dm_agent.use',
    'odin.read',
    'odin.write',
    'odin.admin',
    'providers.manage',
    'policies.manage',
  ],
  MEMBER: [
    'workspace.view',
    'workspace.members.view',
    'workspace.context.read',
    'workspace.context.write',
    'workspace.context.delete',
    'tasks.view',
    'tasks.create',
    'tasks.execute',
    'requests.view',
    'requests.create',
    'dm_agent.use',
    'odin.read',
    'odin.write',
  ],
  VIEWER: [
    'workspace.view',
    'workspace.members.view',
    'workspace.context.read',
    'tasks.view',
    'dm_agent.use',
    'odin.read',
  ],
  NONE: [],
};

export function getEffectiveRole(workspace) {
  if (!workspace || !workspace.role) return ROLES.NONE;
  return String(workspace.role).toUpperCase();
}

export function getAllowedModules(workspace) {
  if (!workspace) return ['Workspaces'];
  if (Array.isArray(workspace.allowed_modules) && workspace.allowed_modules.length > 0) {
    return workspace.allowed_modules;
  }
  const role = getEffectiveRole(workspace);
  const base = [...(ROLE_MODULES[role] || ROLE_MODULES.NONE)];
  if (role === ROLES.ADMIN && workspace.allow_admin_member_management === false) {
    return base.filter((m) => m !== 'Members');
  }
  return base;
}

export function isModuleAllowed(workspace, moduleName) {
  if (moduleName === 'Workspaces') return true;
  return getAllowedModules(workspace).includes(moduleName);
}

export function hasWorkspacePermission(workspace, permission) {
  if (!workspace) return false;
  if (Array.isArray(workspace.permissions)) {
    return workspace.permissions.includes(permission);
  }
  const role = getEffectiveRole(workspace);
  const perms = ROLE_PERMISSIONS[role] || [];
  if (
    role === ROLES.ADMIN &&
    permission === 'workspace.members.manage' &&
    workspace.allow_admin_member_management === false
  ) {
    return false;
  }
  return perms.includes(permission);
}

export function isDemoAccountsEnabled() {
  return import.meta.env.VITE_ENABLE_DEMO_ACCOUNTS === 'true';
}
