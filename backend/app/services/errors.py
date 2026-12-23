"""Errors a user or an assistant can act on. The REST API and the MCP tools both show them."""


class ServiceError(Exception):
    code = "ERROR"

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class InvalidArgumentError(ServiceError):
    code = "INVALID_ARGUMENT"


class NotLoggedInError(ServiceError):
    code = "NOT_AUTHENTICATED"


class ForbiddenError(ServiceError):
    code = "FORBIDDEN"


class NotFoundError(ServiceError):
    """Also used for another user's rows, so that ids cannot be probed."""

    code = "NOT_FOUND"


class RestaurantNotFoundError(ServiceError):
    code = "RESTAURANT_NOT_FOUND"


class EmailTakenError(ServiceError):
    code = "EMAIL_TAKEN"


class RateLimitedError(ServiceError):
    code = "RATE_LIMITED"

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Too many requests.", f"Try again in {retry_after_seconds} seconds.")
        self.retry_after_seconds = retry_after_seconds
