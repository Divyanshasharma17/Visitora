import json
from datetime import date, datetime, timedelta
from django.urls import reverse
from gatepass.models import VisitRequest, GatePass, VisitLog, AuditLog, VisitorRestriction, Notification
from gatepass.services import passes, gate
from gatepass.services.gate import GateError
from gatepass.services.maintenance import run_maintenance
from .base import Base


class GateTests(Base):
    def post(self, name, data):
        return self.client.post(reverse(name), json.dumps(data), content_type="application/json")

    def test_qr_token_not_personal_and_hashed(self):
        req = self.approved()
        gp = req.gate_pass
        tok = passes.token_for(gp)
        self.assertNotIn(req.visitor.full_name, tok)
        self.assertNotIn(req.visitor.mobile, tok)
        self.assertNotEqual(gp.token_hash, tok)
        self.assertEqual(passes.find_by_code(tok).pk, gp.pk)
        self.assertTrue(passes.qr_data_uri(gp).startswith("data:image/png;base64,"))

    def test_invalid_token_rejected(self):
        self.login(self.guard)
        r = self.post("gate_lookup", {"code": "bogus-token"})
        self.assertEqual(r.status_code, 404)
        self.assertFalse(r.json()["ok"])

    def test_checkin_checkout_flow(self):
        req = self.approved()
        tok = passes.token_for(req.gate_pass)
        self.login(self.guard)
        d = self.post("gate_lookup", {"code": tok}).json()
        self.assertTrue(d["valid"])
        self.assertEqual(d["action"], "checkin")
        self.assertTrue(self.post("gate_checkin", {"pass_no": d["pass_no"]}).json()["ok"])
        req.refresh_from_db()
        self.assertEqual(req.visit_status, "checked_in")
        self.assertEqual(req.log.entry_guard, self.guard)
        self.assertEqual(self.post("gate_lookup", {"code": tok}).json()["action"], "checkout")
        self.assertTrue(self.post("gate_checkout", {"pass_no": d["pass_no"]}).json()["ok"])
        req = VisitRequest.objects.get(pk=req.pk)
        self.assertEqual(req.visit_status, "checked_out")
        self.assertEqual(req.gate_pass.status, "used")
        self.assertTrue(req.log.exit_time)
        self.assertTrue({"gate_entry", "gate_exit"} <= set(AuditLog.objects.values_list("action", flat=True)))

    def test_duplicate_checkin_rejected(self):
        req = self.approved()
        no = req.gate_pass.pass_no
        self.login(self.guard)
        self.assertEqual(self.post("gate_checkin", {"pass_no": no}).status_code, 200)
        r = self.post("gate_checkin", {"pass_no": no})
        self.assertEqual(r.status_code, 409)
        self.assertIn("Duplicate check-in", r.json()["message"])
        self.assertEqual(VisitLog.objects.count(), 1)

    def test_duplicate_checkout_and_reuse_rejected(self):
        req = self.approved()
        no = req.gate_pass.pass_no
        self.login(self.guard)
        self.assertEqual(self.post("gate_checkout", {"pass_no": no}).status_code, 409)
        self.post("gate_checkin", {"pass_no": no})
        self.post("gate_checkout", {"pass_no": no})
        r = self.post("gate_checkout", {"pass_no": no})
        self.assertEqual(r.status_code, 409)
        self.assertIn("already checked out", r.json()["message"])
        self.assertEqual(self.post("gate_checkin", {"pass_no": no}).status_code, 409)

    def test_concurrent_checkin_atomic_claim(self):
        """A stale in-memory object must not allow a second check-in (conditional UPDATE)."""
        req = self.approved()
        gp = GatePass.objects.get(pk=req.gate_pass.pk)
        self.assertEqual(gp.request.visit_status, "scheduled")          # stale snapshot
        VisitRequest.objects.filter(pk=req.pk).update(visit_status="checked_in")   # another worker won
        with self.assertRaises(GateError):
            gate.check_in(gp, self.guard)
        self.assertEqual(VisitLog.objects.count(), 0)

    def test_revoked_pass_rejected(self):
        req = self.approved()
        self.login(self.admin)
        self.client.post(reverse("pass_revoke", args=[req.pk]), {"reason": "Visitor flagged"})
        self.login(self.guard)
        r = self.post("gate_checkin", {"pass_no": req.gate_pass.pass_no})
        self.assertEqual(r.status_code, 409)
        self.assertIn("revoked", r.json()["message"])

    def test_expired_and_future_pass_rejected(self):
        req = self.approved()
        GatePass.objects.filter(pk=req.gate_pass.pk).update(valid_until=datetime.now() - timedelta(minutes=1))
        self.login(self.guard)
        self.assertIn("expired", self.post("gate_checkin", {"pass_no": req.gate_pass.pass_no}).json()["message"])
        fut = self.approved(visit_date=date.today() + timedelta(days=3), name="Future", mobile="9111111111")
        self.assertIn("not valid before", self.post("gate_checkin", {"pass_no": fut.gate_pass.pass_no}).json()["message"])

    def test_rejected_request_cannot_enter(self):
        req = self.make_request()
        VisitRequest.objects.filter(pk=req.pk).update(approval_status="rejected")
        gp = passes.issue(VisitRequest.objects.get(pk=req.pk))
        self.login(self.guard)
        r = self.post("gate_checkin", {"pass_no": gp.pass_no})
        self.assertEqual(r.status_code, 409)
        self.assertIn("rejected", r.json()["message"])

    def test_maintenance_marks_missed_and_expires(self):
        req = self.approved()
        GatePass.objects.filter(pk=req.gate_pass.pk).update(valid_until=datetime.now() - timedelta(hours=1))
        run_maintenance()
        req.refresh_from_db()
        self.assertEqual(req.visit_status, "missed")
        self.assertEqual(req.gate_pass.status, "expired")

    def test_watchlist_requires_acknowledgement(self):
        req = self.approved(name="Bad Actor", mobile="9000000001")
        VisitorRestriction.objects.create(full_name="Bad Actor", mobile="9000000001", reason="Prior incident",
                                          created_by=self.admin, review_date=date.today() + timedelta(days=30))
        self.login(self.guard)
        r = self.post("gate_checkin", {"pass_no": req.gate_pass.pass_no})
        self.assertEqual(r.status_code, 428)
        self.assertEqual(r.json()["code"], "ack_required")
        r = self.post("gate_checkin", {"pass_no": req.gate_pass.pass_no, "ack_note": "ID verified, different person"})
        self.assertTrue(r.json()["ok"])
        self.assertEqual(AuditLog.objects.filter(action="restriction_override").count(), 1)

    def test_correction_needs_reason_and_is_audited(self):
        req = self.approved()
        self.login(self.guard)
        self.post("gate_checkin", {"pass_no": req.gate_pass.pass_no})
        self.login(self.admin)
        r = self.client.post(reverse("gate_correct", args=[req.pk]), {"force_checkout": "1", "reason": "x"}, follow=True)
        self.assertContains(r, "reason")
        req.refresh_from_db()
        self.assertEqual(req.visit_status, "checked_in")
        self.client.post(reverse("gate_correct", args=[req.pk]), {"force_checkout": "1", "reason": "Visitor left, guard forgot"})
        req = VisitRequest.objects.get(pk=req.pk)
        self.assertEqual(req.visit_status, "checked_out")
        self.assertTrue(req.log.correction_reason)
        self.assertEqual(AuditLog.objects.filter(action="gate_correction").count(), 1)

    def test_non_gate_roles_blocked(self):
        req = self.approved()
        self.login(self.host)
        self.assertEqual(self.post("gate_checkin", {"pass_no": req.gate_pass.pass_no}).status_code, 403)

    def test_checkin_notifies_host(self):
        req = self.approved()
        self.login(self.guard)
        self.post("gate_checkin", {"pass_no": req.gate_pass.pass_no})
        self.assertTrue(Notification.objects.filter(user=self.host, message__contains="arrived").exists())
