from datetime import date
from django import forms
from accounts.forms import BootstrapMixin
from accounts.models import User, Department
from .models import Setting, VisitorRestriction
from .utils import validate_photo


class VisitRequestForm(BootstrapMixin, forms.Form):
    full_name = forms.CharField(label="Visitor full name", max_length=120)
    mobile = forms.RegexField(r"^\+?[0-9\s\-]{7,16}$", label="Mobile number",
                              error_messages={"invalid": "Enter a valid mobile number"})
    email = forms.EmailField(label="Email (optional)", required=False)
    company = forms.CharField(label="Company / organization", required=False, max_length=120)
    category = forms.ChoiceField(label="Visitor category")
    host = forms.ModelChoiceField(User.objects.none(), label="Person to meet (host)", required=False)
    department = forms.ModelChoiceField(Department.objects.none(), label="Department")
    purpose = forms.CharField(label="Purpose of visit", min_length=3, max_length=500, widget=forms.Textarea(attrs={"rows": 3}))
    visit_date = forms.DateField(label="Visit date", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    expected_arrival = forms.TimeField(label="Expected arrival", widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
    expected_departure = forms.TimeField(label="Expected departure", widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
    companions = forms.IntegerField(label="Accompanying visitors", min_value=0, max_value=50, required=False, initial=0)
    group_members = forms.CharField(label="Group member names (one per line, optional)", required=False, max_length=1000,
                                    widget=forms.Textarea(attrs={"rows": 2}))
    vehicle_no = forms.CharField(label="Vehicle number (optional)", required=False, max_length=20)
    document_ref = forms.CharField(label="Document / reference details (only if policy requires)", required=False, max_length=100)
    photo = forms.FileField(label="Visitor photograph (optional, JPG/PNG, max 2 MB)", required=False)
    consent = forms.BooleanField(label="The visitor has been informed how their personal data is collected, used and "
                                       "retained for security purposes, and consents to it.",
                                 error_messages={"required": "Consent/notice acknowledgement is required."})

    def __init__(self, *a, user=None, walkin=False, **k):
        super().__init__(*a, **k)
        self.user, self.walkin = user, walkin
        self.fields["host"].queryset = User.objects.filter(is_active=True, role__in=["host", "admin"]).order_by("name")
        self.fields["department"].queryset = Department.objects.all()
        self.fields["category"].choices = [(c.strip(), c.strip()) for c in Setting.get("categories").split(",") if c.strip()]
        if walkin:
            self.fields["visit_date"].required = False

    def clean_visit_date(self):
        d = self.cleaned_data.get("visit_date")
        if self.walkin:
            return date.today()
        if d and d < date.today():
            raise forms.ValidationError("Visit date cannot be in the past.")
        return d

    def clean_photo(self):
        f = self.cleaned_data.get("photo")
        validate_photo(f)
        return f

    def clean(self):
        d = super().clean()
        a, b = d.get("expected_arrival"), d.get("expected_departure")
        if a and b and b <= a:
            self.add_error("expected_departure", "Departure must be after arrival.")
        if self.user and self.user.role == "host":
            d["host"] = self.user
        elif not d.get("host") and "host" not in self.errors:
            self.add_error("host", "Select the person to meet.")
        return d


class RestrictionForm(BootstrapMixin, forms.ModelForm):
    review_date = forms.DateField(label="Review / expiry date", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    class Meta:
        model = VisitorRestriction
        fields = ["full_name", "mobile", "level", "reason", "review_date"]
        widgets = {"reason": forms.Textarea(attrs={"rows": 3})}
        labels = {"mobile": "Mobile (optional)"}


class SettingsForm(BootstrapMixin, forms.Form):
    org_name = forms.CharField(label="Organization name", max_length=100)
    require_approval = forms.BooleanField(label="Require host approval for visits", required=False)
    walkin_requires_approval = forms.BooleanField(label="Require host approval for walk-ins", required=False)
    host_self_approve = forms.BooleanField(label="Auto-approve when a host registers their own visitor", required=False)
    receptionist_gate = forms.BooleanField(label="Allow receptionists to record entry/exit", required=False)
    registration_enabled = forms.BooleanField(label="Allow public self-registration (Employee accounts)", required=False)
    registration_requires_approval = forms.BooleanField(label="New registrations must be approved by an admin", required=False)
    categories = forms.CharField(label="Visitor categories (comma separated)", max_length=300)
    retention_days = forms.IntegerField(label="Retention period (days) before anonymisation", min_value=30, max_value=3650)
    reminder_minutes = forms.IntegerField(label="Upcoming-visit reminder (minutes before)", min_value=5, max_value=600)

    FLAGS = ["require_approval", "walkin_requires_approval", "host_self_approve", "receptionist_gate",
             "registration_enabled", "registration_requires_approval"]
