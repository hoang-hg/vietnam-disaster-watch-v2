"""Global error handler middleware."""

import logging
from typing import Union

from fastapi import Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError as PydanticValidationError
from slowapi.errors import RateLimitExceeded

from ..core.exceptions import (
    BaseAPIException,
    NotFoundError,
    ValidationError,
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    RateLimitError,
    InternalServerError,
)

logger = logging.getLogger(__name__)


async def custom_exception_handler(request: Request, exc: BaseAPIException) -> JSONResponse:
    """
    Handle custom API exceptions.

    Returns a standardized JSON error response.
    """
    # Get request ID if available
    request_id = getattr(request.state, "request_id", None)

    logger.warning(
        f"API Error: {exc.code} - {exc.message}",
        extra={
            "request_id": request_id,
            "path": request.url.path,
            "method": request.method,
            "status_code": exc.status_code,
            "error_code": exc.code,
            "details": exc.details,
        },
    )

    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "message": exc.message,
                "code": exc.code,
                "details": exc.details,
            }
        },
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Handle HTTPException from FastAPI.

    Converts FastAPI HTTPException to standardized format.
    """
    from fastapi import HTTPException

    if isinstance(exc, HTTPException):
        request_id = getattr(request.state, "request_id", None)

        logger.warning(
            f"HTTP Exception: {exc.status_code} - {exc.detail}",
            extra={
                "request_id": request_id,
                "path": request.url.path,
                "method": request.method,
                "status_code": exc.status_code,
            },
        )

        # Map common HTTP status codes to error codes
        error_code_map = {
            400: "BAD_REQUEST",
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            409: "CONFLICT",
            422: "VALIDATION_ERROR",
            429: "RATE_LIMIT_EXCEEDED",
            500: "INTERNAL_SERVER_ERROR",
        }

        error_code = error_code_map.get(exc.status_code, "HTTP_ERROR")

        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "message": exc.detail if isinstance(exc.detail, str) else str(exc.detail),
                    "code": error_code,
                    "details": {},
                }
            },
        )

    # Fallback for other exceptions
    return await generic_exception_handler(request, exc)


async def validation_exception_handler(
    request: Request, exc: Union[RequestValidationError, PydanticValidationError]
) -> JSONResponse:
    """
    Handle Pydantic validation errors.

    Formats validation errors into a user-friendly format.
    """
    request_id = getattr(request.state, "request_id", None)

    errors = []
    if isinstance(exc, RequestValidationError):
        for error in exc.errors():
            field = ".".join(str(loc) for loc in error.get("loc", []))
            errors.append(
                {
                    "field": field,
                    "message": error.get("msg", "Validation error"),
                    "type": error.get("type", "validation_error"),
                }
            )
    elif isinstance(exc, PydanticValidationError):
        for error in exc.errors():
            field = ".".join(str(loc) for loc in error.get("loc", []))
            errors.append(
                {
                    "field": field,
                    "message": error.get("msg", "Validation error"),
                    "type": error.get("type", "validation_error"),
                }
            )

    logger.warning(
        f"Validation Error: {len(errors)} errors",
        extra={
            "request_id": request_id,
            "path": request.url.path,
            "method": request.method,
            "errors": errors,
        },
    )

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error": {
                "message": "Validation failed",
                "code": "VALIDATION_ERROR",
                "details": {
                    "errors": errors,
                },
            }
        },
    )


async def rate_limit_exception_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Handle rate limit exceeded errors."""
    request_id = getattr(request.state, "request_id", None)

    logger.warning(
        f"Rate Limit Exceeded: {request.url.path}",
        extra={
            "request_id": request_id,
            "path": request.url.path,
            "method": request.method,
            "retry_after": getattr(exc, "retry_after", None),
        },
    )

    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={
            "error": {
                "message": "Rate limit exceeded. Please try again later.",
                "code": "RATE_LIMIT_EXCEEDED",
                "details": {
                    "retry_after": getattr(exc, "retry_after", None),
                },
            }
        },
        headers={"Retry-After": str(getattr(exc, "retry_after", 60))}
        if hasattr(exc, "retry_after")
        else None,
    )


async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Handle unexpected exceptions.

    Logs the full error and returns a generic error response.
    """
    request_id = getattr(request.state, "request_id", None)

    logger.error(
        f"Unhandled Exception: {type(exc).__name__} - {str(exc)}",
        exc_info=True,
        extra={
            "request_id": request_id,
            "path": request.url.path,
            "method": request.method,
            "exception_type": type(exc).__name__,
        },
    )

    # In production, don't expose internal error details
    import os

    is_debug = os.getenv("DEBUG", "false").lower() == "true"

    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": {
                "message": "Internal server error. Please try again later."
                if not is_debug
                else str(exc),
                "code": "INTERNAL_SERVER_ERROR",
                "details": {
                    "exception_type": type(exc).__name__,
                }
                if is_debug
                else {},
            }
        },
    )
