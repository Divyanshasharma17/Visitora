from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import LoginView
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST
from django.db.models import Q
from gatepass.models import Setting
from gatepass.services import audit, notify
from gatepass.utils import paginate
from .decorators import role_required
from .forms import (LoginForm, RegisterForm, UserAdminForm, DepartmentForm, BootstrapMixin)
from .models import User, Department, ROLES
from .ratelimit import ratelimit


@method_decorator(ratelimit("login", 10, 60), name="dispatch")
class SignInView(LoginView):
    authentication_form = LoginForm
    template_name = "registration/login.html"
    redirect_authenticated_user = True


@require_POST
@login_required
def sign_out(request):
    audit.log("logout", "User", request.user.pk)
    logout(request)
    messages.info(request, "You have been signed out.")
    return redirect("login")


@ratelimit("register", 5, 3600)
def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    enabled = Setting.flag("registration_enabled")
    form = RegisterForm(request.POST or None) if enabled else None
    if enabled and request.method == "POST" and form.is_valid():
        needs_approval = Setting.flag("registration_requires_approval")
        user = form.save(active=not needs_approval)
        audit.log("user_registered", "User", user.pk, actor=user, pending_approval=needs_approval)
        if needs_approval:
            notify.notify_roles(["admin"], f"New registration awaiting approval: {user.name} ({user.department})",
                                reverse("users") + "?q=" + user.email)
            messages.success(request, "Registration received. An administrator must approve your account before you can sign in.")
        else:
            messages.success(request, "Account created. You can now sign in.")
        return redirect("login")
    return render(request, "registration/register.html", {"form": form, "enabled": enabled})


@login_required
def profile(request):
    form = type("PwForm", (BootstrapMixin, PasswordChangeForm), {})(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        audit.log("password_changed", "User", user.pk)
        messages.success(request, "Password changed.")
        return redirect("profile")
    return render(request, "registration/profile.html", {"form": form})


# ---------------- administration ----------------
@role_required("admin")
def users(request):
    q = User.objects.select_related("department")
    term = request.GET.get("q", "").strip()
    if term:
        q = q.filter(Q(name__icontains=term) | Q(email__icontains=term))
    if request.GET.get("role") in dict(ROLES):
        q = q.filter(role=request.GET["role"])
    if request.GET.get("status") == "pending":
        q = q.filter(is_active=False)
    return render(request, "manage/users.html", {"pg": paginate(request, q.order_by("name"), 12), "roles": ROLES,
                                                 "pending": User.objects.filter(is_active=False).count()})


@role_required("admin")
def user_new(request):
    form = UserAdminForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        u = form.save(commit=False)
        u.set_password(form.cleaned_data["password"])
        u.save()
        audit.log("user_created", "User", u.pk, role=u.role)
        messages.success(request, "User created.")
        return redirect("users")
    return render(request, "manage/form.html", {"form": form, "title": "New User", "back": reverse("users")})


@role_required("admin")
def user_edit(request, pk):
    u = get_object_or_404(User, pk=pk)
    form = UserAdminForm(request.POST or None, instance=u)
    if request.method == "POST" and form.is_valid():
        if u.pk == request.user.pk and (form.cleaned_data["role"] != u.role or not form.cleaned_data["is_active"]):
            messages.error(request, "You cannot change your own role or deactivate yourself.")
        else:
            changes = {f: f"{form.initial.get(f)}->{form.cleaned_data[f]}" for f in ("role", "is_active")
                       if form.initial.get(f) != form.cleaned_data[f]}
            user = form.save(commit=False)
            if form.cleaned_data.get("password"):
                user.set_password(form.cleaned_data["password"])
                changes["password"] = "changed"
            user.save()
            audit.log("user_updated", "User", u.pk, **changes)
            messages.success(request, "User updated.")
            return redirect("users")
    return render(request, "manage/form.html", {"form": form, "title": f"Edit {u.name}", "back": reverse("users")})


@require_POST
@role_required("admin")
def user_toggle(request, pk):
    u = get_object_or_404(User, pk=pk)
    if u.pk == request.user.pk:
        messages.error(request, "You cannot deactivate your own account.")
    else:
        u.is_active = not u.is_active
        u.save(update_fields=["is_active"])
        audit.log("user_activated" if u.is_active else "user_deactivated", "User", u.pk)
        if u.is_active:
            notify.notify(u, "Your account has been approved. You can now use the system.", email=True)
        messages.success(request, f"User {'activated' if u.is_active else 'deactivated'}.")
    return redirect(request.POST.get("next") if (request.POST.get("next") or "").startswith("/") else "users")


@role_required("admin")
def departments(request):
    form = DepartmentForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = Department.objects.create(name=form.cleaned_data["name"], code=(form.cleaned_data["code"] or "").upper() or None)
        audit.log("department_created", "Department", d.pk)
        messages.success(request, "Department added.")
        return redirect("departments")
    return render(request, "manage/departments.html", {"form": form, "depts": Department.objects.all()})


@require_POST
@role_required("admin")
def department_delete(request, pk):
    d = get_object_or_404(Department, pk=pk)
    if d.users.exists() or d.visits.exists():
        messages.error(request, "Department is in use and cannot be deleted.")
    else:
        audit.log("department_deleted", "Department", d.pk)
        d.delete()
        messages.success(request, "Department deleted.")
    return redirect("departments")
