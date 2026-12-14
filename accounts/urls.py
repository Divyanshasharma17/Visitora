from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy
from . import views
from .ratelimit import ratelimit

urlpatterns = [
    path("login/", views.SignInView.as_view(), name="login"),
    path("logout/", views.sign_out, name="logout"),
    path("register/", views.register, name="register"),
    path("profile/", views.profile, name="profile"),
    path("forgot-password/", ratelimit("pwreset", 5, 60)(auth_views.PasswordResetView.as_view(
        template_name="registration/password_reset_form.html", email_template_name="registration/password_reset_email.txt",
        subject_template_name="registration/password_reset_subject.txt", success_url=reverse_lazy("password_reset_done"))),
        name="password_reset"),
    path("forgot-password/sent/", auth_views.PasswordResetDoneView.as_view(
        template_name="registration/password_reset_done.html"), name="password_reset_done"),
    path("reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        template_name="registration/password_reset_confirm.html", success_url=reverse_lazy("password_reset_complete")),
        name="password_reset_confirm"),
    path("reset/done/", auth_views.PasswordResetCompleteView.as_view(
        template_name="registration/password_reset_complete.html"), name="password_reset_complete"),
    path("manage/users/", views.users, name="users"),
    path("manage/users/new/", views.user_new, name="user_new"),
    path("manage/users/<int:pk>/edit/", views.user_edit, name="user_edit"),
    path("manage/users/<int:pk>/toggle/", views.user_toggle, name="user_toggle"),
    path("manage/departments/", views.departments, name="departments"),
    path("manage/departments/<int:pk>/delete/", views.department_delete, name="department_delete"),
]
