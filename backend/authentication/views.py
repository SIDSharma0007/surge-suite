from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status

from .utils import decode_base64_image
from .serializers import (
    RegisterRequestSerializer,
    VerifyRequestSerializer,
    AuthSuccessResponseSerializer,
    AuthFailureResponseSerializer,
    RegisterResponseSerializer,
    StatusResponseSerializer
)
from .services.auth_service import register_face_from_image, verify_face_from_image
from .services.registration import load_all_faces

DEMO_USERNAMES = ('admin_demo', 'member_demo', 'viewer_demo')
PRIMARY_OWNER_SESSION_KEY = 'primary_owner_user_id'


def _serialize_session_user(user):
    if not user:
        return None
    from users.models import get_or_create_user_profile
    profile = get_or_create_user_profile(user)
    return {
        "user_id": user.username,
        "surge_uid": profile.surge_uid,
        "name": user.first_name or user.username,
    }


def _resolve_primary_owner(request):
    """
    Resolve the primary workspace owner for the current session without any
    hardcoded user identities.
    Priority:
      1. Currently authenticated non-demo user.
      2. Primary owner user stored in the active Django session (preserved
         across demo-account switches).
      3. Owner of a workspace the current demo user belongs to.
      4. Owner of an active non-archived workspace (non-demo owner).
      5. Earliest non-demo user as a last-resort fallback.
    """
    from django.contrib.auth.models import User
    from workspace.models import Workspace

    if request.user.is_authenticated and request.user.username.lower() not in DEMO_USERNAMES:
        return request.user

    session_owner_id = request.session.get(PRIMARY_OWNER_SESSION_KEY)
    if session_owner_id:
        session_owner = User.objects.filter(username=session_owner_id).first()
        if session_owner and session_owner.username.lower() not in DEMO_USERNAMES:
            return session_owner

    if request.user.is_authenticated:
        member_ws = (
            Workspace.objects.filter(memberships__user=request.user, is_archived=False)
            .exclude(owner__username__in=DEMO_USERNAMES)
            .select_related('owner')
            .order_by('id')
            .first()
        )
        if member_ws and member_ws.owner:
            return member_ws.owner

    active_ws = (
        Workspace.objects.filter(is_archived=False)
        .exclude(owner__username__in=DEMO_USERNAMES)
        .select_related('owner')
        .order_by('id')
        .first()
    )
    if active_ws and active_ws.owner:
        return active_ws.owner

    return User.objects.exclude(username__in=[*DEMO_USERNAMES, 'test_user']).order_by('id').first()


