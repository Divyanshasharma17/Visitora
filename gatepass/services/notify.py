import logging
from django.conf import settings
from django.core.mail import send_mail
from accounts.models import User
from ..models import Notification

logger = logging.getLogger(__name__)


def notify(user, message, link="", email=True):
    u = user if hasattr(user, "pk") else User.objects.filter(pk=user).first()
    if not u:
        return
    Notification.objects.create(user=u, message=message[:255], link=link or "")
    if email and getattr(settings, "EMAIL_HOST", "") and u.email:
        try:
            send_mail("Visitor & Gate Pass: notification", message, None, [u.email])
        except Exception as exc:      # email is optional; never break the workflow
            logger.warning("Email send failed: %s", exc)


def notify_roles(roles, message, link=""):
    for u in User.objects.filter(role__in=roles, is_active=True):
        notify(u, message, link)
