import assert from 'node:assert/strict';
import {
  ROLES,
  getEffectiveRole,
  getAllowedModules,
  isModuleAllowed,
  hasWorkspacePermission,
} from './rbac.js';

// 1. OWNER sees all modules & permissions
const ownerWs = { id: 'ws-1', role: 'OWNER', allow_admin_member_management: true };
assert.equal(getEffectiveRole(ownerWs), ROLES.OWNER);
assert.equal(isModuleAllowed(ownerWs, 'Review Center'), true);
assert.equal(isModuleAllowed(ownerWs, 'Settings'), true);
assert.equal(isModuleAllowed(ownerWs, 'Members'), true);
assert.equal(hasWorkspacePermission(ownerWs, 'workspace.transfer_ownership'), true);
assert.equal(hasWorkspacePermission(ownerWs, 'workspace.members.manage_admins'), true);

// 2. ADMIN sees admin modules, hides owner-only controls, respects owner restriction
const adminWs = { id: 'ws-1', role: 'ADMIN', allow_admin_member_management: true };
assert.equal(isModuleAllowed(adminWs, 'Review Center'), true);
assert.equal(isModuleAllowed(adminWs, 'Settings'), true);
assert.equal(isModuleAllowed(adminWs, 'Members'), true);
assert.equal(hasWorkspacePermission(adminWs, 'workspace.transfer_ownership'), false);
assert.equal(hasWorkspacePermission(adminWs, 'workspace.members.manage'), true);

const restrictedAdminWs = { id: 'ws-1', role: 'ADMIN', allow_admin_member_management: false };
assert.equal(isModuleAllowed(restrictedAdminWs, 'Members'), false);
assert.equal(hasWorkspacePermission(restrictedAdminWs, 'workspace.members.manage'), false);

// 3. MEMBER sees collaboration modules, blocked from Review Center / Settings / Members
const memberWs = { id: 'ws-1', role: 'MEMBER' };
assert.equal(isModuleAllowed(memberWs, 'Tasks'), true);
assert.equal(isModuleAllowed(memberWs, 'My Requests'), true);
assert.equal(isModuleAllowed(memberWs, 'Review Center'), false);
assert.equal(isModuleAllowed(memberWs, 'Settings'), false);
assert.equal(isModuleAllowed(memberWs, 'Members'), false);
assert.equal(hasWorkspacePermission(memberWs, 'tasks.create'), true);
assert.equal(hasWorkspacePermission(memberWs, 'workspace.members.manage'), false);

// 4. VIEWER sees strictly read-only modules & cannot create tasks or submit requests
const viewerWs = { id: 'ws-1', role: 'VIEWER' };
assert.deepEqual(getAllowedModules(viewerWs), [
  'Workspaces',
  'Spreadsheets',
  'Notes',
  'Tasks',
  'DM Agent',
  'Shared Files',
]);
assert.equal(isModuleAllowed(viewerWs, 'My Requests'), false);
assert.equal(isModuleAllowed(viewerWs, 'Review Center'), false);
assert.equal(isModuleAllowed(viewerWs, 'Settings'), false);
assert.equal(isModuleAllowed(viewerWs, 'Members'), false);
assert.equal(hasWorkspacePermission(viewerWs, 'tasks.create'), false);
assert.equal(hasWorkspacePermission(viewerWs, 'workspace.context.write'), false);

// 5. Server-provided allowed_modules & permissions take precedence
const serverDrivenWs = {
  id: 'ws-2',
  role: 'VIEWER',
  allowed_modules: ['Workspaces', 'Notes', 'DM Agent'],
  permissions: ['workspace.view', 'dm_agent.use'],
};
assert.deepEqual(getAllowedModules(serverDrivenWs), ['Workspaces', 'Notes', 'DM Agent']);
assert.equal(isModuleAllowed(serverDrivenWs, 'Tasks'), false);
assert.equal(hasWorkspacePermission(serverDrivenWs, 'dm_agent.use'), true);

console.log('All frontend RBAC assertions passed!');
