from django.db import transaction
from ..models import VisitRequest, VisitApproval, Setting, APPROVAL_TRANSITIONS
from . import audit, notify, passes
from ..utils import link


class WorkflowError(Exception):
    pass


def _transition(req, frm, to):
    """Atomic conditional state change - prevents duplicate approval actions."""
    if to not in APPROVAL_TRANSITIONS.get(frm, set()):
        raise WorkflowError(f"Invalid transition {frm} -> {to}")
    n = VisitRequest.objects.filter(pk=req.pk, approval_status=frm).update(approval_status=to)
    if n != 1:
        raise WorkflowError("This request has already been processed.")
    req.refresh_from_db()


def _needs_approval(req):
    if not Setting.flag("require_approval"):
        return False
    if req.is_walkin and not Setting.flag("walkin_requires_approval"):
        return False
    if req.created_by_id == req.host_id and Setting.flag("host_self_approve"):
        return False
    return True


def _approve(req, approver, comments):
    VisitApproval.objects.create(request=req, approver=approver, decision="approved", comments=comments)
    gp = passes.issue(req)
    audit.log("pass_generated", "GatePass", gp.pk, request_no=req.request_no)
    return gp


@transaction.atomic
def submit(req, actor):
    if req.approval_status != "draft":
        raise WorkflowError("Only draft requests can be submitted.")
    if _needs_approval(req):
        _transition(req, "draft", "pending")
        audit.log("request_submitted", "VisitRequest", req.pk, actor=actor)
        notify.notify(req.host, f"Approval needed: {req.visitor.full_name} on {req.visit_date:%d %b} ({req.request_no})",
                      link("approval_inbox"))
    else:
        _transition(req, "draft", "approved")
        _approve(req, None, "Auto-approved by policy")
        audit.log("request_auto_approved", "VisitRequest", req.pk, actor=actor)
        notify.notify(req.host, f"Visit approved: {req.visitor.full_name} on {req.visit_date:%d %b}",
                      link("visitor_detail", req.pk), email=False)


@transaction.atomic
def decide(req, user, decision, comments=""):
    if decision not in ("approved", "rejected"):
        raise WorkflowError("Invalid decision.")
    if user.role != "admin" and req.host_id != user.pk:
        raise WorkflowError("Only the host can decide on this request.")
    comments = (comments or "").strip()
    if decision == "rejected" and len(comments) < 3:
        raise WorkflowError("Please provide a reason for rejection.")
    _transition(req, "pending", decision)
    if decision == "approved":
        _approve(req, user, comments)
    else:
        VisitApproval.objects.create(request=req, approver=user, decision="rejected", comments=comments)
    audit.log(f"request_{decision}", "VisitRequest", req.pk, actor=user)
    lnk = link("visitor_detail", req.pk)
    msg = f"Visit {decision}: {req.visitor.full_name} on {req.visit_date:%d %b} ({req.request_no})"
    notify.notify(req.created_by, msg, lnk)
    if req.created_by_id != req.host_id:
        notify.notify_roles(["receptionist"], msg, lnk)


@transaction.atomic
def cancel(req, user, reason=""):
    if req.visit_status != "scheduled":
        raise WorkflowError("A visit in progress or completed cannot be cancelled.")
    if not req.can_transition("cancelled"):
        raise WorkflowError(f"A {req.approval_status} request cannot be cancelled.")
    _transition(req, req.approval_status, "cancelled")
    req.cancel_reason = (reason or "")[:255]
    req.save(update_fields=["cancel_reason"])
    gp = req.gate_pass
    if gp:
        passes.revoke(gp, user, "Visit cancelled")
        audit.log("pass_revoked", "GatePass", gp.pk, actor=user, reason="cancelled")
    audit.log("request_cancelled", "VisitRequest", req.pk, actor=user)
    notify.notify(req.host, f"Visit cancelled: {req.visitor.full_name} ({req.request_no})", link("visitor_detail", req.pk), email=False)
