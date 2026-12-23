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


class DishNotFoundError(ServiceError):
    code = "DISH_NOT_FOUND"


class DishNotInCartError(ServiceError):
    code = "DISH_NOT_IN_CART"


class DishNotAllowedError(ServiceError):
    """The user's diet or allergens rule the dish out. `code` says which one."""

    def __init__(self, code: str, message: str, hint: str) -> None:
        super().__init__(message, hint)
        self.code = code


class RestaurantClosedError(ServiceError):
    code = "RESTAURANT_CLOSED"


class CartRestaurantConflictError(ServiceError):
    code = "CART_RESTAURANT_CONFLICT"


class InvalidQuantityError(ServiceError):
    code = "INVALID_QUANTITY"


class CartEmptyError(ServiceError):
    code = "CART_EMPTY"


class CartChangedError(ServiceError):
    """The cart, prices, address or food rules are not what the user saw in the preview."""

    code = "CART_CHANGED"


class MaxTotalExceededError(ServiceError):
    code = "MAX_TOTAL_EXCEEDED"


class OutOfDeliveryAreaError(ServiceError):
    code = "OUT_OF_DELIVERY_AREA"


class ConfirmationInvalidError(ServiceError):
    """Made up, or another user's. The answer is the same, so that ids cannot be probed."""

    code = "CONFIRMATION_INVALID"


class ConfirmationExpiredError(ServiceError):
    code = "CONFIRMATION_EXPIRED"


class OrderNotFoundError(ServiceError):
    code = "ORDER_NOT_FOUND"


class CannotCancelError(ServiceError):
    code = "CANNOT_CANCEL"


class EmailTakenError(ServiceError):
    code = "EMAIL_TAKEN"


class RateLimitedError(ServiceError):
    code = "RATE_LIMITED"

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Too many requests.", f"Try again in {retry_after_seconds} seconds.")
        self.retry_after_seconds = retry_after_seconds
