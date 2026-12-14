import re
import uuid
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.urls import reverse
from PIL import Image


def paginate(request, qs, per_page=12):
    pg = Paginator(qs, per_page).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    pg.qs = params.urlencode()
    return pg


def normalize_mobile(v):
    return re.sub(r"[\s-]", "", v or "")


def csv_safe(v):
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


def validate_photo(f):
    """Type, size and real-image check for uploaded photographs."""
    if not f:
        return
    ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
    if ext not in ("jpg", "jpeg", "png"):
        raise ValidationError("Photo must be a JPG or PNG image.")
    if f.size > 2 * 1024 * 1024:
        raise ValidationError("Photo must be smaller than 2 MB.")
    try:
        img = Image.open(f)
        fmt = img.format
        img.verify()
    except Exception:
        raise ValidationError("Uploaded file is not a valid image.")
    if fmt not in ("JPEG", "PNG"):
        raise ValidationError("Photo must be a JPG or PNG image.")
    f.seek(0)


def save_photo(f):
    if not f:
        return ""
    settings.UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    ext = "png" if f.name.lower().endswith("png") else "jpg"
    name = f"{uuid.uuid4().hex}.{ext}"
    with open(settings.UPLOAD_ROOT / name, "wb") as out:
        for chunk in f.chunks():
            out.write(chunk)
    return name


def link(name, *args, **kw):
    return reverse(name, args=args or None, kwargs=kw or None)
