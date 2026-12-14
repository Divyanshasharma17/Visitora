from django.urls import path
from . import views_core as core, views_visitors as v, views_approvals as ap, views_gate as g, views_reports as r, views_manage as m

urlpatterns = [
    path("", core.dashboard, name="dashboard"),
    path("notifications/", core.notifications, name="notifications"),
    path("notifications/<int:pk>/open/", core.notification_open, name="notification_open"),
    path("notifications/read-all/", core.notifications_read_all, name="notifications_read_all"),
    path("api/notifications/count/", core.notif_count, name="notif_count"),

    path("visitors/", v.visitor_list, name="visitor_list"),
    path("visitors/new/", v.visitor_new, name="visitor_new"),
    path("visitors/walkin/", v.visitor_walkin, name="visitor_walkin"),
    path("visitors/expected/", v.visitor_expected, name="visitor_expected"),
    path("visitors/photo/<str:filename>/", v.visitor_photo, name="visitor_photo"),
    path("visitors/<int:pk>/", v.visitor_detail, name="visitor_detail"),
    path("visitors/<int:pk>/edit/", v.visitor_edit, name="visitor_edit"),
    path("visitors/<int:pk>/submit/", v.visitor_submit, name="visitor_submit"),
    path("visitors/<int:pk>/cancel/", v.visitor_cancel, name="visitor_cancel"),
    path("visitors/<int:pk>/pass/", v.pass_view, name="pass_view"),
    path("visitors/<int:pk>/pass/revoke/", v.pass_revoke, name="pass_revoke"),
    path("visitors/<int:pk>/pass/reissue/", v.pass_reissue, name="pass_reissue"),
    path("visitors/<int:pk>/pass/email/", v.pass_email, name="pass_email"),

    path("approvals/", ap.approval_inbox, name="approval_inbox"),
    path("approvals/<int:pk>/decide/", ap.approval_decide, name="approval_decide"),

    path("gate/verify/", g.gate_verify, name="gate_verify"),
    path("gate/lookup/", g.gate_lookup, name="gate_lookup"),
    path("gate/checkin/", g.gate_checkin, name="gate_checkin"),
    path("gate/checkout/", g.gate_checkout, name="gate_checkout"),
    path("gate/inside/", g.gate_inside, name="gate_inside"),
    path("gate/history/", g.gate_history, name="gate_history"),
    path("gate/correct/<int:pk>/", g.gate_correct, name="gate_correct"),
    path("gate/report/", g.gate_report, name="gate_report"),

    path("reports/", r.reports, name="reports"),
    path("manage/restrictions/", m.restrictions, name="restrictions"),
    path("manage/restrictions/<int:pk>/review/", m.restriction_review, name="restriction_review"),
    path("manage/settings/", m.site_settings, name="settings"),
    path("manage/audit/", m.audit_view, name="audit"),
]