@api_view(['POST'])
def register_face_api(request):
    """
    POST /api/v1/auth/register/
    """
    serializer = RegisterRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        
    data = serializer.validated_data
    img = decode_base64_image(data['image'])
    
    if img is None:
        return Response({"error": "Invalid base64 image data."}, status=status.HTTP_400_BAD_REQUEST)
        
    # Generate unique stable UUID for username
    import uuid
    from django.contrib.auth.models import User
    from django.db import transaction
    from workspace.models import Workspace
    user_id = data.get('user_id') or f"user_{uuid.uuid4().hex}"
    
    # Create Django User + UserProfile (Surge UID) + Default Workspace atomically
    from users.models import get_or_create_user_profile
    from users.services.mongo_sync import mongo_store
    try:
        with transaction.atomic():
            django_user = User.objects.create(
                username=user_id,
                first_name=data['name']
            )
            profile = get_or_create_user_profile(django_user, biometric_ref=user_id)
            default_workspace = Workspace.objects.create(
                name=f"{django_user.first_name}'s Workspace" if django_user.first_name else "Personal Workspace",
                owner=django_user
            )
    except Exception as e:
        return Response({"error": f"Failed to create canonical user and workspace: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        
    # Persist in biometric database (embeddings stay isolated in registered_faces)
    extra_meta = dict(data.get('extra_metadata') or {})
    extra_meta['surge_uid'] = profile.surge_uid
    try:
        record, error_msg = register_face_from_image(
            name=data['name'],
            img=img,
            user_id=user_id,
            device_id=data.get('device_id'),
            extra_metadata=extra_meta
        )
        if error_msg:
            # Rollback newly-created Django User (cascades to Profile & Workspace)
            django_user.delete()
            return Response({"error": error_msg}, status=status.HTTP_400_BAD_REQUEST)
    except Exception as e:
        # Rollback newly-created Django User (cascades to Profile & Workspace)
        django_user.delete()
        return Response({"error": f"Biometric registration failed: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    # Sync public identity and workspace records to MongoDB (never includes embeddings)
    mongo_store.sync_user(django_user, profile)
    mongo_store.sync_workspace(default_workspace)

    record_payload = dict(record)
    record_payload['surge_uid'] = profile.surge_uid
    response_serializer = RegisterResponseSerializer(record_payload)
    return Response(response_serializer.data, status=status.HTTP_201_CREATED)

@api_view(['POST'])
def verify_face_api(request):
    """
    POST /api/v1/auth/verify/
    """
    serializer = VerifyRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        
    data = serializer.validated_data
    img = decode_base64_image(data['image'])
    
    if img is None:
        response_serializer = AuthFailureResponseSerializer({
            "authenticated": False,
            "reason": "Invalid base64 image data."
        })
        return Response(response_serializer.data, status=status.HTTP_400_BAD_REQUEST)
        
    result = verify_face_from_image(img, device_id=data.get('device_id'))
    
    if result["authenticated"]:
        from django.contrib.auth.models import User
        from django.contrib.auth import login as django_login
        from workspace.models import Workspace
        
        user_id = result["user"]["user_id"]
        try:
            # Resolves identity: match biometric user_id to exact Django User.username
            django_user = User.objects.get(username=user_id)
            django_login(request, django_user)
            if django_user.username.lower() not in DEMO_USERNAMES:
                request.session[PRIMARY_OWNER_SESSION_KEY] = django_user.username
            
            # Ensure canonical UserProfile (Surge UID) exists
            from users.models import get_or_create_user_profile
            from users.services.mongo_sync import mongo_store
            profile = get_or_create_user_profile(django_user, biometric_ref=django_user.username)
            mongo_store.sync_user(django_user, profile)

            # Ensure the user has at least one owned workspace (heal if legacy)
            if not Workspace.objects.filter(owner=django_user).exists():
                healed_ws = Workspace.objects.create(
                    name=f"{django_user.first_name}'s Workspace" if django_user.first_name else "Personal Workspace",
                    owner=django_user
                )
                mongo_store.sync_workspace(healed_ws)

            # Make sure we use Django User + Surge UID details in returned JSON (never embeddings)
            result["user"]["user_id"] = django_user.username
            result["user"]["surge_uid"] = profile.surge_uid
            result["user"]["name"] = django_user.first_name or django_user.username
            
            response_serializer = AuthSuccessResponseSerializer(result)
            return Response(response_serializer.data, status=status.HTTP_200_OK)
        except User.DoesNotExist:
            # Explicit unlinked legacy profile
            response_serializer = AuthFailureResponseSerializer({
                "authenticated": False,
                "reason": "Unlinked legacy profile. This biometric identity is not associated with a canonical application user."
            })
            return Response(response_serializer.data, status=status.HTTP_200_OK)
    else:
        response_serializer = AuthFailureResponseSerializer(result)
        return Response(response_serializer.data, status=status.HTTP_200_OK)

@api_view(['GET'])
@ensure_csrf_cookie
def status_api(request):
    """
    GET /api/v1/auth/status/
    """
    try:
        registered_count = len(load_all_faces())
        state = {
            "status": "online",
            "registered_faces_count": registered_count
        }
    except Exception:
        state = {
            "status": "degraded",
            "registered_faces_count": 0
        }
        
    response_serializer = StatusResponseSerializer(state)
    return Response(response_serializer.data, status=status.HTTP_200_OK)

@api_view(['POST'])
def logout_api(request):
    """
    POST /api/v1/auth/logout/
    """
    from django.contrib.auth import logout as django_logout
    django_logout(request)
    return Response({"success": True, "message": "Logged out successfully"})

@api_view(['GET'])
def me_api(request):
    """
    GET /api/v1/auth/me/
    """
    if not request.user.is_authenticated:
        return Response({"authenticated": False, "error": "Not authenticated"}, status=status.HTTP_401_UNAUTHORIZED)
        
    primary_owner = _resolve_primary_owner(request)
    return Response({
        "authenticated": True,
        "user": _serialize_session_user(request.user),
        "primary_owner": _serialize_session_user(primary_owner),
    })

@api_view(['POST'])
def dev_login_api(request):
    """
    POST /api/v1/auth/dev-login/
    Allows rapid testing by switching session to a specific test account (owner, admin, member, viewer).
    Strictly disabled in non-DEBUG environments.
    """
    from django.conf import settings
    if not (getattr(settings, 'DEBUG', False) and getattr(settings, 'ENABLE_DEMO_ACCOUNTS', False)):
        return Response(
            {"error": "Developer quick-login is disabled. Enable DEBUG and ENABLE_DEMO_ACCOUNTS for local development only."},
            status=status.HTTP_403_FORBIDDEN
        )

    from django.contrib.auth.models import User
    from django.contrib.auth import login as django_login

    role_target = request.data.get('role', '').lower().strip()
    target_username = request.data.get('username', '').strip()

    # Preserve the authenticated primary owner before django_login flushes the session
    preserved_owner_username = None
    if request.user.is_authenticated and request.user.username.lower() not in DEMO_USERNAMES:
        preserved_owner_username = request.user.username
    else:
        preserved_owner_username = request.session.get(PRIMARY_OWNER_SESSION_KEY)

    target_user = None

    if role_target in ('admin', 'admin_demo'):
        target_user, _ = User.objects.get_or_create(username='admin_demo', defaults={'first_name': 'Admin User'})
    elif role_target in ('member', 'member_demo'):
        target_user, _ = User.objects.get_or_create(username='member_demo', defaults={'first_name': 'Member User'})
    elif role_target in ('viewer', 'viewer_demo'):
        target_user, _ = User.objects.get_or_create(username='viewer_demo', defaults={'first_name': 'Viewer User'})
    elif role_target == 'owner':
        if target_username and target_username.lower() not in DEMO_USERNAMES:
            target_user = (
                User.objects.filter(username__iexact=target_username).first() or
                User.objects.filter(first_name__iexact=target_username).first()
            )
        if not target_user and preserved_owner_username:
            target_user = User.objects.filter(username=preserved_owner_username).first()
        if not target_user:
            target_user = _resolve_primary_owner(request)
    elif target_username:
        # Match custom account by username or first name
        target_user = (
            User.objects.filter(username__iexact=target_username).first() or
            User.objects.filter(first_name__iexact=target_username).first()
        )

    if not target_user:
        return Response({"error": f"Target user for '{target_username or role_target}' not found."}, status=status.HTTP_404_NOT_FOUND)

    if target_user.username.lower() not in DEMO_USERNAMES:
        preserved_owner_username = target_user.username

    django_login(request, target_user)

    if preserved_owner_username:
        request.session[PRIMARY_OWNER_SESSION_KEY] = preserved_owner_username

    primary_owner = _resolve_primary_owner(request)

    return Response({
        "authenticated": True,
        "user": _serialize_session_user(target_user),
        "primary_owner": _serialize_session_user(primary_owner),
        "role": role_target.upper() if role_target else "CUSTOM"
    }, status=status.HTTP_200_OK)
