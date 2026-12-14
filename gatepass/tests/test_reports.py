from datetime import date, timedelta
from django.urls import reverse
from gatepass.models import AuditLog
from .base import Base


class ReportTests(Base):
    def test_date_filter(self):
        self.approved(visit_date=date.today(), name="Today P", mobile="9111111111")
        self.approved(visit_date=date.today() - timedelta(days=60), name="Old P", mobile="9222222222")
        self.login(self.admin)
        old = (date.today() - timedelta(days=60)).isoformat()
        r = self.client.get(reverse("reports"), {"type": "daily"})
        self.assertContains(r, date.today().isoformat())
        self.assertNotContains(r, old)
        r = self.client.get(reverse("reports"), {"type": "daily", "from": (date.today() - timedelta(days=90)).isoformat()})
        self.assertContains(r, old)

    def test_host_report_scoped_to_own(self):
        self.approved(host=self.host, name="Mine", mobile="9333333333")
        self.approved(host=self.host2, name="Theirs", mobile="9444444444")
        self.login(self.host)
        r = self.client.get(reverse("reports"), {"type": "department", "format": "csv"})
        lines = r.content.decode().strip().splitlines()
        self.assertEqual(lines[1].split(",")[1], "1")

    def test_guard_limited_to_inside(self):
        self.login(self.guard)
        self.assertContains(self.client.get(reverse("reports"), {"type": "history"}), "Currently inside")

    def test_export_audited_and_formats(self):
        self.approved()
        self.login(self.admin)
        r = self.client.get(reverse("reports"), {"type": "history", "format": "csv"})
        self.assertEqual(r["Content-Type"], "text/csv")
        self.assertEqual(AuditLog.objects.filter(action="report_export").count(), 1)
        x = self.client.get(reverse("reports"), {"type": "department", "format": "xlsx"})
        self.assertEqual(b"".join(x.streaming_content)[:2], b"PK")

    def test_audit_page_admin_only_and_no_secrets(self):
        from gatepass.services.passes import token_for
        req = self.approved()
        tok = token_for(req.gate_pass)
        self.login(self.admin)
        self.client.post(reverse("gate_lookup"), '{"code": "bad"}', content_type="application/json")
        self.assertEqual(self.client.get(reverse("audit")).status_code, 200)
        for a in AuditLog.objects.all():
            self.assertNotIn(tok, str(a.details))
            self.assertNotIn(self.PW, str(a.details))
        self.login(self.rec)
        self.assertEqual(self.client.get(reverse("audit")).status_code, 403)

    def test_404_page(self):
        self.assertEqual(self.client.get("/nope/").status_code, 404)
