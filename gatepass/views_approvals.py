from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from accounts.decorators import role_required
from .models import VisitRequest
from .services import approval
from .services.approval import WorkflowError
from .utils import paginate


@role_required("host", "admin")
def approval_inbox(request):
    tab = request.GET.get("tab", "pending")
    q = VisitRequest.objects.select_related("visitor", "host")
    if request.user.role == "host":
        q = q.filter(host=request.user)
    q = q.filter(approval_status="pending").order_by("visit_date", "expected_arrival") if tab == "pending" else \
        q.filter(approval_status__in=["approved", "rejected"]).order_by("-updated_at")
    return render(request, "approvals/inbox.html", {"pg": paginate(request, q, 10), "tab": tab})


@require_POST
@role_required("host", "admin")
def approval_decide(request, pk):
    req = get_object_or_404(VisitRequest, pk=pk)
    if request.user.role == "host" and req.host_id != request.user.pk:
        raise PermissionDenied
    try:
        approval.decide(req, request.user, request.POST.get("decision"), request.POST.get("comments"))
        req.refresh_from_db()
        messages.success(request, f"Request {req.request_no} {req.approval_status}.")
    except WorkflowError as e:
        messages.error(request, str(e))
    nxt = request.POST.get("next", "")
    return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "approval_inbox")
