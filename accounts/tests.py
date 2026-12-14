from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from accounts.models import User
from gatepass.models import AuditLog, Setting
from gatepass.tests.base import Base


class AuthTests(Base):
    def test_login_success_and_audit(self):
        r = self.client.post(reverse("login"), {"username": "admin@t.io", "password": self.PW}, follow=True)
        self.assertContains(r, "Welcome")
        self.assertEqual(AuditLog.objects.filter(action="login").count(), 1)

    def test_login_wrong_password(self):
        r = self.client.post(reverse("login"), {"username": "admin@t.io", "password": "nope"})
        self.assertContains(r, "Invalid credentials")
        self.assertTrue(AuditLog.objects.filter(action="login_failed").exists())

    def test_inactive_user_cannot_login(self):
        User.objects.filter(pk=self.rec.pk).update(is_active=False)
        r = self.client.post(reverse("login"), {"username": "rec@t.io", "password": self.PW})
        self.assertContains(r, "inactive")

    def test_private_routes_require_login(self):
        for name in ("dashboard", "visitor_list", "gate_verify", "reports", "users"):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302)
            self.assertIn("/login/", r["Location"])

    def test_role_restrictions(self):
        self.login(self.guard)
        self.assertEqual(self.client.get(reverse("users")).status_code, 403)
        self.assertEqual(self.client.get(reverse("visitor_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("gate_verify")).status_code, 200)
        self.login(self.host)
        self.assertEqual(self.client.get(reverse("audit")).status_code, 403)
        self.assertEqual(self.client.get(reverse("gate_verify")).status_code, 403)
        self.assertEqual(self.client.get(reverse("approval_inbox")).status_code, 200)

    def test_logout_requires_post(self):
        self.login(self.host)
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.client.post(reverse("logout"))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)

    def test_password_reset_flow(self):
        self.client.post(reverse("password_reset"), {"email": "host@t.io"})
        self.assertEqual(len(mail.outbox), 1)
        uid, tok = urlsafe_base64_encode(force_bytes(self.host.pk)), default_token_generator.make_token(self.host)
        r = self.client.get(reverse("password_reset_confirm", args=[uid, tok]), follow=True)
        self.assertEqual(r.status_code, 200)
        self.client.post(r.redirect_chain[-1][0], {"new_password1": "BrandNew#9981", "new_password2": "BrandNew#9981"})
        self.assertTrue(self.client.login(username="host@t.io", password="BrandNew#9981"))

    def test_admin_cannot_deactivate_self(self):
        self.login(self.admin)
        self.client.post(reverse("user_toggle", args=[self.admin.pk]))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_role_change_audited(self):
        self.login(self.admin)
        self.client.post(reverse("user_edit", args=[self.rec.pk]), {
            "name": "Recep", "email": "rec@t.io", "phone": "", "role": "guard", "department": self.dept.pk, "is_active": "on", "password": ""})
        a = AuditLog.objects.get(action="user_updated")
        self.assertIn("receptionist->guard", str(a.details))


class RegistrationTests(Base):
    def data(self, **over):
        d = {"name": "New Person", "email": "new@t.io", "phone": "9876543210", "department": self.dept.pk,
             "password1": "Str0ng!Pass77", "password2": "Str0ng!Pass77", "accept": "on"}
        d.update(over)
        return d

    def test_register_page_is_public(self):
        self.assertContains(self.client.get(reverse("register")), "Create your account")

    def test_registration_creates_inactive_host_pending_approval(self):
        r = self.client.post(reverse("register"), self.data(), follow=True)
        u = User.objects.get(email="new@t.io")
        self.assertEqual(u.role, "host")
        self.assertFalse(u.is_active)
        self.assertContains(r, "administrator must approve")
        self.assertTrue(AuditLog.objects.filter(action="user_registered").exists())
        self.assertTrue(self.admin.notifications.filter(message__contains="awaiting approval").exists())

    def test_pending_user_cannot_login_until_admin_approves(self):
        self.client.post(reverse("register"), self.data())
        r = self.client.post(reverse("login"), {"username": "new@t.io", "password": "Str0ng!Pass77"})
        self.assertContains(r, "awaiting administrator approval")
        self.login(self.admin)
        u = User.objects.get(email="new@t.io")
        self.client.post(reverse("user_toggle", args=[u.pk]))
        self.client.logout()
        r = self.client.post(reverse("login"), {"username": "new@t.io", "password": "Str0ng!Pass77"}, follow=True)
        self.assertContains(r, "Welcome")

    def test_cannot_self_assign_admin_role(self):
        self.client.post(reverse("register"), self.data(role="admin", is_staff="on", is_superuser="on"))
        u = User.objects.get(email="new@t.io")
        self.assertEqual(u.role, "host")
        self.assertFalse(u.is_staff or u.is_superuser)

    def test_auto_active_when_approval_not_required(self):
        Setting.put("registration_requires_approval", "0")
        self.client.post(reverse("register"), self.data())
        self.assertTrue(User.objects.get(email="new@t.io").is_active)
        self.assertTrue(self.client.login(username="new@t.io", password="Str0ng!Pass77"))

    def test_registration_can_be_disabled(self):
        Setting.put("registration_enabled", "0")
        self.assertContains(self.client.get(reverse("register")), "currently disabled")
        self.client.post(reverse("register"), self.data())
        self.assertFalse(User.objects.filter(email="new@t.io").exists())

    def test_duplicate_email_rejected_case_insensitive(self):
        self.assertContains(self.client.post(reverse("register"), self.data(email="HOST@t.io")), "already exists")

    def test_weak_and_mismatched_passwords_rejected(self):
        self.client.post(reverse("register"), self.data(password1="12345678", password2="12345678"))
        self.assertFalse(User.objects.filter(email="new@t.io").exists())
        self.assertContains(self.client.post(reverse("register"), self.data(password2="Different!1")), "do not match")

    def test_logged_in_user_redirected_from_register(self):
        self.login(self.host)
        self.assertEqual(self.client.get(reverse("register")).status_code, 302)

    def test_registration_rate_limited(self):
        from django.core.cache import cache
        cache.clear()
        with self.settings(RATELIMIT_ENABLED=True):
            codes = [self.client.post(reverse("register"), self.data(email=f"x{i}@t.io", accept="")).status_code for i in range(7)]
        self.assertIn(429, codes)
        cache.clear()
