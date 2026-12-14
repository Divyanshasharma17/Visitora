import secrets
import string
from datetime import date, datetime
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db import models
from django.db.models import Q

APPROVAL_TRANSITIONS = {
    "draft": {"pending", "approved", "cancelled"},
    "pending": {"approved", "rejected", "cancelled"},
    "approved": {"cancelled"},
    "rejected": set(),
    "cancelled": set(),
}
VISIT_TRANSITIONS = {"scheduled": {"checked_in", "missed"}, "checked_in": {"checked_out"},
                     "checked_out": set(), "missed": set()}
APPROVAL_CHOICES = [(s, s.title()) for s in APPROVAL_TRANSITIONS]
VISIT_CHOICES = [(s, s.replace("_", " ").title()) for s in VISIT_TRANSITIONS]
PASS_CHOICES = [(s, s.title()) for s in ("active", "used", "revoked", "expired")]
User = settings.AUTH_USER_MODEL

DEFAULTS = {
    "org_name": "Acme Corporation",
    "require_approval": "1", "walkin_requires_approval": "1", "host_self_approve": "1",
    "receptionist_gate": "1",
    "registration_enabled": "1", "registration_requires_approval": "1",
    "categories": "Business,Interview,Vendor,Contractor,Delivery,Guest,Other",
    "retention_days": "365", "reminder_minutes": "60",
}


class Setting(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    value = models.TextField(default="")

    @staticmethod
    def get(key, default=None):
        row = Setting.objects.filter(pk=key).first()
        return row.value if row else DEFAULTS.get(key, default)

    @staticmethod
    def flag(key):
        return Setting.get(key) == "1"

    @staticmethod
    def put(key, value):
        Setting.objects.update_or_create(key=key, defaults={"value": str(value)})


class Visitor(models.Model):
    full_name = models.CharField(max_length=120, db_index=True)
    mobile = models.CharField(max_length=20, db_index=True)
    email = models.EmailField(blank=True)
    company = models.CharField(max_length=120, blank=True)
    photo_filename = models.CharField(max_length=80, blank=True)
    anonymized = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class VisitorRestriction(models.Model):
    """Watchlist entry - minimum data only. Matches warn, they never auto-deny."""
    LEVELS = [("watchlist", "Watchlist (warn & verify)"), ("blacklist", "Restricted (warn - supervisor review)")]
    full_name = models.CharField(max_length=120, db_index=True)
    mobile = models.CharField(max_length=20, blank=True, db_index=True)
    level = models.CharField(max_length=20, choices=LEVELS, default="watchlist")
    reason = models.TextField()
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    review_date = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True)
    last_reviewed_at = models.DateTimeField(null=True, blank=True)
    last_reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    review_note = models.TextField(blank=True)

    @staticmethod
    def matches(name, mobile):
        cond = Q(full_name__iexact=(name or "").strip())
        if mobile:
            cond |= Q(mobile=mobile)
        return list(VisitorRestriction.objects.filter(
            Q(review_date__isnull=True) | Q(review_date__gte=date.today()), active=True).filter(cond))


def new_request_no():
    alphabet = string.ascii_uppercase + string.digits
    while True:
        no = "VR-" + datetime.now().strftime("%y%m%d") + "-" + "".join(secrets.choice(alphabet) for _ in range(5))
        if not VisitRequest.objects.filter(request_no=no).exists():
            return no


class VisitRequest(models.Model):
    request_no = models.CharField(max_length=24, unique=True)
    visitor = models.ForeignKey(Visitor, on_delete=models.PROTECT, related_name="requests")
    host = models.ForeignKey(User, on_delete=models.PROTECT, related_name="hosted_visits")
    department = models.ForeignKey("accounts.Department", on_delete=models.PROTECT, related_name="visits")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="created_visits")
    category = models.CharField(max_length=40, db_index=True)
    purpose = models.TextField()
    visit_date = models.DateField(db_index=True)
    expected_arrival = models.TimeField()
    expected_departure = models.TimeField()
    companions = models.PositiveIntegerField(default=0)
    group_members = models.TextField(blank=True)
    vehicle_no = models.CharField(max_length=20, blank=True)
    document_ref = models.CharField(max_length=100, blank=True)
    is_walkin = models.BooleanField(default=False)
    consent = models.BooleanField(default=False)
    approval_status = models.CharField(max_length=20, choices=APPROVAL_CHOICES, default="draft", db_index=True)
    visit_status = models.CharField(max_length=20, choices=VISIT_CHOICES, default="scheduled", db_index=True)
    cancel_reason = models.CharField(max_length=255, blank=True)
    reminder_sent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def gate_pass(self):
        try:
            return self.pass_rel
        except ObjectDoesNotExist:
            return None

    @property
    def log(self):
        try:
            return self.log_rel
        except ObjectDoesNotExist:
            return None

    def can_transition(self, new):
        return new in APPROVAL_TRANSITIONS.get(self.approval_status, set())


class VisitApproval(models.Model):
    request = models.ForeignKey(VisitRequest, on_delete=models.CASCADE, related_name="approvals")
    approver = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    decision = models.CharField(max_length=20)
    comments = models.TextField(blank=True)
    decided_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["decided_at"]


class GatePass(models.Model):
    request = models.OneToOneField(VisitRequest, on_delete=models.CASCADE, related_name="pass_rel")
    pass_no = models.CharField(max_length=24, unique=True)
    nonce = models.CharField(max_length=64)
    token_hash = models.CharField(max_length=64, unique=True)   # sha256 of the QR token
    status = models.CharField(max_length=20, choices=PASS_CHOICES, default="active", db_index=True)
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField()
    issued_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    revoke_reason = models.CharField(max_length=255, blank=True)


class VisitLog(models.Model):
    """One entry/exit record per visit (unique request prevents duplicate check-in)."""
    request = models.OneToOneField(VisitRequest, on_delete=models.CASCADE, related_name="log_rel")
    gate_pass = models.ForeignKey(GatePass, null=True, on_delete=models.SET_NULL, related_name="+")
    entry_time = models.DateTimeField(null=True, db_index=True)
    exit_time = models.DateTimeField(null=True, blank=True)
    entry_guard = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    exit_guard = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    corrected_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    correction_reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def duration_minutes(self):
        if self.entry_time and self.exit_time:
            return int((self.exit_time - self.entry_time).total_seconds() // 60)
        return None


class Notification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    message = models.CharField(max_length=255)
    link = models.CharField(max_length=255, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class AuditLog(models.Model):
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    action = models.CharField(max_length=60, db_index=True)
    target_type = models.CharField(max_length=40, blank=True)
    target_id = models.PositiveIntegerField(null=True, blank=True)
    details = models.JSONField(null=True, blank=True)
    ip_address = models.CharField(max_length=45, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
