from ..middleware import get_request
from ..models import AuditLog
from accounts.ratelimit import client_ip


def log(action, target_type="", target_id=None, actor=None, **details):
    """Write an audit entry. Never pass passwords, QR tokens or unnecessary personal data."""
    req = get_request()
    if actor is None and req is not None and getattr(req, "user", None) is not None and req.user.is_authenticated:
        actor = req.user
    clean = {k: (v if isinstance(v, (int, float, bool, type(None))) else str(v)) for k, v in details.items()}
    AuditLog.objects.create(actor=actor if getattr(actor, "pk", None) else None, action=action,
                            target_type=target_type or "", target_id=target_id, details=clean or None,
                            ip_address=client_ip(req) if req else "")
