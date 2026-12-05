import json
from .client import MCPClient
from .config import MCP_SERVER_CONFIGS
from workspace.rbac import (
    ROLE_HIERARCHY,
    ROLE_NONE,
    ROLE_VIEWER,
    get_user_workspace_role,
)

TOOL_MINIMUM_ROLES = {
    # Administrative & Highly Sensitive Tools -> ADMIN or OWNER
    "maintenance_tickets.close_maintenance_ticket": "ADMIN",
    "grievance_escalation.escalate_grievance": "ADMIN",
    "filesystem.write_file": "ADMIN",
    "builtin.database.query": "ADMIN",
    "bash.execute": "ADMIN",

    # Mutating / Creation Tools -> MEMBER or higher (blocks VIEWER)
    "certificate_requests.create_certificate_request": "MEMBER",
    "certificate_requests.cancel_certificate_request": "MEMBER",
    "grievance_escalation.create_grievance": "MEMBER",
    "grievance_escalation.update_grievance": "MEMBER",
    "maintenance_tickets.create_maintenance_ticket": "MEMBER",
    "maintenance_tickets.update_maintenance_ticket": "MEMBER",
    "laboratory_bookings.create_lab_booking": "MEMBER",
    "laboratory_bookings.cancel_lab_booking": "MEMBER",

    # Read-Only Inspection Tools -> Open to all members including VIEWER
    "certificate_requests.list_certificate_requests": "VIEWER",
    "certificate_requests.get_certificate_request": "VIEWER",
    "certificate_requests.get_certificate_status": "VIEWER",
    "grievance_escalation.list_grievances": "VIEWER",
    "grievance_escalation.get_grievance": "VIEWER",
    "maintenance_tickets.list_maintenance_tickets": "VIEWER",
    "maintenance_tickets.get_maintenance_ticket": "VIEWER",
    "maintenance_tickets.get_ticket_status": "VIEWER",
    "laboratory_bookings.list_laboratories": "VIEWER",
    "laboratory_bookings.get_lab_availability": "VIEWER",
    "laboratory_bookings.get_lab_booking": "VIEWER",
    "laboratory_bookings.list_user_bookings": "VIEWER",
    "filesystem.read_file": "VIEWER",
    "filesystem.list_directory": "VIEWER",
    "search.search_web": "VIEWER",
    "search.search_documents": "VIEWER",
}

TOOL_ACCESS_LEVELS = {
    # Read-Only Inspection Tools -> READ
    "certificate_requests.list_certificate_requests": "READ",
    "certificate_requests.get_certificate_request": "READ",
    "certificate_requests.get_certificate_status": "READ",
    "grievance_escalation.list_grievances": "READ",
    "grievance_escalation.get_grievance": "READ",
    "grievance_escalation.get_grievance_status": "READ",
    "maintenance_tickets.list_maintenance_tickets": "READ",
    "maintenance_tickets.get_maintenance_ticket": "READ",
    "maintenance_tickets.get_ticket_status": "READ",
    "laboratory_bookings.list_laboratories": "READ",
    "laboratory_bookings.get_lab_availability": "READ",
    "laboratory_bookings.get_lab_booking": "READ",
    "laboratory_bookings.list_user_bookings": "READ",
    "filesystem.read_file": "READ",
    "filesystem.list_directory": "READ",
    "search.search_web": "READ",
    "search.search_documents": "READ",

    # Mutating / Creation Tools -> WRITE
    "certificate_requests.create_certificate_request": "WRITE",
    "certificate_requests.cancel_certificate_request": "WRITE",
    "grievance_escalation.create_grievance": "WRITE",
    "grievance_escalation.update_grievance": "WRITE",
    "grievance_escalation.escalate_grievance": "REQUIRES_APPROVAL",
    "maintenance_tickets.create_maintenance_ticket": "WRITE",
    "maintenance_tickets.update_maintenance_ticket": "WRITE",
    "maintenance_tickets.close_maintenance_ticket": "WRITE",
    "laboratory_bookings.create_lab_booking": "WRITE",
    "laboratory_bookings.cancel_lab_booking": "WRITE",
    "filesystem.write_file": "WRITE",
    "builtin.database.query": "READ",
    "bash.execute": "REQUIRES_APPROVAL",
}

