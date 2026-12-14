from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm
from .models import User, Department, ROLES


class BootstrapMixin:
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in self.fields.values():
            w = f.widget
            cls = ("form-check-input" if isinstance(w, forms.CheckboxInput)
                   else "form-select" if isinstance(w, forms.Select) else "form-control")
            w.attrs["class"] = (w.attrs.get("class", "") + " " + cls).strip()

    def full_clean(self):
        super().full_clean()
        if self.is_bound:
            for name in self.errors:
                if name in self.fields:
                    w = self.fields[name].widget
                    w.attrs["class"] = w.attrs.get("class", "") + " is-invalid"


class LoginForm(BootstrapMixin, AuthenticationForm):
    username = forms.EmailField(label="Email")
    error_messages = {"invalid_login": "Invalid credentials.",
                      "inactive": "Your account is inactive or still awaiting administrator approval."}

    def clean_username(self):
        return self.cleaned_data["username"].strip().lower()

    def clean(self):
        try:
            return super().clean()
        except forms.ValidationError:
            # Only reveal "inactive / pending" when the correct password was supplied.
            u = User.objects.filter(email__iexact=self.cleaned_data.get("username", ""), is_active=False).first()
            if u and u.check_password(self.cleaned_data.get("password") or ""):
                raise forms.ValidationError(self.error_messages["inactive"], code="inactive")
            raise


class RegisterForm(BootstrapMixin, forms.Form):
    name = forms.CharField(label="Full name", max_length=120)
    email = forms.EmailField(label="Work email", max_length=160)
    phone = forms.RegexField(r"^\+?[0-9\s\-]{7,16}$", required=False, label="Phone (optional)",
                             error_messages={"invalid": "Enter a valid phone number"})
    department = forms.ModelChoiceField(Department.objects.all(), label="Department", empty_label="Select department")
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput, strip=False)
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput, strip=False)
    accept = forms.BooleanField(label="I confirm I am an employee/authorised user and agree to the privacy notice.",
                                error_messages={"required": "You must accept to register."})

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2:
            if p1 != p2:
                self.add_error("password2", "Passwords do not match.")
            else:
                try:
                    password_validation.validate_password(p1, User(email=data.get("email", ""), name=data.get("name", "")))
                except forms.ValidationError as e:
                    self.add_error("password1", e)
        return data

    def save(self, active):
        d = self.cleaned_data
        # Public sign-up can only ever create an Employee/Host account.
        return User.objects.create_user(email=d["email"], password=d["password1"], name=d["name"].strip(),
                                        phone=d.get("phone", ""), department=d["department"], role="host",
                                        is_active=active)


class UserAdminForm(BootstrapMixin, forms.ModelForm):
    password = forms.CharField(label="Password (leave blank to keep current)", required=False,
                               widget=forms.PasswordInput(render_value=False), strip=False)

    class Meta:
        model = User
        fields = ["name", "email", "phone", "role", "department", "is_active"]
        labels = {"is_active": "Active"}

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Email already in use.")
        return email

    def clean_password(self):
        pw = self.cleaned_data.get("password")
        if pw:
            password_validation.validate_password(pw, self.instance)
        elif not self.instance.pk:
            raise forms.ValidationError("Password is required for new users.")
        return pw


class DepartmentForm(BootstrapMixin, forms.Form):
    name = forms.CharField(label="Department name", max_length=100)
    code = forms.CharField(label="Code", max_length=10, required=False)

    def clean_name(self):
        n = self.cleaned_data["name"].strip()
        if Department.objects.filter(name__iexact=n).exists():
            raise forms.ValidationError("Department already exists.")
        return n
