from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

FieldErrors = dict[str, list[str]]


class ErrorDetail(BaseModel):
    code: str
    message: str
    fields: FieldErrors
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        fields: FieldErrors | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.fields = fields


def new_request_id() -> str:
    return f"req_{uuid4().hex}"


def error_response(
    request: Request, error: AppError, headers: dict[str, str] | None = None
) -> JSONResponse:
    request_id = request.state.request_id
    payload = ErrorResponse(
        error=ErrorDetail(
            code=error.code,
            message=error.message,
            fields=error.fields or {},
            request_id=request_id,
        )
    )
    return JSONResponse(
        status_code=error.status_code,
        content=payload.model_dump(mode="json"),
        headers={**(headers or {}), "X-Request-ID": request_id},
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_domain_error(request: Request, exc: AppError) -> JSONResponse:
        return error_response(request, exc)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        fields: FieldErrors = {}
        for issue in exc.errors():
            field = ".".join(map(str, issue["loc"]))
            message = {
                "missing": "This field is required.",
                "json_invalid": "Malformed JSON.",
            }.get(issue["type"], "Invalid value.")
            fields.setdefault(field, []).append(message)
        return error_response(
            request, AppError(422, "INVALID_INPUT", "Check the input.", fields)
        )

    @app.exception_handler(HTTPException)
    async def handle_http_error(request: Request, exc: HTTPException) -> JSONResponse:
        code, message = {
            400: ("BAD_REQUEST", "Invalid request."),
            401: ("UNAUTHENTICATED", "Sign in to continue."),
            403: ("FORBIDDEN", "You do not have access."),
            404: ("NOT_FOUND", "The requested resource was not found."),
            405: ("METHOD_NOT_ALLOWED", "This HTTP method is not allowed."),
            422: ("INVALID_INPUT", "Check the input."),
            429: ("RATE_LIMITED", "Too many requests. Try again later."),
            500: ("INTERNAL_ERROR", "An unexpected error occurred."),
            503: ("SERVICE_UNAVAILABLE", "The service is temporarily unavailable."),
        }.get(exc.status_code, ("HTTP_ERROR", "The request failed."))
        return error_response(
            request, AppError(exc.status_code, code, message), exc.headers
        )
