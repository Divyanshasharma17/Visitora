from datetime import date, timedelta
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from gatepass.models import VisitRequest, GatePass, AuditLog
from gatepass.services import approval
from gatepass.services.approval import WorkflowError
from .base import Base


class VisitorTests(Base):
    def test_registration_creates_pending_request(self):
        self.login(self.rec)
        self.client.post(reverse("visitor_new"), self.payload())
        r = VisitRequest.objects.get()
        self.assertEqual(r.approval_status, "pending")
        self.assertTrue(r.request_no.startswith("VR-"))
        self.assertEqual(r.visitor.mobile, "+919876543210")
        self.assertEqual(AuditLog.objects.filter(action="visitor_created").count(), 1)

    def test_registration_validation(self):
        self.login(self.rec)
        r = self.client.post(reverse("visitor_new"), self.payload(mobile="abc", expected_departure="09:00", consent=""))
        for text in ("valid mobile", "after arrival", "acknowledgement"):
            self.assertContains(r, text)
        self.assertEqual(VisitRequest.objects.count(), 0)

    def test_past_date_rejected(self):
        self.login(self.rec)
        r = self.client.post(reverse("visitor_new"), self.payload(visit_date=(date.today() - timedelta(days=1)).isoformat()))
        self.assertContains(r, "cannot be in the past")

    def test_duplicate_booking_blocked(self):
        self.login(self.rec)
        self.client.post(reverse("visitor_new"), self.payload())
        r = self.client.post(reverse("visitor_new"), self.payload(expected_arrival="10:30", expected_departure="11:30"))
        self.assertContains(r, "Duplicate booking")
        self.assertEqual(VisitRequest.objects.count(), 1)

    def test_walkin_registration(self):
        self.login(self.rec)
        p = self.payload()
        p.pop("visit_date")
        self.client.post(reverse("visitor_walkin"), p)
        r = VisitRequest.objects.get()
        self.assertTrue(r.is_walkin)
        self.assertEqual(r.visit_date, date.today())

    def test_host_object_level_permissions(self):
        r = self.make_request(host=self.host2)
        self.login(self.host)
        self.assertEqual(self.client.get(reverse("visitor_detail", args=[r.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("visitor_cancel", args=[r.pk])).status_code, 403)

    def test_approval_creates_pass(self):
        req = self.make_request()
        approval.submit(req, self.rec)
        req.refresh_from_db()
        self.assertEqual(req.approval_status, "pending")
        self.login(self.host)
        self.client.post(reverse("approval_decide", args=[req.pk]), {"decision": "approved", "comments": "fine"})
        req.refresh_from_db()
        self.assertEqual(req.approval_status, "approved")
        self.assertEqual(req.gate_pass.status, "active")
        self.assertEqual(req.approvals.get().approver, self.host)
        self.assertEqual(AuditLog.objects.filter(action="pass_generated").count(), 1)

    def test_rejection_requires_reason_and_issues_no_pass(self):
        req = self.make_request()
        approval.submit(req, self.rec)
        self.login(self.host)
        r = self.client.post(reverse("approval_decide", args=[req.pk]), {"decision": "rejected", "comments": ""}, follow=True)
        self.assertContains(r, "reason for rejection")
        self.client.post(reverse("approval_decide", args=[req.pk]), {"decision": "rejected", "comments": "Not needed"})
        req.refresh_from_db()
        self.assertEqual(req.approval_status, "rejected")
        self.assertIsNone(req.gate_pass)

    def test_duplicate_approval_prevented(self):
        req = self.make_request()
        approval.submit(req, self.rec)
        approval.decide(req, self.host, "approved", "")
        with self.assertRaises(WorkflowError):
            approval.decide(req, self.host, "approved", "")
        self.assertEqual(GatePass.objects.count(), 1)

    def test_only_assigned_host_can_decide(self):
        req = self.make_request()
        approval.submit(req, self.rec)
        with self.assertRaises(WorkflowError):
            approval.decide(req, self.host2, "approved", "")

    def test_cancellation_revokes_pass(self):
        req = self.approved()
        approval.cancel(req, self.admin, "no longer needed")
        req.refresh_from_db()
        self.assertEqual(req.approval_status, "cancelled")
        self.assertEqual(req.gate_pass.status, "revoked")

    def test_host_self_registered_visit_auto_approved(self):
        req = self.make_request(creator=self.host)
        approval.submit(req, self.host)
        req.refresh_from_db()
        self.assertEqual(req.approval_status, "approved")
        self.assertIsNotNone(req.gate_pass)

    def test_upload_validation(self):
        self.login(self.rec)
        bad = SimpleUploadedFile("evil.png", b"not an image", content_type="image/png")
        self.assertContains(self.client.post(reverse("visitor_new"), self.payload(photo=bad)), "not a valid image")
        php = SimpleUploadedFile("shell.php", b"<?php ?>")
        self.assertContains(self.client.post(reverse("visitor_new"), self.payload(photo=php)), "JPG or PNG")
