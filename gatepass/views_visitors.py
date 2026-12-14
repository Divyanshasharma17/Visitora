import re
from datetime import date, datetime, timedelta
from django.contrib import messages
from django.core.mail import EmailMessage
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.core.exceptions import PermissionDenied
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from accounts.decorators import role_required
from .forms import VisitRequestForm
from .models import Visitor, VisitRequest, VisitorRestriction, new_request_no
from .services import approval, passes, audit
from .services.approval import WorkflowError
from .utils import normalize_mobile, save_photo, paginate
from .views_core import scoped

STAFF = ("admin", "receptionist", "host")


def _get_req(request, pk):
    req = get_object_or_404(VisitRequest.objects.select_related("visitor", "host", "department", "created_by"), pk=pk)
    if request.user.role == "host" and request.user.pk not in (req.host_id, req.created_by_id):
        raise PermissionDenied          # object-level permission
    return req


def _duplicate(visitor, host, visit_date, arrival, departure, exclude=None):
    q = VisitRequest.objects.filter(visitor=visitor, host=host, visit_date=visit_date,
                                    approval_status__in=["draft", "pending", "approved"],
                                    expected_arrival__lt=departure, expected_departure__gt=arrival)
    if exclude:
        q = q.exclude(pk=exclude)
    return q.first()


def _save(request, form, req=None, walkin=False):
    d, user = form.cleaned_data, request.user
    mobile = normalize_mobile(d["mobile"])
    with transaction.atomic():
        visitor = Visitor.objects.filter(mobile=mobile, full_name__iexact=d["full_name"].strip(), anonymized=False).first()
        if not visitor:
            visitor = Visitor(full_name=d["full_name"].strip(), mobile=mobile)
        visitor.email = d["email"] or visitor.email
        visitor.company = d["company"] or visitor.company
        dup = _duplicate(visitor, d["host"], d["visit_date"], d["expected_arrival"], d["expected_departure"], req.pk if req else None) \
            if visitor.pk else None
        if dup:
            form.add_error(None, f"Duplicate booking: this visitor already has request {dup.request_no} with this host in that time slot.")
            return None
        if d.get("photo"):
            visitor.photo_filename = save_photo(d["photo"])
        visitor.save()
        is_new = req is None
        req = req or VisitRequest(request_no=new_request_no(), created_by=user, is_walkin=walkin)
        req.visitor, req.host, req.department = visitor, d["host"], d["department"]
        req.category, req.purpose, req.visit_date = d["category"], d["purpose"].strip(), d["visit_date"]
        req.expected_arrival, req.expected_departure = d["expected_arrival"], d["expected_departure"]
        req.companions, req.group_members = d["companions"] or 0, (d["group_members"] or "").strip()
        req.vehicle_no, req.document_ref = (d["vehicle_no"] or "").strip().upper(), (d["document_ref"] or "").strip()
        req.consent = True
        req.save()
        audit.log("visitor_created" if is_new else "visitor_edited", "VisitRequest", req.pk, request_no=req.request_no, walkin=walkin)
    if user.role in ("admin", "receptionist") and VisitorRestriction.matches(visitor.full_name, visitor.mobile):
        messages.warning(request, "Notice: this visitor is a possible match on a restriction list. Security will verify identity at the gate.")
    return req


def _form_page(request, form, title, walkin=False):
    return render(request, "visitors/form.html", {"form": form, "title": title, "walkin": walkin})


