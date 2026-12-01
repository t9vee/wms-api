from django.contrib.auth import authenticate
from django.db import connection
from rest_framework import mixins, status, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import services
from .auth import issue_token, revoke_tokens
from .exceptions import DomainError
from .models import Shuttle, User
from .permissions import CanOperateStock, CanViewDashboard, IsAdmin
from .serializers import (
    LoadSerializer,
    PalletSerializer,
    ShuttleSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
)


# --- Operational endpoints (no auth) ---------------------------------------
class RootView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({"service": "warehouse-management-api", "health": "/health/", "api": "/api/"})


class HealthView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except Exception:
            return Response({"status": "unavailable"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"status": "ok"})


# --- Auth ------------------------------------------------------------------
class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        username = request.data.get("username") if isinstance(request.data, dict) else None
        password = request.data.get("password") if isinstance(request.data, dict) else None
        if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
            raise DomainError(
                "Username and password are required.",
                code="validation_error",
                fields={
                    "username": ["Required."] if not username else [],
                    "password": ["Required."] if not password else [],
                },
            )
        user = authenticate(request, username=username, password=password)
        if user is None:
            return Response(
                {"detail": "Invalid username or password.", "code": "invalid_credentials"},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        raw_key, token = issue_token(user)
        return Response(
            {"token": raw_key, "expires_at": token.expires_at, "user": UserSerializer(user).data}
        )


class LogoutView(APIView):
    def post(self, request):
        request.auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


# --- Warehouse -------------------------------------------------------------
class LocationListView(APIView):
    """GET the whole floor. Any authenticated role."""

    def get(self, request):
        return Response(services.warehouse_state())


class LoadView(APIView):
    permission_classes = [CanOperateStock]

    def post(self, request):
        serializer = LoadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        pallet = services.load_pallet(
            user=request.user,
            pallet_number=data["pallet_number"],
            barcode=data["barcode"],
            item_name=data["item_name"],
            quantity=data["quantity"],
            location_code=data["location"],
        )
        return Response(
            {
                "message": f"Pallet {pallet.pallet_number} loaded to {pallet.location_id}.",
                "pallet": PalletSerializer(pallet).data,
                "warehouse": services.warehouse_state(),
            },
            status=status.HTTP_201_CREATED,
        )


class UnloadView(APIView):
    permission_classes = [CanOperateStock]

    def post(self, request, code):
        pallet = services.unload_pallet(user=request.user, location_code=code.upper())
        return Response(
            {
                "message": f"Pallet {pallet.pallet_number} unloaded from {pallet.location_id} "
                "and returned to A1.",
                "pallet": PalletSerializer(pallet).data,
                "warehouse": services.warehouse_state(),
            }
        )


class ShuttleView(APIView):
    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            raise DomainError("No shuttle is configured.", code="not_found", status_code=404)
        return Response(ShuttleSerializer(shuttle).data)


class DashboardView(APIView):
    permission_classes = [CanViewDashboard]

    def get(self, request):
        return Response(services.dashboard_data())


# --- User administration (admin only) ---------------------------------------
class UserViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Admins manage auditor/technician accounts. Admin accounts are protected:
    they cannot be created, modified or deleted here, so an admin can never lock
    the system out of its last administrator."""

    queryset = User.objects.order_by("username")
    serializer_class = UserSerializer
    permission_classes = [IsAdmin]
    pagination_class = None
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    @staticmethod
    def _ensure_manageable(target):
        if target.role == User.Role.ADMIN or target.is_superuser:
            raise DomainError(
                "Admin accounts cannot be modified or removed here.",
                code="admin_protected",
                status_code=403,
            )

    def create(self, request):
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        target = self.get_object()
        self._ensure_manageable(target)
        serializer = UserUpdateSerializer(data=request.data, context={"target": target})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if "role" in data:
            target.role = data["role"]
        if "is_active" in data:
            target.is_active = data["is_active"]
        if "password" in data:
            target.set_password(data["password"])
        target.save()
        # Password reset or deactivation ends every existing session of that user.
        if "password" in data or data.get("is_active") is False:
            revoke_tokens(target)
        return Response(UserSerializer(target).data)

    def destroy(self, request, *args, **kwargs):
        target = self.get_object()
        self._ensure_manageable(target)
        target.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
