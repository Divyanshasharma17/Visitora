from django.apps import AppConfig


class GatepassConfig(AppConfig):
    name = "gatepass"

    def ready(self):
        from . import signals  # noqa: F401
