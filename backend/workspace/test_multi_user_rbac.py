import json
from unittest.mock import MagicMock
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.contrib.auth.models import User

from users.models import get_or_create_user_profile
from workspace.models import Workspace, WorkspaceMembership, WorkspaceAuditLog
from workspace.rbac import ROLE_MODULES
from task.models import Task
from task.services.read_only_tool_executor import ReadOnlyToolExecutor
from task.services.mcp.registry import MCPRegistry
from task.services.capability_registry import CapabilityRegistry


class MultiUserWorkspaceRBACTestCase(TestCase):
    """
    Comprehensive Phase 9 security & authorization test suite verifying:
      - UID-based member lookup and invitation (<= 10 chars, no fake user creation)
      - Workspace-scoped RBAC for OWNER, ADMIN, MEMBER, VIEWER
      - Ownership transfer and Admin restrictions
      - Cross-workspace isolation
      - Multi-workspace role switching
      - Odin (ReadOnlyToolExecutor, MCPRegistry, CapabilityRegistry) RBAC & workspace scoping
      - Governance audit logging
    """

    def setUp(self):
        self.client = Client()
        self.owner = User.objects.create_user(username="user_owner_01", first_name="Maya Lin")
        self.admin = User.objects.create_user(username="user_admin_02", first_name="Dev Kapoor")
        self.admin2 = User.objects.create_user(username="user_admin_03", first_name="Nora Kim")
        self.member = User.objects.create_user(username="user_member_04", first_name="Sam Ortiz")
        self.viewer = User.objects.create_user(username="user_viewer_05", first_name="Liam Chen")
        self.outsider = User.objects.create_user(username="user_outsider_06", first_name="Zoe Park")

        self.owner_uid = get_or_create_user_profile(self.owner).surge_uid
        self.admin_uid = get_or_create_user_profile(self.admin).surge_uid
        self.admin2_uid = get_or_create_user_profile(self.admin2).surge_uid
        self.member_uid = get_or_create_user_profile(self.member).surge_uid
        self.viewer_uid = get_or_create_user_profile(self.viewer).surge_uid
        self.outsider_uid = get_or_create_user_profile(self.outsider).surge_uid

        self.ws_a = Workspace.objects.create(name="Alpha Ops", owner=self.owner)
        self.ws_b = Workspace.objects.create(name="Beta Lab", owner=self.outsider)

        WorkspaceMembership.objects.create(workspace=self.ws_a, user=self.admin, role="ADMIN")
        WorkspaceMembership.objects.create(workspace=self.ws_a, user=self.admin2, role="ADMIN")
        WorkspaceMembership.objects.create(workspace=self.ws_a, user=self.member, role="MEMBER")
        WorkspaceMembership.objects.create(workspace=self.ws_a, user=self.viewer, role="VIEWER")
        # Owner of Alpha Ops is only a VIEWER in Beta Lab
        WorkspaceMembership.objects.create(workspace=self.ws_b, user=self.owner, role="VIEWER")

    # 1. Owner accessing all permitted modules & permissions
    def test_owner_receives_all_modules_and_can_manage_workspace(self):
        self.client.force_login(self.owner)
        res = self.client.get(reverse('workspace-detail', kwargs={'pk': self.ws_a.id}))
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.content)
        self.assertEqual(data['role'], 'OWNER')
        self.assertEqual(data['allowed_modules'], ROLE_MODULES['OWNER'])
        self.assertIn('workspace.transfer_ownership', data['permissions'])

        # Owner can access Review Center & Settings
        rc = self.client.get(f"{reverse('review-center-list')}?workspace_id={self.ws_a.id}")
        self.assertEqual(rc.status_code, 200)
        settings_res = self.client.patch(
            reverse('workspace-settings', kwargs={'pk': self.ws_a.id}),
            data=json.dumps({'system_prompt': 'Owner updated instructions'}),
            content_type='application/json',
        )
        self.assertEqual(settings_res.status_code, 200)

    # 2. Admin accessing administrative modules & restrictions
    def test_admin_permissions_and_restrictions(self):
        self.client.force_login(self.admin)
        res = self.client.get(reverse('workspace-detail', kwargs={'pk': self.ws_a.id}))
        data = json.loads(res.content)
        self.assertEqual(data['role'], 'ADMIN')
        self.assertEqual(data['allowed_modules'], ROLE_MODULES['ADMIN'])
        self.assertNotIn('workspace.transfer_ownership', data['permissions'])
        self.assertNotIn('workspace.rename', data['permissions'])

        # Admin can access Review Center
        rc = self.client.get(f"{reverse('review-center-list')}?workspace_id={self.ws_a.id}")
        self.assertEqual(rc.status_code, 200)

        # Admin can add outsider as MEMBER when allow_admin_member_management=True
        add_member_res = self.client.post(
            reverse('workspace-members', kwargs={'pk': self.ws_a.id}),
            data=json.dumps({'surge_uid': self.outsider_uid, 'role': 'MEMBER'}),
            content_type='application/json',
        )
        self.assertEqual(add_member_res.status_code, 201)

        # Admin CANNOT promote member to ADMIN
        promote_res = self.client.patch(
            reverse('workspace-member-detail', kwargs={'pk': self.ws_a.id, 'user_id': self.member_uid}),
            data=json.dumps({'role': 'ADMIN'}),
            content_type='application/json',
        )
        self.assertEqual(promote_res.status_code, 403)

        # Admin CANNOT modify or remove another ADMIN
        mod_admin_res = self.client.patch(
            reverse('workspace-member-detail', kwargs={'pk': self.ws_a.id, 'user_id': self.admin2_uid}),
            data=json.dumps({'role': 'VIEWER'}),
            content_type='application/json',
        )
        self.assertEqual(mod_admin_res.status_code, 403)

        del_admin_res = self.client.delete(
            reverse('workspace-member-detail', kwargs={'pk': self.ws_a.id, 'user_id': self.admin2_uid}),
        )
        self.assertEqual(del_admin_res.status_code, 403)

        # Admin CANNOT modify or transfer ownership
        transfer_res = self.client.post(
            reverse('workspace-transfer-ownership', kwargs={'pk': self.ws_a.id}),
            data=json.dumps({'target_surge_uid': self.admin_uid}),
            content_type='application/json',
        )
        self.assertEqual(transfer_res.status_code, 403)

        owner_mod = self.client.patch(
            reverse('workspace-member-detail', kwargs={'pk': self.ws_a.id, 'user_id': self.owner_uid}),
            data=json.dumps({'role': 'VIEWER'}),
            content_type='application/json',
        )
        self.assertEqual(owner_mod.status_code, 400)

        # Admin CANNOT override owner's allow_admin_member_management setting
        policy_override = self.client.patch(
            reverse('workspace-settings', kwargs={'pk': self.ws_a.id}),
            data=json.dumps({'allow_admin_member_management': False}),
            content_type='application/json',
        )
        self.assertEqual(policy_override.status_code, 403)

        # When owner disables allow_admin_member_management, Admin can no longer manage members
        self.ws_a.allow_admin_member_management = False
        self.ws_a.save()
        blocked_remove = self.client.delete(
            reverse('workspace-member-detail', kwargs={'pk': self.ws_a.id, 'user_id': self.viewer_uid}),
        )
        self.assertEqual(blocked_remove.status_code, 403)

    # 3 & 6. Member accessing collaboration modules & blocked from owner/admin operations
    def test_member_permissions_and_owner_only_blocks(self):
        self.client.force_login(self.member)
        res = self.client.get(reverse('workspace-detail', kwargs={'pk': self.ws_a.id}))
        data = json.loads(res.content)
        self.assertEqual(data['role'], 'MEMBER')
        self.assertEqual(data['allowed_modules'], ROLE_MODULES['MEMBER'])
        self.assertNotIn('Review Center', data['allowed_modules'])
        self.assertNotIn('Settings', data['allowed_modules'])
        self.assertNotIn('Members', data['allowed_modules'])

        # Member can create task & submit request & add context
        task_res = self.client.post(
            reverse('task-list'),
            data=json.dumps({'workspace': str(self.ws_a.id), 'problem_statement': 'Summarize policy'}),
            content_type='application/json',
        )
        self.assertEqual(task_res.status_code, 201)

        ctx_res = self.client.post(
            reverse('workspace-context', kwargs={'pk': self.ws_a.id}),
            data=json.dumps({'name': 'Notes', 'content': 'Project notes'}),
            content_type='application/json',
        )
        self.assertEqual(ctx_res.status_code, 201)

        # Member blocked from Review Center, Settings edit, Member add, Rename, Archive, Transfer
        self.assertEqual(
            self.client.get(f"{reverse('review-center-list')}?workspace_id={self.ws_a.id}").status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                reverse('workspace-settings', kwargs={'pk': self.ws_a.id}),
                data=json.dumps({'system_prompt': 'Hacked'}),
                content_type='application/json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse('workspace-members', kwargs={'pk': self.ws_a.id}),
                data=json.dumps({'surge_uid': self.outsider_uid, 'role': 'MEMBER'}),
                content_type='application/json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                reverse('workspace-detail', kwargs={'pk': self.ws_a.id}),
                data=json.dumps({'name': 'Renamed by member'}),
                content_type='application/json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse('workspace-archive', kwargs={'pk': self.ws_a.id})).status_code,
            403,
        )

    # 4 & 5. Viewer accessing read-only modules & blocked from all write operations
    def test_viewer_read_only_and_write_blocks(self):
        self.client.force_login(self.viewer)
        res = self.client.get(reverse('workspace-detail', kwargs={'pk': self.ws_a.id}))
        data = json.loads(res.content)
        self.assertEqual(data['role'], 'VIEWER')
        self.assertEqual(data['allowed_modules'], ROLE_MODULES['VIEWER'])
        self.assertNotIn('My Requests', data['allowed_modules'])
        self.assertNotIn('Review Center', data['allowed_modules'])
        self.assertNotIn('Settings', data['allowed_modules'])
        self.assertNotIn('Members', data['allowed_modules'])

        # Viewer can read tasks & context
        self.assertEqual(self.client.get(f"{reverse('task-list')}?workspace={self.ws_a.id}").status_code, 200)
        self.assertEqual(self.client.get(reverse('workspace-context', kwargs={'pk': self.ws_a.id})).status_code, 200)

        # Viewer blocked from creating tasks, uploading context, submitting requests, Review Center
        self.assertEqual(
            self.client.post(
                reverse('task-list'),
                data=json.dumps({'workspace': str(self.ws_a.id), 'problem_statement': 'Viewer task'}),
                content_type='application/json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse('workspace-context', kwargs={'pk': self.ws_a.id}),
                data=json.dumps({'name': 'Blocked', 'content': 'No writes'}),
                content_type='application/json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse('workspace-requests-list'),
                data=json.dumps({'workspace_id': str(self.ws_a.id), 'title': 'Blocked request'}),
                content_type='application/json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(f"{reverse('review-center-list')}?workspace_id={self.ws_a.id}").status_code,
            403,
        )

    # 8, 10, 11. UID resolution, invalid UID, duplicate membership, global user enum disabled
    @override_settings(DEBUG=True, ENABLE_DEMO_ACCOUNTS=False)
    def test_uid_resolution_validation_duplicates_and_no_enumeration(self):
        self.client.force_login(self.owner)

        # Global user directory listing is disabled in production mode
        enum_res = self.client.get(reverse('workspace-list-all-users'))
        self.assertEqual(enum_res.status_code, 403)

        # Resolve valid UID returns public identity only (no embeddings)
        resolve_res = self.client.get(f"{reverse('workspace-resolve-uid')}?uid={self.outsider_uid}")
        self.assertEqual(resolve_res.status_code, 200)
        resolve_data = json.loads(resolve_res.content)
        self.assertEqual(resolve_data['surge_uid'], self.outsider_uid)
        self.assertEqual(resolve_data['name'], 'Zoe Park')
        self.assertNotIn('embedding', resolve_data)

        # Invalid UID format -> 400
        bad_fmt = self.client.get(f"{reverse('workspace-resolve-uid')}?uid=not_a_uid_12345")
        self.assertEqual(bad_fmt.status_code, 400)

        # Nonexistent valid-format UID -> 404 (and NEVER creates fake user)
        user_count_before = User.objects.count()
        missing_res = self.client.post(
            reverse('workspace-members', kwargs={'pk': self.ws_a.id}),
            data=json.dumps({'surge_uid': 'usr_zzzz99', 'role': 'MEMBER'}),
            content_type='application/json',
        )
        self.assertEqual(missing_res.status_code, 404)
        self.assertEqual(User.objects.count(), user_count_before)

        # Assigning OWNER via add-member -> 400
        owner_role_res = self.client.post(
            reverse('workspace-members', kwargs={'pk': self.ws_a.id}),
            data=json.dumps({'surge_uid': self.outsider_uid, 'role': 'OWNER'}),
            content_type='application/json',
        )
        self.assertEqual(owner_role_res.status_code, 400)

        # Duplicate membership -> 400
        dup_res = self.client.post(
            reverse('workspace-members', kwargs={'pk': self.ws_a.id}),
            data=json.dumps({'surge_uid': self.member_uid, 'role': 'VIEWER'}),
            content_type='application/json',
        )
        self.assertEqual(dup_res.status_code, 400)

    # 12 & 13. Cross-workspace isolation & switching between workspaces with different roles
    def test_cross_workspace_isolation_and_multi_workspace_role_switching(self):
        # Outsider cannot access Alpha Ops
        self.client.force_login(self.outsider)
        self.assertEqual(
            self.client.get(reverse('workspace-detail', kwargs={'pk': self.ws_a.id})).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(reverse('workspace-members', kwargs={'pk': self.ws_a.id})).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                reverse('workspace-member-detail', kwargs={'pk': self.ws_a.id, 'user_id': self.member_uid}),
                data=json.dumps({'role': 'VIEWER'}),
                content_type='application/json',
            ).status_code,
            403,
        )

        # Owner is OWNER in ws_a, but VIEWER in ws_b
        self.client.force_login(self.owner)
        ws_a_data = json.loads(self.client.get(reverse('workspace-detail', kwargs={'pk': self.ws_a.id})).content)
        ws_b_data = json.loads(self.client.get(reverse('workspace-detail', kwargs={'pk': self.ws_b.id})).content)
        self.assertEqual(ws_a_data['role'], 'OWNER')
        self.assertEqual(ws_b_data['role'], 'VIEWER')
        self.assertIn('Review Center', ws_a_data['allowed_modules'])
        self.assertNotIn('Review Center', ws_b_data['allowed_modules'])

        # Same user can create task in ws_a (OWNER) but is 403 in ws_b (VIEWER)
        self.assertEqual(
            self.client.post(
                reverse('task-list'),
                data=json.dumps({'workspace': str(self.ws_a.id), 'problem_statement': 'Allowed in Alpha'}),
                content_type='application/json',
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                reverse('task-list'),
                data=json.dumps({'workspace': str(self.ws_b.id), 'problem_statement': 'Denied in Beta'}),
                content_type='application/json',
            ).status_code,
            403,
        )

    # Ownership transfer & audit log verification
    def test_ownership_transfer_and_audit_logging(self):
        self.client.force_login(self.owner)
        add_res = self.client.post(
            reverse('workspace-members', kwargs={'pk': self.ws_a.id}),
            data=json.dumps({'surge_uid': self.outsider_uid, 'role': 'MEMBER'}),
            content_type='application/json',
        )
        self.assertEqual(add_res.status_code, 201)

        # Update role -> logs MEMBER_ROLE_CHANGED
        upd_res = self.client.patch(
            reverse('workspace-member-detail', kwargs={'pk': self.ws_a.id, 'user_id': self.outsider_uid}),
            data=json.dumps({'role': 'ADMIN'}),
            content_type='application/json',
        )
        self.assertEqual(upd_res.status_code, 200)

        # Transfer ownership to admin -> old owner becomes ADMIN, admin becomes OWNER
        tr_res = self.client.post(
            reverse('workspace-transfer-ownership', kwargs={'pk': self.ws_a.id}),
            data=json.dumps({'target_surge_uid': self.admin_uid}),
            content_type='application/json',
        )
        self.assertEqual(tr_res.status_code, 200)
        self.ws_a.refresh_from_db()
        self.assertEqual(self.ws_a.owner_id, self.admin.id)
        self.assertTrue(
            WorkspaceMembership.objects.filter(workspace=self.ws_a, user=self.owner, role='ADMIN').exists()
        )
        self.assertFalse(
            WorkspaceMembership.objects.filter(workspace=self.ws_a, user=self.admin).exists()
        )

        # Audit log contains MEMBER_ADDED, MEMBER_ROLE_CHANGED, OWNERSHIP_TRANSFERRED
        audit_res = self.client.get(reverse('workspace-audit-logs', kwargs={'pk': self.ws_a.id}))
        self.assertEqual(audit_res.status_code, 200)
        actions = {entry['action'] for entry in json.loads(audit_res.content)}
        self.assertIn(WorkspaceAuditLog.ACTION_MEMBER_ADDED, actions)
        self.assertIn(WorkspaceAuditLog.ACTION_MEMBER_ROLE_CHANGED, actions)
        self.assertIn(WorkspaceAuditLog.ACTION_OWNERSHIP_TRANSFERRED, actions)

    # 15. Odin & MCP RBAC and Cross-Workspace Isolation
    def test_odin_read_only_executor_and_mcp_rbac_enforcement(self):
        # 1. Outsider is completely blocked from ReadOnlyToolExecutor
        outsider_exec = ReadOnlyToolExecutor(user=self.outsider, workspace=self.ws_a)
        self.assertEqual(outsider_exec.get_read_only_tools(), [])
        res = outsider_exec.execute("workspace_data.list_tasks", {})
        self.assertIn("error", res)
        self.assertIn("Permission Denied", res["error"])

        # 2. Viewer can execute read-only native tool in ws_a
        viewer_exec = ReadOnlyToolExecutor(user=self.viewer, workspace=self.ws_a)
        self.assertTrue(len(viewer_exec.get_read_only_tools()) > 0)
        list_res = viewer_exec.execute("workspace_data.list_tasks", {})
        self.assertNotIn("error", list_res)

        # 3. Cross-workspace argument manipulation blocked in ReadOnlyToolExecutor
        cross_res = viewer_exec.execute("workspace_data.list_tasks", {"workspace_id": str(self.ws_b.id)})
        self.assertIn("error", cross_res)
        self.assertIn("Cross-workspace", cross_res["error"])

        # 4. Viewer blocked from write/admin capabilities in CapabilityRegistry
        viewer_caps = CapabilityRegistry(user=self.viewer, workspace=self.ws_a, require_context=True)
        viewer_cap_names = {c["name"] for c in viewer_caps.discover_capabilities()}
        self.assertNotIn("requests.create_request", viewer_cap_names)
        self.assertNotIn("bash.execute", viewer_cap_names)
        self.assertNotIn("builtin.database.query", viewer_cap_names)
        create_res = viewer_caps.execute_tool("requests.create_request", {"request_type": "GENERAL", "title": "Nope"})
        self.assertIn("Permission Denied", create_res["error"])

        # 5. Member allowed requests.create_request, blocked from bash.execute & builtin.database.query
        member_caps = CapabilityRegistry(user=self.member, workspace=self.ws_a, require_context=True)
        member_cap_names = {c["name"] for c in member_caps.discover_capabilities()}
        self.assertIn("requests.create_request", member_cap_names)
        self.assertNotIn("bash.execute", member_cap_names)
        self.assertNotIn("builtin.database.query", member_cap_names)
        self.assertIn("Permission Denied", member_caps.execute_tool("bash.execute", {"command": "echo hi"})["error"])

        # 6. MCPRegistry blocks VIEWER from write tools, blocks cross-workspace args, blocks unauthenticated with require_context=True
        mock_client = MagicMock()
        mock_client.send_request.return_value = {"result": {"content": [{"type": "text", "text": "ok"}]}}

        viewer_mcp = MCPRegistry(user=self.viewer, workspace=self.ws_a, require_context=True)
        viewer_mcp.tools = {
            "certificate_requests.create_certificate_request": (mock_client, {"original_name": "create_certificate_request"}),
            "certificate_requests.list_certificate_requests": (mock_client, {"original_name": "list_certificate_requests"}),
        }
        viewer_write = viewer_mcp.execute_tool("certificate_requests.create_certificate_request", {}, approved=True)
        self.assertIn("Permission Denied", viewer_write["error"])

        viewer_cross = viewer_mcp.execute_tool(
            "certificate_requests.list_certificate_requests",
            {"workspace_id": str(self.ws_b.id)},
            approved=True,
        )
        self.assertIn("Cross-workspace", viewer_cross["error"])

        unauth_mcp = MCPRegistry(user=None, workspace=None, require_context=True)
        unauth_mcp.tools = {
            "certificate_requests.list_certificate_requests": (mock_client, {"original_name": "list_certificate_requests"}),
        }
        self.assertIn("Permission Denied", unauth_mcp.execute_tool("certificate_requests.list_certificate_requests", {})["error"])
