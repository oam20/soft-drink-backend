from typing import Any

from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response


class DomainError(Exception):
    """Structured domain exception mapped into the standard API error envelope."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        fields: dict[str, list[str]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code.upper()
        self.message = message
        self.fields = fields or {}
        self.headers = headers or {}


def _normalize_drf_fields(data: Any) -> tuple[str, dict[str, list[str]]]:
    if isinstance(data, dict):
        fields: dict[str, list[str]] = {}
        message = "Validation failed."
        for key, value in data.items():
            if key == "detail":
                message = str(value)
                continue
            if isinstance(value, list):
                fields[key] = [str(item) for item in value]
            elif isinstance(value, dict):
                fields[key] = [str(value)]
            else:
                fields[key] = [str(value)]
        if fields:
            first_key = next(iter(fields))
            if message == "Validation failed." and fields[first_key]:
                message = f"{first_key}: {fields[first_key][0]}"
        return message, fields
    if isinstance(data, list):
        return str(data[0]) if data else "Request failed.", {}
    return str(data), {}


def custom_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    if isinstance(exc, DomainError):
        resp = Response(
            {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "fields": exc.fields,
                }
            },
            status=exc.status_code,
        )
        for header_name, header_val in exc.headers.items():
            resp[header_name] = header_val
        return resp

    from rest_framework.views import exception_handler

    response = exception_handler(exc, context)
    if response is None:
        return None

    code = "API_ERROR"
    if isinstance(exc, APIException):
        code = str(getattr(exc, "default_code", "API_ERROR")).upper()
        if response.status_code == status.HTTP_401_UNAUTHORIZED:
            code = "UNAUTHORIZED"
        elif response.status_code == status.HTTP_403_FORBIDDEN:
            code = "FORBIDDEN"
        elif response.status_code == status.HTTP_404_NOT_FOUND:
            code = "NOT_FOUND"
        elif response.status_code == status.HTTP_400_BAD_REQUEST:
            code = "VALIDATION_ERROR"

    message, fields = _normalize_drf_fields(response.data)
    response.data = {
        "error": {
            "code": code,
            "message": message,
            "fields": fields,
        }
    }
    return response
