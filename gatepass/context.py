def globals(request):
    from .models import Notification, Setting
    ctx = {"org_name": Setting.get("org_name", "Visitor & Gate Pass"), "unread_count": 0, "recent_notifications": [],
           "gate_allowed": Setting.flag("receptionist_gate"), "registration_enabled": Setting.flag("registration_enabled")}
    u = getattr(request, "user", None)
    if u is not None and u.is_authenticated:
        qs = Notification.objects.filter(user=u)
        ctx["unread_count"] = qs.filter(is_read=False).count()
        ctx["recent_notifications"] = list(qs.order_by("-created_at")[:6])
    return ctx
