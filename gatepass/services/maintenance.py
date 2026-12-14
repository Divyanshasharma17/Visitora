import os
from datetime import date, datetime, timedelta
from django.conf import settings
from ..models import GatePass, VisitRequest, Visitor, Setting
from . import audit, notify
from ..utils import link


def run_maintenance():
    """Expire passes, mark missed visits, send reminders. Safe to call repeatedly."""
    now = datetime.now()
    stale = VisitRequest.objects.select_related("visitor", "host").filter(
        pass_rel__status="active", pass_rel__valid_until__lt=now, visit_status="scheduled", approval_status="approved")
    for req in list(stale):
        VisitRequest.objects.filter(pk=req.pk).update(visit_status="missed")
        GatePass.objects.filter(request=req).update(status="expired")
        notify.notify(req.host, f"Missed visit: {req.visitor.full_name} did not arrive ({req.request_no})",
                      link("visitor_detail", req.pk), email=False)
    minutes = int(Setting.get("reminder_minutes", "60") or 60)
    for req in VisitRequest.objects.select_related("visitor", "host").filter(
            visit_date=now.date(), approval_status="approved", visit_status="scheduled", reminder_sent=False):
        if timedelta(0) <= datetime.combine(req.visit_date, req.expected_arrival) - now <= timedelta(minutes=minutes):
            notify.notify(req.host, f"Upcoming visit at {req.expected_arrival:%H:%M}: {req.visitor.full_name}",
                          link("visitor_detail", req.pk))
            VisitRequest.objects.filter(pk=req.pk).update(reminder_sent=True)


def purge_old_records(days=None):
    """Retention policy: anonymise visitors whose last visit is older than N days."""
    days = days or int(Setting.get("retention_days", "365"))
    cutoff, count = date.today() - timedelta(days=days), 0
    for v in Visitor.objects.filter(anonymized=False):
        reqs = list(v.requests.all())
        if reqs and all(r.visit_date < cutoff for r in reqs):
            if v.photo_filename:
                try:
                    os.remove(settings.UPLOAD_ROOT / v.photo_filename)
                except OSError:
                    pass
            Visitor.objects.filter(pk=v.pk).update(full_name="Anonymized", mobile="0000000000", email="", company="",
                                                   photo_filename="", anonymized=True)
            VisitRequest.objects.filter(visitor=v).update(group_members="", vehicle_no="", document_ref="")
            count += 1
    audit.log("retention_purge", actor=None, anonymized=count, older_than_days=days)
    return count
