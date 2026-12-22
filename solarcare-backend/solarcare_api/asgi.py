"""ASGI config for SolarCare REST API."""

import os
from django.core.asgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "solarcare_api.settings")
application = get_asgi_application()
