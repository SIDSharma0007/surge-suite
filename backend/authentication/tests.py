from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.contrib.auth.models import User
import json

class SessionLifecycleTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        # Create a test canonical user
        self.username = "test_user_uuid_12345"
        self.display_name = "Test User"
        self.user = User.objects.create_user(
            username=self.username,
            first_name=self.display_name
        )
        
    def test_unauthenticated_me_endpoint(self):
        """
        1. An unauthenticated request to /me/ should return 401 Unauthorized.
        """
        response = self.client.get(reverse('me-api'))
        self.assertEqual(response.status_code, 401)
        data = json.loads(response.content)
        self.assertFalse(data['authenticated'])
        self.assertEqual(data['error'], "Not authenticated")
        
    def test_authenticated_me_endpoint(self):
        """
        2. Once authenticated, /me/ should return 200 and resolved user details.
        """
        # Log in the client using the test user
        self.client.force_login(self.user)
        
        response = self.client.get(reverse('me-api'))
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertTrue(data['authenticated'])
        self.assertEqual(data['user']['user_id'], self.username)
        self.assertEqual(data['user']['name'], self.display_name)
        self.assertEqual(data['primary_owner']['user_id'], self.username)
        self.assertEqual(data['primary_owner']['name'], self.display_name)
        
    def test_logout_session_invalidation(self):
        """
        3. Calling logout should invalidate the session, making subsequent /me/ requests 401.
        """
        self.client.force_login(self.user)
        
        # Verify authenticated first
        response = self.client.get(reverse('me-api'))
        self.assertEqual(response.status_code, 200)
        
        # Call logout
        logout_response = self.client.post(reverse('logout-api'))
        self.assertEqual(logout_response.status_code, 200)
        logout_data = json.loads(logout_response.content)
        self.assertTrue(logout_data['success'])
        
        # Verify subsequent me request is rejected
        subsequent_response = self.client.get(reverse('me-api'))
        self.assertEqual(subsequent_response.status_code, 401)


@override_settings(DEBUG=True, ENABLE_DEMO_ACCOUNTS=True)
class DynamicPrimaryOwnerTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        # Create an earlier user named Saurav in the DB to ensure no hardcoded preference leaks
        self.saurav = User.objects.create_user(username="user_saurav", first_name="Saurav")
        self.alice = User.objects.create_user(username="user_alice_123", first_name="Alice Carter")
        self.bob = User.objects.create_user(username="user_bob_456", first_name="Bob Patel")

    def test_primary_owner_reflects_authenticated_user_and_survives_demo_switches(self):
        self.client.force_login(self.alice)

        # /me/ returns Alice as both user and primary_owner (never Saurav)
        me_res = self.client.get(reverse('me-api'))
        self.assertEqual(me_res.status_code, 200)
        me_data = json.loads(me_res.content)
        self.assertEqual(me_data['user'], {'user_id': 'user_alice_123', 'surge_uid': self.alice.profile.surge_uid, 'name': 'Alice Carter'})
        self.assertEqual(me_data['primary_owner'], {'user_id': 'user_alice_123', 'surge_uid': self.alice.profile.surge_uid, 'name': 'Alice Carter'})

        # Switch to Admin, Member, and Viewer demo accounts — primary_owner stays Alice
        for role, expected_username, expected_name in [
            ('admin', 'admin_demo', 'Admin User'),
            ('member', 'member_demo', 'Member User'),
            ('viewer', 'viewer_demo', 'Viewer User'),
        ]:
            switch_res = self.client.post(
                reverse('dev-login-api'),
                data=json.dumps({'role': role, 'username': expected_username}),
                content_type='application/json',
            )
            self.assertEqual(switch_res.status_code, 200)
            switch_data = json.loads(switch_res.content)
            self.assertEqual(switch_data['user']['user_id'], expected_username)
            self.assertEqual(switch_data['user']['name'], expected_name)
            self.assertEqual(switch_data['primary_owner'], {'user_id': 'user_alice_123', 'surge_uid': self.alice.profile.surge_uid, 'name': 'Alice Carter'})

            me_after = json.loads(self.client.get(reverse('me-api')).content)
            self.assertEqual(me_after['user']['user_id'], expected_username)
            self.assertEqual(me_after['primary_owner'], {'user_id': 'user_alice_123', 'surge_uid': self.alice.profile.surge_uid, 'name': 'Alice Carter'})

        # Switch back to owner without passing username — must restore Alice, not Saurav
        back_res = self.client.post(
            reverse('dev-login-api'),
            data=json.dumps({'role': 'owner'}),
            content_type='application/json',
        )
        self.assertEqual(back_res.status_code, 200)
        back_data = json.loads(back_res.content)
        self.assertEqual(back_data['user'], {'user_id': 'user_alice_123', 'surge_uid': self.alice.profile.surge_uid, 'name': 'Alice Carter'})
        self.assertEqual(back_data['primary_owner'], {'user_id': 'user_alice_123', 'surge_uid': self.alice.profile.surge_uid, 'name': 'Alice Carter'})

    def test_primary_owner_updates_when_different_user_logs_in(self):
        self.client.force_login(self.alice)
        self.client.post(
            reverse('dev-login-api'),
            data=json.dumps({'role': 'admin'}),
            content_type='application/json',
        )
        self.client.post(reverse('logout-api'))

        # Now Bob logs in
        self.client.force_login(self.bob)
        me_data = json.loads(self.client.get(reverse('me-api')).content)
        self.assertEqual(me_data['primary_owner'], {'user_id': 'user_bob_456', 'surge_uid': self.bob.profile.surge_uid, 'name': 'Bob Patel'})

        # Bob switches to member_demo and back to owner
        switch_res = self.client.post(
            reverse('dev-login-api'),
            data=json.dumps({'role': 'member'}),
            content_type='application/json',
        )
        self.assertEqual(json.loads(switch_res.content)['primary_owner'], {'user_id': 'user_bob_456', 'surge_uid': self.bob.profile.surge_uid, 'name': 'Bob Patel'})

        back_res = self.client.post(
            reverse('dev-login-api'),
            data=json.dumps({'role': 'owner', 'username': 'user_bob_456'}),
            content_type='application/json',
        )
        self.assertEqual(json.loads(back_res.content)['user'], {'user_id': 'user_bob_456', 'surge_uid': self.bob.profile.surge_uid, 'name': 'Bob Patel'})

    def test_saurav_only_shown_when_genuinely_authenticated(self):
        self.client.force_login(self.saurav)
        me_data = json.loads(self.client.get(reverse('me-api')).content)
        self.assertEqual(me_data['primary_owner'], {
            'user_id': 'user_saurav',
            'surge_uid': self.saurav.profile.surge_uid,
            'name': 'Saurav',
        })


