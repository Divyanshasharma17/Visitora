from datetime import date, time, timedelta
from django.test import TestCase, override_settings
from accounts.models import User, Department
from gatepass.models import Visitor, VisitRequest, new_request_no
from gatepass.services import approval


@override_settings(RATELIMIT_ENABLED=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class Base(TestCase):
    PW = "Passw0rd!x"

    @classmethod
    def setUpTestData(cls):
        cls.dept = Department.objects.create(name="IT", code="IT")
        mk = lambda n, e, r: User.objects.create_user(email=e, password=cls.PW, name=n, role=r, department=cls.dept,
                                                      is_staff=r == "admin")
        cls.admin, cls.rec = mk("Admin", "admin@t.io", "admin"), mk("Recep", "rec@t.io", "receptionist")
        cls.host, cls.host2 = mk("Host", "host@t.io", "host"), mk("Host2", "host2@t.io", "host")
        cls.guard = mk("Guard", "guard@t.io", "guard")

    def login(self, user):
        self.client.logout()
        self.assertTrue(self.client.login(username=user.email, password=self.PW))

    def make_request(self, host=None, visit_date=None, name="Vic Visitor", mobile="9876543210",
                     arrival=time(10, 0), departure=time(11, 0), creator=None):
        host = host or self.host
        v, _ = Visitor.objects.get_or_create(full_name=name, mobile=mobile)
        return VisitRequest.objects.create(request_no=new_request_no(), visitor=v, host=host, department=self.dept,
                                           created_by=creator or self.rec, category="Business", purpose="Meeting",
                                           visit_date=visit_date or date.today(), expected_arrival=arrival,
                                           expected_departure=departure, consent=True)

    def approved(self, **kw):
        r = self.make_request(**kw)
        VisitRequest.objects.filter(pk=r.pk).update(approval_status="pending")
        r.refresh_from_db()
        approval.decide(r, r.host, "approved", "ok")
        r.refresh_from_db()
        return r

    def payload(self, **over):
        d = dict(full_name="Jane Doe", mobile="+91 98765 43210", email="jane@x.com", company="X", category="Business",
                 host=self.host.pk, department=self.dept.pk, purpose="Project discussion",
                 visit_date=(date.today() + timedelta(days=1)).isoformat(), expected_arrival="10:00",
                 expected_departure="11:00", companions="1", consent="on", action="submit")
        d.update(over)
        return d
