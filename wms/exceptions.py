from rest_framework.exceptions import APIException, ValidationError
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler as drf_exception_handler


class DomainError(APIException):
    """A business-rule failure with a stable machine-readable `code`."""

    status_code = 400
    default_code = "error"

    def __init__(self, detail, code=None, fields=None, status_code=None):
        super().__init__(detail, code)
        self.code = code or self.default_code
        self.fields = fields or {}
        if status_code is not None:
            self.status_code = status_code


class ConflictError(DomainError):
    """The request is valid but conflicts with current warehouse state (HTTP 409)."""

    status_code = 409
    default_code = "conflict"


def api_exception_handler(exc, context):
    """Every error leaves the API as {"detail": str, "code": str, "fields"?: {...}}."""
    response = drf_exception_handler(exc, context)
    if response is None:
        return None

    if isinstance(exc, ValidationError):
        fields, general = {}, []
        data = exc.detail
        if isinstance(data, dict):
            for key, value in data.items():
                messages = [str(m) for m in (value if isinstance(value, list) else [value])]
                if key == api_settings.NON_FIELD_ERRORS_KEY:
                    general.extend(messages)
                else:
                    fields[key] = messages
        else:
            general = [str(m) for m in (data if isinstance(data, list) else [data])]
        response.data = {
            "detail": " ".join(general) or "Please correct the highlighted fields.",
            "code": "validation_error",
            "fields": fields,
        }
    elif isinstance(exc, DomainError):
        body = {"detail": str(exc.detail), "code": exc.code}
        if exc.fields:
            body["fields"] = exc.fields
        response.data = body
    else:
        codes = exc.get_codes() if isinstance(exc, APIException) else None
        code = codes if isinstance(codes, str) else {404: "not_found", 403: "permission_denied"}.get(
            response.status_code, "error"
        )
        detail = response.data.get("detail") if isinstance(response.data, dict) else None
        response.data = {"detail": str(detail or "Request failed."), "code": code}
    return response
