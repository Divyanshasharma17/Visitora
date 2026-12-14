from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse


def role_required(*roles):
    def deco(f):
        @wraps(f)
        @login_required
        def wrapper(request, *a, **k):
            if request.user.role not in roles:
                if request.path.startswith("/gate/") and request.method == "POST":
                    return JsonResponse({"ok": False, "message": "Forbidden"}, status=403)
                raise PermissionDenied
            return f(request, *a, **k)
        return wrapper
    return deco


def gate_required(f):
    """Guards and admins always; receptionists only when enabled in settings."""
    @wraps(f)
    @login_required
    def wrapper(request, *a, **k):
        from gatepass.models import Setting
        r = request.user.role
        if r in ("admin", "guard") or (r == "receptionist" and Setting.flag("receptionist_gate")):
            return f(request, *a, **k)
        if request.path.startswith("/gate/") and request.method == "POST":
            return JsonResponse({"ok": False, "message": "Forbidden"}, status=403)
        raise PermissionDenied
    return wrapper