@role_required(*STAFF)
def visitor_list(request):
    q = scoped(request.user).select_related("visitor", "host", "department")
    term, status = request.GET.get("q", "").strip(), request.GET.get("status", "")
    if term:
        q = q.filter(Q(visitor__full_name__icontains=term) | Q(visitor__mobile__icontains=term) |
                     Q(visitor__company__icontains=term) | Q(request_no__icontains=term))
    if status in ("draft", "pending", "approved", "rejected", "cancelled"):
        q = q.filter(approval_status=status)
    elif status in ("scheduled", "checked_in", "checked_out", "missed"):
        q = q.filter(visit_status=status)
    for key, lookup in (("from", "visit_date__gte"), ("to", "visit_date__lte")):
        try:
            if request.GET.get(key):
                q = q.filter(**{lookup: date.fromisoformat(request.GET[key])})
        except ValueError:
            pass
    return render(request, "visitors/list.html", {"pg": paginate(request, q.order_by("-visit_date", "-created_at"), 12)})


@role_required(*STAFF)
def visitor_expected(request):
    q = scoped(request.user).select_related("visitor", "host").filter(
        visit_date__gte=date.today(), approval_status__in=["pending", "approved"], visit_status="scheduled") \
        .order_by("visit_date", "expected_arrival")
    return render(request, "visitors/expected.html", {"pg": paginate(request, q, 12)})


