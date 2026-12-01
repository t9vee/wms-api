from rest_framework.permissions import BasePermission

from .models import User


class HasRole(BasePermission):
    """Backend role gate. The role is read from the database on every request,
    so changing or removing a user's access takes effect immediately."""

    allowed_roles: tuple = ()
    message = "Your role does not permit this action."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role in self.allowed_roles)


class IsAdmin(HasRole):
    allowed_roles = (User.Role.ADMIN,)


class CanViewDashboard(HasRole):
    allowed_roles = (User.Role.ADMIN, User.Role.AUDITOR)


class CanOperateStock(HasRole):
    allowed_roles = (User.Role.ADMIN, User.Role.TECHNICIAN)
