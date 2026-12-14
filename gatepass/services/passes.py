import base64
import hashlib
import hmac
import io
import secrets
import string
from datetime import datetime, time
import qrcode
from django.conf import settings
from ..models import GatePass


def _derive(pass_no, nonce):
    key = settings.SECRET_KEY.encode()
    return base64.urlsafe_b64encode(hmac.new(key, f"{pass_no}:{nonce}".encode(), hashlib.sha256).digest()).decode().rstrip("=")


def hash_token(t):
    return hashlib.sha256(t.encode()).hexdigest()


def token_for(gp):
    return _derive(gp.pass_no, gp.nonce)


def _new_no():
    alphabet = string.ascii_uppercase + string.digits
    while True:
        no = "GP-" + datetime.now().strftime("%y%m%d") + "-" + "".join(secrets.choice(alphabet) for _ in range(6))
        if not GatePass.objects.filter(pass_no=no).exists():
            return no


def issue(req):
    no, nonce = _new_no(), secrets.token_hex(16)
    return GatePass.objects.create(
        request=req, pass_no=no, nonce=nonce, token_hash=hash_token(_derive(no, nonce)),
        valid_from=datetime.combine(req.visit_date, time.min), valid_until=datetime.combine(req.visit_date, time(23, 59, 59)))


def rotate(gp):
    gp.nonce = secrets.token_hex(16)
    gp.token_hash = hash_token(token_for(gp))
    gp.save(update_fields=["nonce", "token_hash"])


def revoke(gp, user, reason):
    if gp.status in ("revoked", "used"):
        return False
    gp.status, gp.revoked_at = "revoked", datetime.now()
    gp.revoked_by = user if getattr(user, "pk", None) else None
    gp.revoke_reason = (reason or "")[:255]
    gp.save()
    return True


def find_by_code(code):
    code = (code or "").strip()
    qs = GatePass.objects.select_related("request__visitor", "request__host", "request__department")
    if code.upper().startswith("GP-"):
        return qs.filter(pass_no=code.upper()).first()
    return qs.filter(token_hash=hash_token(code)).first()


def check_validity(gp, now=None):
    now, req = now or datetime.now(), gp.request
    if gp.status == "revoked":
        return False, "Pass has been revoked"
    if gp.status == "used":
        return False, "Pass already used - visit completed"
    if gp.status == "expired":
        return False, "Pass has expired"
    if req.approval_status != "approved":
        return False, f"Visit request is {req.approval_status}"
    if req.visit_status == "checked_out":
        return False, "Visit already completed"
    if req.visit_status == "missed":
        return False, "Visit was marked as missed"
    if now < gp.valid_from:
        return False, f"Pass is not valid before {req.visit_date.strftime('%d %b %Y')}"
    if now > gp.valid_until:
        return False, "Pass has expired"
    return True, None


def qr_png_bytes(gp):
    buf = io.BytesIO()
    qrcode.make(token_for(gp), box_size=8, border=2).save(buf, format="PNG")   # token only - no personal data
    return buf.getvalue()


def qr_data_uri(gp):
    return "data:image/png;base64," + base64.b64encode(qr_png_bytes(gp)).decode()
