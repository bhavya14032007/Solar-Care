"""WSGI config for SolarCare REST API."""

import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "solarcare_api.settings")
application = get_wsgi_application()
