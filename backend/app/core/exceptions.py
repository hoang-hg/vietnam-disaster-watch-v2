"""Custom exceptions for centralized error handling."""

from typing import Any, Dict, Optional


class BaseAPIException(Exception):
    """Base exception for all API errors."""

    def __init__(
        self,
        message: str,
        status_code: int = 500,
        code: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ):
        """
        Initialize base API exception.

        Args:
            message: Human-readable error message
            status_code: HTTP status code
            code: Machine-readable error code (e.g., "NOT_FOUND", "VALIDATION_ERROR")
            details: Additional error details
        """
        self.message = message
        self.status_code = status_code
        self.code = code or self.__class__.__name__.upper()
        self.details = details or {}
        super().__init__(self.message)


class NotFoundError(BaseAPIException):
    """Exception for resource not found errors."""

    def __init__(
        self, message: str = "Resource not found", details: Optional[Dict[str, Any]] = None
    ):
        super().__init__(message=message, status_code=404, code="NOT_FOUND", details=details)


class ValidationError(BaseAPIException):
    """Exception for validation errors."""

    def __init__(self, message: str = "Validation error", details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, status_code=400, code="VALIDATION_ERROR", details=details)


class AuthenticationError(BaseAPIException):
    """Exception for authentication errors."""

    def __init__(
        self, message: str = "Authentication failed", details: Optional[Dict[str, Any]] = None
    ):
        super().__init__(
            message=message, status_code=401, code="AUTHENTICATION_ERROR", details=details
        )


class AuthorizationError(BaseAPIException):
    """Exception for authorization errors."""

    def __init__(
        self, message: str = "Insufficient permissions", details: Optional[Dict[str, Any]] = None
    ):
        super().__init__(
            message=message, status_code=403, code="AUTHORIZATION_ERROR", details=details
        )


class ConflictError(BaseAPIException):
    """Exception for resource conflict errors."""

    def __init__(
        self, message: str = "Resource conflict", details: Optional[Dict[str, Any]] = None
    ):
        super().__init__(message=message, status_code=409, code="CONFLICT_ERROR", details=details)


class RateLimitError(BaseAPIException):
    """Exception for rate limit errors."""

    def __init__(
        self, message: str = "Rate limit exceeded", details: Optional[Dict[str, Any]] = None
    ):
        super().__init__(message=message, status_code=429, code="RATE_LIMIT_ERROR", details=details)


class InternalServerError(BaseAPIException):
    """Exception for internal server errors."""

    def __init__(
        self, message: str = "Internal server error", details: Optional[Dict[str, Any]] = None
    ):
        super().__init__(
            message=message, status_code=500, code="INTERNAL_SERVER_ERROR", details=details
        )
