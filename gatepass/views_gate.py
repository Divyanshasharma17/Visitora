import json
from datetime import datetime
from django.contrib import messages
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST
from accounts.decorators import gate_required, role_required
from accounts.ratelimit import ratelimit
from .models import VisitRequest, VisitLog, GatePass
from .services import passes, gate, audit, notify
from .services.gate import GateError
from .utils import paginate


def _json(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return {}


@gate_required
def gate_verify(request):
    return render(request, "gate/verify.html")


def _describe(request, gp):
    req = gp.request
    if req.visit_status == "checked_in":
        action, ok, reason = "checkout", True, None
    else:
        ok, reason = passes.check_validity(gp)
        action = "checkin" if ok else None
    warnings = []
    for m in gate.restrictions_for(req.visitor):
        w = {"level": m.level, "note": "Possible match - verify identity before proceeding."}
        if request.user.role in ("admin", "guard"):
            w["reason"] = m.reason
        warnings.append(w)
    return {"ok": True, "pass_no": gp.pass_no, "pass_status": gp.status, "valid": ok, "reason": reason, "action": action,
            "visitor": req.visitor.full_name, "company": req.visitor.company or "-", "host": req.host.name,
            "department": req.department.name, "request_no": req.request_no,
            "visit_date": req.visit_date.strftime("%d %b %Y"),
            "window": f"{req.expected_arrival:%H:%M} - {req.expected_departure:%H:%M}",
            "companions": req.companions, "vehicle": req.vehicle_no or "-", "category": req.category,
            "photo": reverse("visitor_photo", args=[req.visitor.photo_filename]) if req.visitor.photo_filename else None,
            "visit_status": req.visit_status, "warnings": warnings}


@require_POST
@gate_required
@ratelimit("gate", 60, 60, json=True)
def gate_lookup(request):
    gp = passes.find_by_code(_json(request).get("code", ""))
    if not gp:
        audit.log("invalid_pass_scan", "GatePass")          # token is never stored
        return JsonResponse({"ok": False, "message": "Invalid pass. Not recognised."}, status=404)
    return JsonResponse(_describe(request, gp))


def _act(request, kind):
    data = _json(request)
    gp = GatePass.objects.select_related("request__visitor", "request__host").filter(
        pass_no=(data.get("pass_no") or "").upper()).first()
    if not gp:
        return JsonResponse({"ok": False, "message": "Invalid pass."}, status=404)
    try:
        if kind == "in":
            gate.check_in(gp, request.user, data.get("ack_note"))
            return JsonResponse({"ok": True, "message": f"Checked in: {gp.request.visitor.full_name}"})
        gate.check_out(gp, request.user)
        return JsonResponse({"ok": True, "message": f"Checked out: {gp.request.visitor.full_name}"})
    except GateError as e:
        return JsonResponse({"ok": False, "message": str(e), "code": e.code}, status=428 if e.code == "ack_required" else 409)


@require_POST
@gate_required
@ratelimit("gate", 60, 60, json=True)
def gate_checkin(request):
    return _act(request, "in")


@require_POST
@gate_required
@ratelimit("gate", 60, 60, json=True)
def gate_checkout(request):
    return _act(request, "out")


@gate_required
def gate_inside(request):
    rows = list(VisitRequest.objects.filter(visit_status="checked_in").select_related("visitor", "host", "pass_rel", "log_rel")
                .order_by("log_rel__entry_time"))
    now = datetime.now()
    overdue = {r.pk for r in rows if datetime.combine(r.visit_date, r.expected_departure) < now}
    return render(request, "gate/inside.html", {"rows": rows, "overdue": overdue})


@gate_required
def gate_history(request):
    q = VisitLog.objects.select_related("request__visitor", "entry_guard")
    term = request.GET.get("q", "").strip()
    if term:
        q = q.filter(Q(request__visitor__full_name__icontains=term) | Q(request__request_no__icontains=term))
    return render(request, "gate/history.html", {"pg": paginate(request, q.order_by("-entry_time"), 15)})


@require_POST
@role_required("admin")
def gate_correct(request, pk):
    req = get_object_or_404(VisitRequest, pk=pk)

    def parse(v):
        try:
            return datetime.strptime(v, "%Y-%m-%dT%H:%M") if v else None
        except ValueError:
            return None
    entry, exit_ = parse(request.POST.get("entry_time")), parse(request.POST.get("exit_time"))
    if request.POST.get("force_checkout"):
        exit_ = datetime.now()
    try:
        gate.correct(req, request.user, entry, exit_, request.POST.get("reason"))
        messages.success(request, "Correction saved and audited.")
    except GateError as e:
        messages.error(request, str(e))
    nxt = request.POST.get("next", "")
    return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "gate_history")


@require_POST
@gate_required
def gate_report(request):
    desc = (request.POST.get("description") or "").strip()
    if len(desc) < 5:
        messages.error(request, "Please describe the incident (min 5 characters).")
        return redirect("gate_verify")
    audit.log("suspicious_report", description=desc[:500])
    notify.notify_roles(["admin"], f"Security alert from {request.user.name}: {desc[:150]}", reverse("audit"))
    messages.success(request, "Incident reported to administrators.")
    return redirect("gate_verify")