class SurgeIdentityAndFaceAuthTestCase(TestCase):
    def setUp(self):
        self.client = Client()

    def test_surge_uid_generation_length_and_immutability(self):
        from users.models import get_or_create_user_profile, is_valid_surge_uid

        u1 = User.objects.create_user(username="user_identity_1", first_name="Priya")
        u2 = User.objects.create_user(username="user_identity_2", first_name="Rohan")
        p1 = get_or_create_user_profile(u1)
        p2 = get_or_create_user_profile(u2)

        self.assertTrue(is_valid_surge_uid(p1.surge_uid))
        self.assertTrue(is_valid_surge_uid(p2.surge_uid))
        self.assertLessEqual(len(p1.surge_uid), 10)
        self.assertLessEqual(len(p2.surge_uid), 10)
        self.assertTrue(p1.surge_uid.startswith("usr_"))
        self.assertNotEqual(p1.surge_uid, p2.surge_uid)

        # Verify immutability on save
        original_uid = p1.surge_uid
        p1.surge_uid = "usr_hacked"
        p1.save()
        p1.refresh_from_db()
        self.assertEqual(p1.surge_uid, original_uid)

    @override_settings(DEBUG=True, ENABLE_DEMO_ACCOUNTS=False)
    def test_dev_login_disabled_in_production_mode(self):
        response = self.client.post(
            reverse('dev-login-api'),
            data=json.dumps({'role': 'admin'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 403)

    def test_face_registration_and_verification_resolve_exact_user_without_embeddings(self):
        from unittest.mock import patch
        import numpy as np

        dummy_img = np.zeros((100, 100, 3), dtype=np.uint8)
        fake_b64 = "data:image/jpeg;base64,/9j/4AAQSkZJRg=="

        def fake_register(name, img, user_id=None, device_id=None, extra_metadata=None):
            return {
                "user_id": user_id,
                "name": name,
                "embedding": [0.1, 0.2, 0.3],
                "created_at": "2026-12-05T12:00:00Z",
                "device_id": device_id or "test_device",
                "active": True,
            }, None

        with patch('authentication.views.decode_base64_image', return_value=dummy_img), \
             patch('authentication.views.register_face_from_image', side_effect=fake_register):
            reg_res = self.client.post(
                reverse('register-face-api'),
                data=json.dumps({"name": "Ananya Rao", "image": fake_b64}),
                content_type='application/json',
            )

        self.assertEqual(reg_res.status_code, 201)
        reg_data = json.loads(reg_res.content)
        self.assertIn("surge_uid", reg_data)
        self.assertLessEqual(len(reg_data["surge_uid"]), 10)
        self.assertNotIn("embedding", reg_data)

        registered_user_id = reg_data["user_id"]
        registered_surge_uid = reg_data["surge_uid"]

        def fake_verify(img, device_id=None):
            return {
                "authenticated": True,
                "user": {"user_id": registered_user_id, "name": "Ananya Rao"},
            }

        with patch('authentication.views.decode_base64_image', return_value=dummy_img), \
             patch('authentication.views.verify_face_from_image', side_effect=fake_verify):
            ver_res = self.client.post(
                reverse('verify-face-api'),
                data=json.dumps({"image": fake_b64}),
                content_type='application/json',
            )

        self.assertEqual(ver_res.status_code, 200)
        ver_data = json.loads(ver_res.content)
        self.assertTrue(ver_data["authenticated"])
        self.assertEqual(ver_data["user"]["name"], "Ananya Rao")
        self.assertEqual(ver_data["user"]["surge_uid"], registered_surge_uid)
        self.assertNotIn("embedding", ver_data["user"])

        # /me/ matches authenticated face identity and never exposes embeddings
        me_data = json.loads(self.client.get(reverse('me-api')).content)
        self.assertEqual(me_data["user"]["surge_uid"], registered_surge_uid)
        self.assertEqual(me_data["user"]["name"], "Ananya Rao")
        self.assertNotIn("embedding", json.dumps(me_data))
