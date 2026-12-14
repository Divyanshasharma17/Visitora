from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver
from .services import audit


@receiver(user_logged_in)
def on_login(sender, request, user, **kw):
    audit.log("login", "User", user.pk, actor=user)


@receiver(user_login_failed)
def on_login_failed(sender, credentials=None, request=None, **kw):
    audit.log("login_failed", "User", None, actor=None)   # never log submitted credentials
