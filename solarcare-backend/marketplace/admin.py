"""Django admin configuration for marketplace models."""

from django.contrib import admin
from marketplace.models import Booking, BookingEvent, BookingPhoto, MaintenanceService

admin.site.register(MaintenanceService)
admin.site.register(Booking)
admin.site.register(BookingPhoto)
admin.site.register(BookingEvent)
