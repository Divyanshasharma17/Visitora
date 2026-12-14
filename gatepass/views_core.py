from collections import Counter
from datetime import date, datetime, time, timedelta
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from .models import VisitRequest, VisitLog, Notification
from .services.maintenance import run_maintenance


def scoped(user):
    q = VisitRequest.objects.all()
    if user.role == "host":
        q = q.filter(Q(host=user) | Q(created_by=user))
    return q


@login_required
def dashboard(request):
    run_maintenance()
    user, today = request.user, date.today()
    start_today = datetime.combine(today, time.min)
    base = scoped(user)
    logs = VisitLog.objects.filter(request__in=base)
    stats = {
        "total_today": logs.filter(entry_time__gte=start_today).count(),
        "expected": base.filter(visit_date=today, approval_status="approved").count(),
        "inside": base.filter(visit_status="checked_in").count(),
        "checked_out": logs.filter(exit_time__gte=start_today).count(),
        "pending": base.filter(approval_status="pending").count(),
        "rejected": base.filter(approval_status="rejected", visit_date__gte=today - timedelta(days=30)).count(),
    }
    valid = base.exclude(approval_status__in=["draft", "cancelled"])
    since = today - timedelta(days=13)
    c = Counter(valid.filter(visit_date__gte=since).values_list("visit_date", flat=True))
    daily = {"labels": [(since + timedelta(days=i)).strftime("%d %b") for i in range(14)],
             "data": [c.get(since + timedelta(days=i), 0) for i in range(14)]}
    m_start = (today.replace(day=1) - timedelta(days=150)).replace(day=1)
    mc = Counter(d.strftime("%Y-%m") for d in valid.filter(visit_date__gte=m_start).values_list("visit_date", flat=True))
    months, y, m = [], today.year, today.month
    for _ in range(6):
        months.append(f"{y}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    months.reverse()
    monthly = {"labels": months, "data": [mc.get(k, 0) for k in months]}
    dc = Counter(valid.filter(visit_date__gte=today - timedelta(days=30)).values_list("department__name", flat=True))
    dept = {"labels": list(dc.keys()), "data": list(dc.values())}
    pending_for_me = []
    if user.role in ("host", "admin"):
        q = VisitRequest.objects.filter(approval_status="pending")
        if user.role == "host":
            q = q.filter(host=user)
        pending_for_me = list(q.order_by("visit_date")[:5])
    return render(request, "dashboard/index.html", {
        "stats": stats, "daily": daily, "monthly": monthly, "dept": dept, "pending_for_me": pending_for_me,
        "recent": base.select_related("visitor", "host").order_by("-created_at")[:8],
        "recent_logs": logs.select_related("request__visitor", "request__host").order_by("-created_at")[:6]})


@login_required
def notifications(request):
    from .utils import paginate
    pg = paginate(request, Notification.objects.filter(user=request.user).order_by("-created_at"), 20)
    return render(request, "dashboard/notifications.html", {"pg": pg})


@login_required
def notification_open(request, pk):
    n = get_object_or_404(Notification, pk=pk, user=request.user)
    n.is_read = True
    n.save(update_fields=["is_read"])
    return redirect(n.link if n.link.startswith("/") else "notifications")


@require_POST
@login_required
def notifications_read_all(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    ref = request.META.get("HTTP_REFERER", "")
    return redirect(ref if ref.startswith(("/", request.build_absolute_uri("/"))) else "notifications")


@login_required
def notif_count(request):
    return JsonResponse({"count": Notification.objects.filter(user=request.user, is_read=False).count()})
