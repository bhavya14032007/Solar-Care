"""URL routes for marketplace services, verified technicians, bookings, passport, and technician jobs."""

from django.urls import path
from marketplace.views import (
    BookingDetailView,
    CustomerBookingListCreateView,
    CustomerCancelBookingView,
    CustomerConfirmBookingView,
    MaintenancePassportView,
    ServiceListView,
    TechnicianAcceptBookingView,
    TechnicianChecklistUpdateView,
    TechnicianCompleteJobView,
    TechnicianDashboardView,
    TechnicianJobsView,
    TechnicianRejectBookingView,
    TechnicianRequestsView,
    TechnicianStartJobView,
    TechnicianUploadBookingPhotoView,
    VerifiedTechnicianListView,
)

urlpatterns = [
    path("services/", ServiceListView.as_view(), name="service-list"),
    path("technicians/", VerifiedTechnicianListView.as_view(), name="technician-list"),
    path("bookings/", CustomerBookingListCreateView.as_view(), name="customer-bookings"),
    path("bookings/<int:pk>/", BookingDetailView.as_view(), name="booking-detail"),
    path("bookings/<int:pk>/cancel/", CustomerCancelBookingView.as_view(), name="booking-cancel"),
    path("bookings/<int:pk>/confirm/", CustomerConfirmBookingView.as_view(), name="booking-confirm"),
    path(
        "installations/<int:installation_id>/passport/",
        MaintenancePassportView.as_view(),
        name="maintenance-passport",
    ),
    path("technician/dashboard/", TechnicianDashboardView.as_view(), name="technician-dashboard"),
    path("technician/requests/", TechnicianRequestsView.as_view(), name="technician-requests"),
    path("technician/jobs/", TechnicianJobsView.as_view(), name="technician-jobs"),
    path("technician/jobs/<int:pk>/accept/", TechnicianAcceptBookingView.as_view(), name="technician-accept"),
    path("technician/jobs/<int:pk>/reject/", TechnicianRejectBookingView.as_view(), name="technician-reject"),
    path("technician/jobs/<int:pk>/start/", TechnicianStartJobView.as_view(), name="technician-start"),
    path("technician/jobs/<int:pk>/checklist/", TechnicianChecklistUpdateView.as_view(), name="technician-checklist"),
    path("technician/jobs/<int:pk>/photos/", TechnicianUploadBookingPhotoView.as_view(), name="technician-photos"),
    path("technician/jobs/<int:pk>/complete/", TechnicianCompleteJobView.as_view(), name="technician-complete"),
]
