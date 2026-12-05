from rest_framework import serializers
from django.contrib.auth.models import User
from users.models import get_or_create_user_profile
from .models import (
    Workspace,
    WorkspaceMembership,
    WorkspaceSkill,
    WorkspaceContextItem,
    WorkspaceAuditLog,
)
from .rbac import (
    ROLE_NONE,
    get_user_workspace_role,
    get_role_permissions,
    get_role_modules,
)


class UserSerializer(serializers.ModelSerializer):
    surge_uid = serializers.SerializerMethodField()
    name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'username', 'first_name', 'name', 'surge_uid']

    def get_surge_uid(self, obj):
        if not obj:
            return None
        return get_or_create_user_profile(obj).surge_uid

    def get_name(self, obj):
        if not obj:
            return ''
        full_name = f"{obj.first_name} {obj.last_name}".strip()
        return full_name or obj.username


class WorkspaceSkillSerializer(serializers.ModelSerializer):
    class Meta:
        model = WorkspaceSkill
        fields = ['id', 'workspace', 'name', 'description', 'content', 'created_at', 'updated_at']
        read_only_fields = ['id', 'workspace', 'created_at', 'updated_at']

    def validate_name(self, value):
        clean_name = value.strip()
        if not clean_name.lower().endswith('.md'):
            raise serializers.ValidationError("Skill file name must end with '.md' extension.")
        return clean_name

    def validate_content(self, value):
        if not value or not value.strip():
            raise serializers.ValidationError("Skill markdown content cannot be empty.")
        return value


class WorkspaceContextItemSerializer(serializers.ModelSerializer):
    creator = UserSerializer(read_only=True)
    creator_role = serializers.SerializerMethodField()

    class Meta:
        model = WorkspaceContextItem
        fields = [
            'id', 'workspace', 'creator', 'creator_role', 'name', 'context_type', 'source_type',
            'raw_file', 'original_filename', 'mime_type', 'content_hash', 'file_size',
            'normalized_content', 'is_active', 'is_archived', 'metadata',
            'verification_metadata', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'workspace', 'creator', 'creator_role', 'original_filename', 'mime_type',
            'content_hash', 'file_size', 'created_at', 'updated_at'
        ]

    def get_creator_role(self, obj):
        if not obj.creator:
            return None
        if obj.workspace.owner_id == obj.creator_id:
            return 'OWNER'
        membership = obj.workspace.memberships.filter(user=obj.creator).first()
        return membership.role if membership else 'MEMBER'


class WorkspaceSerializer(serializers.ModelSerializer):
    owner = UserSerializer(read_only=True)
    role = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()
    allowed_modules = serializers.SerializerMethodField()
    skills_count = serializers.SerializerMethodField()
    context_count = serializers.SerializerMethodField()
    member_count = serializers.SerializerMethodField()

    class Meta:
        model = Workspace
        fields = [
            'id', 'name', 'owner', 'role', 'permissions', 'allowed_modules',
            'is_archived', 'system_prompt',
            'created_at', 'updated_at', 'archived_at', 'scheduled_deletion_at',
            'ai_provider', 'ai_model', 'skills_count', 'context_count', 'member_count',
            'context_window_limit', 'institutional_knowledge_enabled',
            'policy_engine_enabled', 'workflow_execution_enabled',
            'allow_admin_member_management',
        ]
        read_only_fields = [
            'id', 'owner', 'role', 'permissions', 'allowed_modules', 'is_archived',
            'created_at', 'updated_at', 'archived_at', 'scheduled_deletion_at',
            'skills_count', 'context_count', 'member_count',
        ]

    def get_role(self, obj):
        request = self.context.get('request')
        if request and request.user:
            role = get_user_workspace_role(request.user, obj)
            return role if role != ROLE_NONE else None
        return None

    def get_permissions(self, obj):
        role = self.get_role(obj)
        if not role:
            return []
        return sorted(get_role_permissions(role, workspace=obj))

    def get_allowed_modules(self, obj):
        role = self.get_role(obj)
        if not role:
            return []
        return get_role_modules(role, workspace=obj)

    def get_skills_count(self, obj):
        return obj.skills.count()

    def get_context_count(self, obj):
        return obj.context_items.filter(is_active=True, is_archived=False).count()

    def get_member_count(self, obj):
        return obj.memberships.filter(status=WorkspaceMembership.STATUS_ACTIVE).count() + 1


class WorkspaceMembershipSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    user_id = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), source='user', write_only=True, required=False
    )
    surge_uid = serializers.CharField(write_only=True, required=False, allow_blank=False)
    role = serializers.ChoiceField(
        choices=WorkspaceMembership.ROLE_CHOICES,
        default=WorkspaceMembership.ROLE_MEMBER,
        required=False
    )
    joined_at = serializers.DateTimeField(source='created_at', read_only=True)

    class Meta:
        model = WorkspaceMembership
        fields = ['id', 'user', 'user_id', 'surge_uid', 'role', 'status', 'created_at', 'joined_at']
        read_only_fields = ['id', 'status', 'created_at', 'joined_at']


class WorkspaceAuditLogSerializer(serializers.ModelSerializer):
    actor = UserSerializer(read_only=True)
    target_user = UserSerializer(read_only=True)

    class Meta:
        model = WorkspaceAuditLog
        fields = ['id', 'action', 'actor', 'target_user', 'details', 'created_at']
        read_only_fields = fields
