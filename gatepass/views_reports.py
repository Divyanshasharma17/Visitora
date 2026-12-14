import csv
import io
from collections import OrderedDict
from datetime import date, timedelta
from django.db.models import Q
from django.http import HttpResponse, FileResponse
from django.shortcuts import render
from accounts.decorators import role_required
from accounts.models import User, Department
from .models import VisitRequest, Setting
from .services import audit
from .utils import csv_safe

REPORT_TYPES = OrderedDict([
    ("history", "Entry / Exit history"), ("daily", "Daily visitor report"), ("monthly", "Monthly visitor report"),
    ("department", "Department-wise"), ("host", "Host-wise"), ("category", "Visitor category"),
    ("inside", "Currently inside")])


def _agg(reqs, keyfn):
    out = OrderedDict()
    for r in reqs:
        row = out.setdefault(keyfn(r), [keyfn(r), 0, 0, 0, 0, 0, 0, 0])
        row[1] += 1
        row[2] += r.approval_status == "approved"
        row[3] += r.approval_status == "pending"
        row[4] += r.approval_status == "rejected"
        row[5] += r.approval_status == "cancelled"
        row[6] += r.visit_status in ("checked_in", "checked_out")
        row[7] += bool(r.is_walkin)
    return list(out.values())


def build(user, rtype, args):
    today = date.today()
    try:
        d_from = date.fromisoformat(args["from"]) if args.get("from") else today - timedelta(days=30)
        d_to = date.fromisoformat(args["to"]) if args.get("to") else today
    except ValueError:
        d_from, d_to = today - timedelta(days=30), today
    q = VisitRequest.objects.select_related("visitor", "host", "department", "log_rel")
    if user.role == "host":      # object-level: hosts only see their own data
        q = q.filter(Q(host=user) | Q(created_by=user))
    q = q.filter(visit_status="checked_in") if rtype == "inside" else q.filter(visit_date__gte=d_from, visit_date__lte=d_to)
    if args.get("department_id", "").isdigit():
        q = q.filter(department_id=int(args["department_id"]))
    if args.get("host_id", "").isdigit() and user.role != "host":
        q = q.filter(host_id=int(args["host_id"]))
    if args.get("category"):
        q = q.filter(category=args["category"])
    reqs = list(q.order_by("-visit_date", "expected_arrival"))
    if rtype in ("history", "inside"):
        cols = ["Request No", "Visitor", "Company", "Host", "Department", "Category", "Date", "Entry", "Exit", "Minutes"]
        rows = []
        for r in reqs:
            lg = r.log
            if rtype == "history" and not (lg and lg.entry_time):
                continue
            rows.append([r.request_no, r.visitor.full_name, r.visitor.company, r.host.name, r.department.name, r.category,
                         r.visit_date.isoformat(), lg.entry_time.strftime("%H:%M") if lg and lg.entry_time else "",
                         lg.exit_time.strftime("%H:%M") if lg and lg.exit_time else "",
                         lg.duration_minutes if lg and lg.duration_minutes is not None else ""])
        return cols, rows
    keyfns = {"daily": lambda r: r.visit_date.isoformat(), "monthly": lambda r: r.visit_date.strftime("%Y-%m"),
              "department": lambda r: r.department.name, "host": lambda r: r.host.name, "category": lambda r: r.category}
    first = {"daily": "Date", "monthly": "Month"}.get(rtype, rtype.capitalize())
    rows = _agg(reqs, keyfns[rtype])
    if rtype in ("daily", "monthly"):
        rows.sort(key=lambda x: x[0])
    return [first, "Total", "Approved", "Pending", "Rejected", "Cancelled", "Visited", "Walk-ins"], rows


@role_required("admin", "receptionist", "host", "guard")
def reports(request):
    user = request.user
    rtype = request.GET.get("type", "history")
    if rtype not in REPORT_TYPES:
        rtype = "history"
    if user.role == "guard":
        rtype = "inside"
    elif user.role == "host" and rtype == "host":
        rtype = "history"
    cols, rows = build(user, rtype, request.GET)
    fmt = request.GET.get("format")
    if fmt in ("csv", "xlsx"):
        audit.log("report_export", "Report", report=rtype, format=fmt, rows=len(rows))
        safe = [[csv_safe(c) for c in row] for row in rows]
        if fmt == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(cols)
            w.writerows(safe)
            resp = HttpResponse(buf.getvalue(), content_type="text/csv")
            resp["Content-Disposition"] = f"attachment; filename={rtype}_report.csv"
            return resp
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = rtype[:30]
        ws.append(cols)
        for row in safe:
            ws.append(row)
        bio = io.BytesIO()
        wb.save(bio)
        bio.seek(0)
        return FileResponse(bio, as_attachment=True, filename=f"{rtype}_report.xlsx")
    types = REPORT_TYPES
    if user.role == "guard":
        types = {"inside": REPORT_TYPES["inside"]}
    elif user.role == "host":
        types = {k: v for k, v in REPORT_TYPES.items() if k != "host"}
    return render(request, "reports/index.html", {
        "cols": cols, "rows": rows, "rtype": rtype, "types": types, "title": REPORT_TYPES[rtype],
        "departments": Department.objects.all(), "hosts": User.objects.filter(role__in=["host", "admin"]).order_by("name"),
        "categories": [c.strip() for c in Setting.get("categories").split(",") if c.strip()],
        "export_qs": request.GET.copy().urlencode()})