@role_required(*STAFF)
def visitor_new(request):
    initial = {"visit_date": date.today(), "companions": 0}
    if request.user.role == "host":
        initial.update(host=request.user, department=request.user.department_id)
    form = VisitRequestForm(request.POST or None, request.FILES or None, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        req = _save(request, form)
        if req:
            if request.POST.get("action") == "submit":
                try:
                    approval.submit(req, request.user)
                    messages.success(request, f"Request {req.request_no} submitted.")
                except WorkflowError as e:
                    messages.error(request, str(e))
            else:
                messages.success(request, f"Draft {req.request_no} saved.")
            return redirect("visitor_detail", pk=req.pk)
    return _form_page(request, form, "Register Visitor")


@role_required("admin", "receptionist")
def visitor_walkin(request):
    now = datetime.now()
    end = now + timedelta(hours=2)
    initial = {"visit_date": date.today(), "expected_arrival": now.strftime("%H:%M"), "companions": 0,
               "expected_departure": end.strftime("%H:%M") if end.date() == now.date() else "23:59"}
    form = VisitRequestForm(request.POST or None, request.FILES or None, user=request.user, walkin=True, initial=initial)
    if request.method == "POST" and form.is_valid():
        req = _save(request, form, walkin=True)
        if req:
            try:
                approval.submit(req, request.user)
                messages.success(request, f"Walk-in {req.request_no} registered.")
            except WorkflowError as e:
                messages.error(request, str(e))
            return redirect("visitor_detail", pk=req.pk)
    return _form_page(request, form, "Walk-in Registration", walkin=True)


@role_required(*STAFF)
def visitor_detail(request, pk):
    return render(request, "visitors/detail.html", {"req": _get_req(request, pk)})


@role_required(*STAFF)
def visitor_edit(request, pk):
    req = _get_req(request, pk)
    if req.approval_status not in ("draft", "pending"):
        messages.warning(request, "Only draft or pending requests can be edited. Cancel and re-register instead.")
        return redirect("visitor_detail", pk=req.pk)
    initial = dict(full_name=req.visitor.full_name, mobile=req.visitor.mobile, email=req.visitor.email,
                   company=req.visitor.company, category=req.category, host=req.host_id, department=req.department_id,
                   purpose=req.purpose, visit_date=req.visit_date, expected_arrival=req.expected_arrival,
                   expected_departure=req.expected_departure, companions=req.companions,
                   group_members=req.group_members, vehicle_no=req.vehicle_no, document_ref=req.document_ref)
    form = VisitRequestForm(request.POST or None, request.FILES or None, user=request.user, walkin=req.is_walkin, initial=initial)
    if request.method == "POST" and form.is_valid():
        if _save(request, form, req=req, walkin=req.is_walkin):
            messages.success(request, "Request updated.")
            return redirect("visitor_detail", pk=req.pk)
    return _form_page(request, form, f"Edit {req.request_no}", walkin=req.is_walkin)


@require_POST
@role_required(*STAFF)
def visitor_submit(request, pk):
    req = _get_req(request, pk)
    try:
        approval.submit(req, request.user)
        messages.success(request, "Request submitted.")
    except WorkflowError as e:
        messages.error(request, str(e))
    return redirect("visitor_detail", pk=req.pk)


@require_POST
@role_required(*STAFF)
def visitor_cancel(request, pk):
    req = _get_req(request, pk)
    try:
        approval.cancel(req, request.user, request.POST.get("reason", ""))
        messages.success(request, "Request cancelled and pass revoked.")
    except WorkflowError as e:
        messages.error(request, str(e))
    return redirect("visitor_detail", pk=req.pk)


@role_required(*STAFF)
def pass_view(request, pk):
    req = _get_req(request, pk)
    gp = req.gate_pass
    if not gp:
        messages.warning(request, "No gate pass exists for this request (approval required).")
        return redirect("visitor_detail", pk=req.pk)
    return render(request, "visitors/pass.html", {"req": req, "gp": gp, "qr": passes.qr_data_uri(gp) if gp.status == "active" else None})


@require_POST
@role_required(*STAFF)
def pass_revoke(request, pk):
    req = _get_req(request, pk)
    reason, gp = request.POST.get("reason", "").strip(), req.gate_pass
    if len(reason) < 3:
        messages.error(request, "A reason is required to revoke a pass.")
    elif gp and req.visit_status == "scheduled" and passes.revoke(gp, request.user, reason):
        audit.log("pass_revoked", "GatePass", gp.pk, reason=reason[:200])
        messages.success(request, "Pass revoked.")
    else:
        messages.error(request, "This pass cannot be revoked.")
    return redirect("pass_view", pk=req.pk)


@require_POST
@role_required("admin", "receptionist")
def pass_reissue(request, pk):
    req = _get_req(request, pk)
    gp = req.gate_pass
    if gp and gp.status == "active" and req.visit_status == "scheduled":
        passes.rotate(gp)
        audit.log("pass_reissued", "GatePass", gp.pk)
        messages.success(request, "New QR code issued. Previously shared QR codes no longer work.")
    else:
        messages.error(request, "Only active, unused passes can be reissued.")
    return redirect("pass_view", pk=req.pk)


@require_POST
@role_required(*STAFF)
def pass_email(request, pk):
    req = _get_req(request, pk)
    gp = req.gate_pass
    if not (gp and gp.status == "active"):
        messages.error(request, "No active pass to send.")
    elif not req.visitor.email:
        messages.warning(request, "Visitor has no email address.")
    elif not getattr(settings, "EMAIL_HOST", ""):
        messages.warning(request, "Email is not configured on this server. Print the pass instead.")
    else:
        try:
            m = EmailMessage(f"Your visitor gate pass {gp.pass_no}",
                             f"Dear {req.visitor.full_name},\n\nYour visit on {req.visit_date:%d %b %Y} is approved. "
                             f"Show the attached QR code at the gate. Pass: {gp.pass_no}", to=[req.visitor.email])
            m.attach(f"{gp.pass_no}.png", passes.qr_png_bytes(gp), "image/png")
            m.send()
            audit.log("pass_emailed", "GatePass", gp.pk)
            messages.success(request, "Pass emailed to visitor.")
        except Exception:
            messages.error(request, "Could not send email.")
    return redirect("pass_view", pk=req.pk)


@role_required("admin", "receptionist", "guard", "host")
def visitor_photo(request, filename):
    if not re.fullmatch(r"[0-9a-f]{32}\.(jpg|png)", filename):
        raise Http404
    v = get_object_or_404(Visitor, photo_filename=filename)
    if request.user.role == "host" and not VisitRequest.objects.filter(
            Q(host=request.user) | Q(created_by=request.user), visitor=v).exists():
        raise PermissionDenied
    path = settings.UPLOAD_ROOT / filename
    if not path.exists():
        raise Http404
    return FileResponse(open(path, "rb"))
