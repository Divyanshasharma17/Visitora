from datetime import date, datetime
from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from accounts.decorators import role_required
from .forms import RestrictionForm, SettingsForm
from .models import VisitorRestriction, Setting, AuditLog
from .services import audit
from .utils import paginate, normalize_mobile


@role_required("admin")
def restrictions(request):
    form = RestrictionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        r = form.save(commit=False)
        r.mobile, r.created_by = normalize_mobile(r.mobile), request.user
        r.save()
        audit.log("restriction_created", "VisitorRestriction", r.pk, level=r.level)
        messages.success(request, "Restriction recorded.")
        return redirect("restrictions")
    rows = VisitorRestriction.objects.order_by("-active", "-created_at")
    return render(request, "manage/restrictions.html", {"form": form, "rows": rows, "today": date.today()})


@require_POST
@role_required("admin")
def restriction_review(request, pk):
    r = get_object_or_404(VisitorRestriction, pk=pk)
    action, note = request.POST.get("action"), (request.POST.get("note") or "").strip()
    if len(note) < 5:
        messages.error(request, "A review note is required.")
        return redirect("restrictions")
    r.last_reviewed_at, r.last_reviewed_by, r.review_note = datetime.now(), request.user, note
    if action == "lift":
        r.active = False
    elif action == "extend":
        try:
            r.review_date = date.fromisoformat(request.POST.get("review_date", ""))
        except ValueError:
            messages.error(request, "Provide a valid new review date.")
            return redirect("restrictions")
    r.save()
    audit.log("restriction_reviewed", "VisitorRestriction", r.pk, decision=action, note=note[:200])
    messages.success(request, "Review recorded.")
    return redirect("restrictions")


@role_required("admin")
def site_settings(request):
    keys = ["org_name", "categories", "retention_days", "reminder_minutes"] + SettingsForm.FLAGS
    initial = {k: (Setting.flag(k) if k in SettingsForm.FLAGS else Setting.get(k)) for k in keys}
    form = SettingsForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        for k in keys:
            v = form.cleaned_data[k]
            Setting.put(k, ("1" if v else "0") if k in SettingsForm.FLAGS else v)
        audit.log("settings_changed", "Setting")
        messages.success(request, "Settings saved.")
        return redirect("settings")
    return render(request, "manage/form.html", {"form": form, "title": "System Settings", "back": None})


@role_required("admin")
def audit_view(request):
    q = AuditLog.objects.select_related("actor")
    action, term = request.GET.get("action", ""), request.GET.get("q", "").strip()
    if action:
        q = q.filter(action=action)
    if term:
        q = q.filter(actor__name__icontains=term)
    actions = AuditLog.objects.values_list("action", flat=True).distinct().order_by("action")
    return render(request, "manage/audit.html", {"pg": paginate(request, q.order_by("-created_at"), 25), "actions": actions})
