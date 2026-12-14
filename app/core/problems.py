from typing import Any
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ProblemException(Exception):
    """Structured RFC 7807 Problem Details exception."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        title: str,
        detail: str | None = None,
        errors: list[dict[str, str]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.title = title
        self.detail = detail
        self.errors = errors or []
        self.headers = headers or {}
        super().__init__(detail or title)


def build_problem_payload(
    request: Request,
    *,
    status_code: int,
    code: str,
    title: str,
    detail: str | None = None,
    errors: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    request_id = getattr(request.state, "request_id", None)
    payload: dict[str, Any] = {
        "type": f"https://api.solara.example/problems/{code}",
        "title": title,
        "status": status_code,
        "code": code,
    }
    if detail:
        payload["detail"] = detail
    if errors:
        payload["errors"] = errors
    if request_id:
        payload["request_id"] = request_id
    return payload


def register_problem_handlers(app: FastAPI) -> None:
    @app.exception_handler(ProblemException)
    async def handle_problem(request: Request, exc: ProblemException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            media_type="application/problem+json",
            headers=exc.headers,
            content=build_problem_payload(
                request,
                status_code=exc.status_code,
                code=exc.code,
                title=exc.title,
                detail=exc.detail,
                errors=exc.errors,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        formatted_errors = []
        for err in exc.errors():
            loc = [str(part) for part in err.get("loc", []) if part != "body"]
            formatted_errors.append(
                {
                    "field": ".".join(loc) or "body",
                    "message": err.get("msg", "Invalid value"),
                }
            )
        return JSONResponse(
            status_code=422,
            media_type="application/problem+json",
            content=build_problem_payload(
                request,
                status_code=422,
                code="validation_failed",
                title="Validation failed",
                detail="One or more request fields failed validation.",
                errors=formatted_errors,
            ),
        )
