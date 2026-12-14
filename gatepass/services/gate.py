from datetime import datetime
from django.db import IntegrityError, transaction
from ..models import VisitRequest, VisitLog, GatePass, VisitorRestriction
from . import audit, notify
from .passes import check_validity
from ..utils import link


class GateError(Exception):
    def __init__(self, message, code="denied"):
        super().__init__(message)
        self.code = code


def restrictions_for(visitor):
    return VisitorRestriction.matches(visitor.full_name, visitor.mobile)


def _deny(gp, guard, reason):
    audit.log("gate_denied", "GatePass", gp.pk, actor=guard, reason=reason, pass_no=gp.pass_no)
    raise GateError(reason)


def check_in(gp, guard, ack_note=None):
    req, now = gp.request, datetime.now()
    if req.visit_status == "checked_in":
        _deny(gp, guard, "Duplicate check-in: visitor is already inside")
    ok, reason = check_validity(gp, now)
    if not ok:
        _deny(gp, guard, reason)
    matches = restrictions_for(req.visitor)
    if matches and not (ack_note and len(ack_note.strip()) >= 5):
        raise GateError("Possible watchlist match - verify identity and enter a note to proceed.", "ack_required")
    try:
        with transaction.atomic():
            # Atomic claim: only one concurrent request can flip scheduled -> checked_in
            n = VisitRequest.objects.filter(pk=req.pk, visit_status="scheduled", approval_status="approved") \
                .update(visit_status="checked_in")
            if n != 1:
                raise GateError("Duplicate or concurrent check-in rejected")
            entry = VisitLog.objects.create(request_id=req.pk, gate_pass=gp, entry_time=now, entry_guard=guard)
    except IntegrityError:
        raise GateError("Duplicate check-in rejected")
    audit.log("gate_entry", "VisitRequest", req.pk, actor=guard, pass_no=gp.pass_no)
    if matches:
        audit.log("restriction_override", "VisitRequest", req.pk, actor=guard, note=ack_note.strip()[:200],
                  levels=",".join(m.level for m in matches))
    msg = f"Visitor arrived: {req.visitor.full_name} ({req.request_no})"
    notify.notify(req.host, msg, link("visitor_detail", req.pk))
    if req.created_by_id != req.host_id:
        notify.notify(req.created_by, msg, link("visitor_detail", req.pk), email=False)
    return entry


def check_out(gp, guard):
    req, now = gp.request, datetime.now()
    if req.visit_status == "checked_out":
        _deny(gp, guard, "Duplicate check-out: visitor already checked out")
    if req.visit_status != "checked_in":
        _deny(gp, guard, "Visitor has not checked in")
    with transaction.atomic():
        n = VisitRequest.objects.filter(pk=req.pk, visit_status="checked_in").update(visit_status="checked_out")
        if n != 1:
            raise GateError("Duplicate or concurrent check-out rejected")
        VisitLog.objects.filter(request_id=req.pk).update(exit_time=now, exit_guard=guard)
        GatePass.objects.filter(pk=gp.pk).update(status="used")
    audit.log("gate_exit", "VisitRequest", req.pk, actor=guard, pass_no=gp.pass_no)
    notify.notify(req.host, f"Visitor checked out: {req.visitor.full_name} ({req.request_no})",
                  link("visitor_detail", req.pk), email=False)


@transaction.atomic
def correct(req, admin, entry_time=None, exit_time=None, reason=""):
    """Authorised correction - mandatory reason + audit trail."""
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise GateError("A reason (min 5 characters) is required for corrections.")
    log = req.log
    old = {"entry": str(log.entry_time) if log else None, "exit": str(log.exit_time) if log else None}
    if not log:
        if not entry_time:
            raise GateError("Entry time is required to create a record.")
        log = VisitLog(request=req, gate_pass=req.gate_pass, entry_time=entry_time)
    if entry_time:
        log.entry_time = entry_time
    if exit_time:
        if log.entry_time and exit_time < log.entry_time:
            raise GateError("Exit time cannot be before entry time.")
        log.exit_time = exit_time
        req.visit_status = "checked_out"
        if req.gate_pass and req.gate_pass.status == "active":
            GatePass.objects.filter(pk=req.gate_pass.pk).update(status="used")
    elif req.visit_status == "scheduled":
        req.visit_status = "checked_in"
    log.corrected_by, log.correction_reason = admin, reason[:255]
    log.save()
    req.save(update_fields=["visit_status"])
    audit.log("gate_correction", "VisitRequest", req.pk, actor=admin, reason=reason[:200], old=str(old),
              new=str({"entry": str(log.entry_time), "exit": str(log.exit_time)}))
