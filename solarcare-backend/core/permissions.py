"""Role-based DRF permission classes enforced exclusively by the backend."""

from rest_framework import permissions
from core.models import UserRole, VerificationStatus


class IsCustomer(permissions.BasePermission):
    """Allows access only to authenticated users with CUSTOMER role."""

    message = "This action is restricted to customer accounts."

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        profile = getattr(user, "profile", None)
        return bool(profile and profile.role == UserRole.CUSTOMER)


class IsTechnician(permissions.BasePermission):
    """Allows access only to authenticated users with TECHNICIAN role."""

    message = "This action is restricted to technician accounts."

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        profile = getattr(user, "profile", None)
        return bool(profile and profile.role == UserRole.TECHNICIAN)


class IsVerifiedTechnician(permissions.BasePermission):
    """Allows access only to backend-verified technicians."""

    message = "Your technician account must be verified before accessing or accepting jobs."

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        profile = getattr(user, "profile", None)
        if not profile or profile.role != UserRole.TECHNICIAN:
            return False
        tech = getattr(profile, "technician_profile", None)
        return bool(tech and tech.verification_status == VerificationStatus.VERIFIED)
