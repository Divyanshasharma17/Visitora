from datetime import date, time, datetime, timedelta
from django.core.management.base import BaseCommand
from accounts.models import User, Department
from gatepass.models import Visitor, VisitRequest, VisitLog, VisitorRestriction, new_request_no
from gatepass.services import passes


class Command(BaseCommand):
    help = "Load sample development data (departments, demo users, visits)."

    def handle(self, *a, **k):
        if User.objects.exists():
            self.stdout.write("Database already has users - skipping seed.")
            return
        depts = {n: Department.objects.create(name=n, code=c) for n, c in
                 [("Human Resources", "HR"), ("Information Technology", "IT"), ("Finance", "FIN"),
                  ("Operations", "OPS"), ("Administration", "ADM")]}

        def mk(name, email, pw, role, dept, **kw):
            return User.objects.create_user(email=email, password=pw, name=name, role=role,
                                            department=depts.get(dept), is_staff=role == "admin", **kw)
        admin = mk("Asha Admin", "admin@vgp-demo.com", "Admin@123", "admin", "Administration")
        recep = mk("Ravi Reception", "reception@vgp-demo.com", "Recept@123", "receptionist", "Administration")
        hosts = [mk("Neha Sharma", "host1@vgp-demo.com", "Host@1234", "host", "Information Technology"),
                 mk("Karan Mehta", "host2@vgp-demo.com", "Host@1234", "host", "Human Resources"),
                 mk("Priya Nair", "host3@vgp-demo.com", "Host@1234", "host", "Finance")]
        guard = mk("Sunil Guard", "guard@vgp-demo.com", "Guard@123", "guard", None)
        people = [("Rahul Verma", "9820011111", "Tata Consulting", "Business"), ("Anita Desai", "9820022222", "Globex Ltd", "Interview"),
                  ("Mohan Patil", "9820033333", "FastFix Services", "Contractor"), ("Sara Khan", "9820044444", "Initech", "Vendor"),
                  ("Vikram Rao", "9820055555", "Umbrella Corp", "Guest")]
        visitors = [Visitor.objects.create(full_name=n, mobile=m, company=c) for n, m, c, _ in people]
        today = date.today()

        def add(i, off, approval, visit, inside=False, done=False, walkin=False):
            host = hosts[i % 3]
            r = VisitRequest.objects.create(
                request_no=new_request_no(), visitor=visitors[i % 5], host=host, department=host.department, created_by=recep,
                category=people[i % 5][3], purpose="Meeting / sample visit", visit_date=today + timedelta(days=off),
                expected_arrival=time(10, 0), expected_departure=time(12, 0), companions=i % 3, consent=True,
                approval_status=approval, visit_status=visit, is_walkin=walkin)
            if approval == "approved":
                gp = passes.issue(r)
                if inside or done:
                    st = datetime.combine(r.visit_date, time(10, 5))
                    VisitLog.objects.create(request=r, gate_pass=gp, entry_time=st, entry_guard=guard,
                                            exit_time=st + timedelta(hours=1, minutes=i * 7) if done else None)
                    if done:
                        gp.status = "used"
                        gp.save()
        for i, off in enumerate(range(-12, 0)):
            add(i, off, "approved", "checked_out", done=True)
        add(0, 0, "approved", "checked_in", inside=True)
        add(1, 0, "approved", "scheduled")
        add(2, 0, "pending", "scheduled")
        add(3, 1, "approved", "scheduled")
        add(4, 2, "pending", "scheduled")
        add(3, -1, "rejected", "scheduled")
        add(2, 0, "approved", "scheduled", walkin=True)
        VisitorRestriction.objects.create(full_name="Test Watchlist Person", mobile="9000000000", level="watchlist",
                                          reason="Sample entry (demo data)", created_by=admin, review_date=today + timedelta(days=90))
        self.stdout.write(self.style.SUCCESS(
            "Seed complete. Accounts:\n  admin@vgp-demo.com / Admin@123\n  reception@vgp-demo.com / Recept@123\n"
            "  host1@vgp-demo.com / Host@1234 (also host2, host3)\n  guard@vgp-demo.com / Guard@123"))
