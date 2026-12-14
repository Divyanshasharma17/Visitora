from django import template
from django.utils.html import format_html

register = template.Library()
COLORS = {"draft": "secondary", "pending": "warning text-dark", "approved": "success", "rejected": "danger",
          "cancelled": "dark", "scheduled": "info text-dark", "checked_in": "primary", "checked_out": "success",
          "missed": "danger", "active": "success", "used": "secondary", "revoked": "danger", "expired": "dark",
          "watchlist": "warning text-dark", "blacklist": "danger"}


@register.simple_tag
def badge(status):
    return format_html('<span class="badge bg-{}">{}</span>', COLORS.get(status, "secondary"),
                       str(status).replace("_", " ").title())


@register.filter
def make_list_words(s):
    return s.split()


@register.filter
def nice(s):
    return str(s).replace("_", " ").title()
