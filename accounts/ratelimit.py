from functools import wraps
from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse


def client_ip(request):
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    return fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR", "")


def ratelimit(key, limit, seconds, methods=("POST",), json=False):
    def deco(f):
        @wraps(f)
        def wrapper(request, *a, **k):
            if getattr(settings, "RATELIMIT_ENABLED", True) and request.method in methods:
                ck = f"rl:{key}:{client_ip(request)}"
                if cache.add(ck, 1, seconds):
                    n = 1
                else:
                    try:
                        n = cache.incr(ck)
                    except ValueError:
                        cache.set(ck, 1, seconds)
                        n = 1
                if n > limit:
                    if json:
                        return JsonResponse({"ok": False, "message": "Too many requests. Slow down."}, status=429)
                    return HttpResponse("Too many requests. Please try again later.", status=429)
            return f(request, *a, **k)
        return wrapper
    return deco