def get_tool_access_level(tool_name: str) -> str:
    if tool_name in TOOL_ACCESS_LEVELS:
        return TOOL_ACCESS_LEVELS[tool_name]
    base_name = tool_name.split(".")[-1]
    if any(base_name.startswith(verb) for verb in ["list_", "get_", "check_", "read_", "search_"]):
        return "READ"
    if any(base_name.startswith(verb) for verb in ["delete_", "destroy_", "drop_", "purge_"]):
        return "DESTRUCTIVE"
    if any(base_name.startswith(verb) for verb in ["escalate_", "approve_"]):
        return "REQUIRES_APPROVAL"
    return "WRITE"

class MCPRegistry:
    def __init__(self, user=None, workspace=None, require_context: bool = False):
        self.user = user
        self.workspace = workspace
        self.require_context = require_context
        self.clients = {}
        self.tools = {} # Maps prefixed_name -> (client, tool_info)

    def _resolve_user_role(self, user=None, workspace=None) -> str:
        u = user or self.user
        w = workspace or self.workspace
        if not self.require_context and not u and not w:
            return "ADMIN"
        if not u or not w:
            return ROLE_NONE
        if getattr(w, "is_archived", False):
            return ROLE_NONE
        return get_user_workspace_role(u, w)

    def _get_min_required_role(self, prefixed_name: str) -> str:
        min_required_role = TOOL_MINIMUM_ROLES.get(prefixed_name)
        if min_required_role:
            return min_required_role
        base_tool_name = prefixed_name.split(".")[-1]
        if any(base_tool_name.startswith(verb) for verb in ["close_", "escalate_", "delete_", "destroy_", "drop_", "write_"]):
            return "ADMIN"
        if any(base_tool_name.startswith(verb) for verb in ["create_", "update_", "add_", "cancel_", "book_"]):
            return "MEMBER"
        return "VIEWER"

    def _validate_workspace_scope(self, arguments: dict) -> tuple[bool, str]:
        if not isinstance(arguments, dict) or not self.workspace:
            return True, ""
        active_ws_id = str(self.workspace.id)
        for key in ("workspace_id", "workspace"):
            if key in arguments and arguments[key] is not None and str(arguments[key]).strip():
                if str(arguments[key]).strip() != active_ws_id:
                    return False, "Permission Denied: Cross-workspace tool execution is prohibited."
        return True, ""

    def initialize_servers(self, server_names=None, user=None):
        import os
        resolved_user = user or self.user
        resolved_workspace = self.workspace

        # Build base environment
        base_env = {}
        if resolved_user:
            base_env["SURGE_USER_ID"] = str(resolved_user.id)
            try:
                from users.models import get_or_create_user_profile
                base_env["SURGE_UID"] = get_or_create_user_profile(resolved_user).surge_uid
            except Exception:
                pass
        if resolved_workspace:
            base_env["SURGE_WORKSPACE_ID"] = str(resolved_workspace.id)

        user_role = self._resolve_user_role(resolved_user, resolved_workspace)
        base_env["SURGE_USER_ROLE"] = user_role

        import sys
        backend_path = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        base_env["DJANGO_SETTINGS_MODULE"] = "config.settings"
        base_env["PYTHONPATH"] = backend_path

        # 1. Initialize built-in servers
        for cfg in MCP_SERVER_CONFIGS:
            name = cfg["name"]
            if server_names is not None and name not in server_names:
                continue
            command = cfg["command"]
            try:
                # Merge custom environment
                env_copy = base_env.copy()
                client = MCPClient(name, command, env_copy)
                client.start()
                
                # Perform initialize handshake
                init_res = client.send_request("initialize", {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "SurgeSuiteClient", "version": "1.0"}
                })
                
                if "error" in init_res:
                    print(f"Error initializing MCP server '{name}': {init_res['error']}")
                    client.stop()
                    continue

                # Send notifications/initialized notification
                if client.process and client.process.stdin:
                    client.process.stdin.write(json.dumps({
                        "jsonrpc": "2.0",
                        "method": "notifications/initialized"
                    }) + "\n")
                    client.process.stdin.flush()

                self.clients[name] = client
            except Exception as e:
                print(f"Failed to startup MCP server '{name}': {str(e)}")

        # 2. Initialize custom enabled servers
        if resolved_user:
            from task.models import UserMCPServer
            custom_servers = UserMCPServer.objects.filter(user=resolved_user, is_enabled=True)
            for srv in custom_servers:
                name = srv.name
                if server_names is not None and name not in server_names:
                    continue
                if name in self.clients:
                    continue
                command = srv.configuration.get("command", [])
                args = srv.configuration.get("args", [])
                full_command = command + (args or [])
                env = srv.configuration.get("env", {})
                try:
                    env_copy = base_env.copy()
                    env_copy.update(env)
                    client = MCPClient(name, full_command, env_copy)
                    client.start()
                    
                    init_res = client.send_request("initialize", {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "SurgeSuiteClient", "version": "1.0"}
                    })
                    
                    if "error" in init_res:
                        print(f"Error initializing custom MCP server '{name}': {init_res['error']}")
                        client.stop()
                        continue
                        
                    if client.process and client.process.stdin:
                        client.process.stdin.write(json.dumps({
                            "jsonrpc": "2.0",
                            "method": "notifications/initialized"
                        }) + "\n")
                        client.process.stdin.flush()
                        
                    self.clients[name] = client
                except Exception as e:
                    print(f"Failed to startup custom MCP server '{name}': {str(e)}")

    def discover_tools(self) -> list:
        user_role = self._resolve_user_role(self.user, self.workspace)
        user_level = ROLE_HIERARCHY.get(user_role, 0)
        if (self.require_context or self.user is not None or self.workspace is not None) and user_level == 0:
            return []

        discovered = []
        for name, client in self.clients.items():
            try:
                res = client.send_request("tools/list")
                if "error" in res:
                    print(f"Error getting tools for MCP server '{name}': {res['error']}")
                    continue
                
                result_payload = res.get("result", {})
                tools_list = result_payload.get("tools", [])
                for t in tools_list:
                    prefixed_name = f"{name}.{t['name']}"
                    access_level = get_tool_access_level(prefixed_name)
                    tool_info = {
                        "name": prefixed_name,
                        "server": name,
                        "description": t.get("description", ""),
                        "input_schema": t.get("inputSchema", {}),
                        "type": "mcp",
                        "access": access_level,
                        "original_name": t["name"]
                    }
                    self.tools[prefixed_name] = (client, tool_info)

                    # Only advertise tools authorized for the user's workspace role
                    min_role = self._get_min_required_role(prefixed_name)
                    required_level = ROLE_HIERARCHY.get(min_role, 2)
                    if user_role == ROLE_VIEWER and access_level != "READ":
                        continue
                    if user_level < required_level:
                        continue
                    discovered.append(tool_info)
            except Exception as e:
                print(f"Error discovering tools for MCP server '{name}': {str(e)}")
        return discovered

    def execute_tool(self, prefixed_name: str, arguments: dict, approved: bool = False) -> dict:
        if prefixed_name not in self.tools:
            return {"error": f"Tool '{prefixed_name}' not found in MCP registry."}

        # 0. Cross-workspace argument isolation
        scope_ok, scope_err = self._validate_workspace_scope(arguments or {})
        if not scope_ok:
            return {"error": scope_err}

        # 1. Check Role-Based Access Control (RBAC)
        user_role = self._resolve_user_role(self.user, self.workspace)
        access_level = get_tool_access_level(prefixed_name)
        min_required_role = self._get_min_required_role(prefixed_name)

        user_level = ROLE_HIERARCHY.get(user_role, 0)
        required_level = ROLE_HIERARCHY.get(min_required_role, 2)

        if user_role == ROLE_VIEWER and access_level != "READ":
            return {
                "error": f"Permission Denied: Read-only VIEWER role cannot execute state-changing tool '{prefixed_name}'."
            }

        if user_level < required_level:
            return {
                "error": f"Permission Denied: Users with role '{user_role}' are not authorized to execute '{prefixed_name}'. This action requires '{min_required_role}' or higher privilege."
            }

        # 2. Check for missing parameters
        from task.services.uncertainty_detector import UncertaintyDetector
        missing = UncertaintyDetector.check_missing_info(prefixed_name, arguments)
        if missing:
            return {"error": f"Missing required parameters: {', '.join(missing)}. Please ask the user to clarify."}

        # 3. Check Policy Engine
        policy_effect = None
        if self.user and self.workspace:
            from task.services.policy_engine import PolicyEngine
            policy_effect = PolicyEngine.evaluate(
                workspace=self.workspace,
                user=self.user,
                action_type=prefixed_name,
                resource_data=arguments
            )
            if policy_effect == "DENY":
                return {"error": f"Denied by institutional policy: Action '{prefixed_name}' is not allowed."}
            elif policy_effect == "ESCALATE":
                return {"error": f"Escalated: Action '{prefixed_name}' was escalated by policy engine due to conflicts or safety rules."}
            elif policy_effect == "REQUIRES_APPROVAL":
                if not approved:
                    from task.services.capability_registry import ApprovalRequiredException
                    cmd_str = f"mcp:{prefixed_name}({json.dumps(arguments)})"
                    reason = f"Execution of the MCP tool '{prefixed_name}' requires human authorization based on institutional policies."
                    raise ApprovalRequiredException(command=cmd_str, reason=reason, risk="HIGH")

        # 4. Default approval enforcement for mutating institutional tools if not explicitly approved
        if not approved and policy_effect != "ALLOW":
            tools_requiring_approval = {
                "certificate_requests.create_certificate_request",
                "certificate_requests.cancel_certificate_request",
                "maintenance_tickets.create_maintenance_ticket",
                "maintenance_tickets.update_maintenance_ticket",
                "maintenance_tickets.close_maintenance_ticket",
                "laboratory_bookings.create_lab_booking",
                "laboratory_bookings.cancel_lab_booking",
                "grievance_escalation.create_grievance",
                "grievance_escalation.update_grievance",
                "grievance_escalation.escalate_grievance",
            }
            if prefixed_name in tools_requiring_approval:
                from task.services.capability_registry import ApprovalRequiredException
                cmd_str = f"mcp:{prefixed_name}({json.dumps(arguments)})"
                reason = f"Execution of the MCP tool '{prefixed_name}' requires human authorization."
                raise ApprovalRequiredException(command=cmd_str, reason=reason, risk="HIGH")

        client, tool_info = self.tools[prefixed_name]
        try:
            res = client.send_request("tools/call", {
                "name": tool_info["original_name"],
                "arguments": arguments
            })
            
            if "error" in res:
                return {"error": res["error"]}

            result_payload = res.get("result", {})
            if result_payload.get("isError"):
                content_list = result_payload.get("content", [])
                error_msg = content_list[0].get("text") if content_list else "Unknown MCP server execution error."
                return {"error": error_msg}

            content_list = result_payload.get("content", [])
            if content_list and content_list[0].get("type") == "text":
                return {"result": content_list[0].get("text")}
            
            return {"error": "Invalid response payload format from MCP server."}
        except Exception as e:
            return {"error": f"Exception executing MCP tool: {str(e)}"}

    def shutdown(self):
        for name, client in self.clients.items():
            try:
                client.stop()
            except Exception as e:
                print(f"Error stopping client '{name}': {str(e)}")
        self.clients.clear()
        self.tools.clear()
class_name = "MCPRegistry"


def get_all_configs(user=None):
    """
    Returns all MCP configurations, including both built-ins and custom user-configured servers
    (both enabled and disabled).
    """
    configs = []
    
    # 1. Add built-ins
    for cfg in MCP_SERVER_CONFIGS:
        configs.append({
            "name": cfg["name"],
            "command": cfg["command"],
            "env": {},
            "is_custom": False,
            "is_enabled": True,
            "tools": cfg.get("tools", [])
        })
        
    # 2. Add user's custom servers
    if user:
        from task.models import UserMCPServer
        custom_servers = UserMCPServer.objects.filter(user=user)
        for srv in custom_servers:
            configs.append({
                "name": srv.name,
                "command": srv.configuration.get("command", []),
                "env": srv.configuration.get("env", {}),
                "is_custom": True,
                "is_enabled": srv.is_enabled,
                "tools": srv.tools_metadata or []
            })
            
    return configs
