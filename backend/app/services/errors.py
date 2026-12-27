"""Errors a user or an assistant can act on. The REST API and the MCP tools both show them."""

from collections.abc import Iterable, Mapping
from typing import Any


class ServiceError(Exception):
    code = "ERROR"

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class InvalidArgumentError(ServiceError):
    code = "INVALID_ARGUMENT"


class GenieBusyError(ServiceError):
    code = "GENIE_BUSY"


class NotLoggedInError(ServiceError):
    code = "NOT_AUTHENTICATED"


class ForbiddenError(ServiceError):
    code = "FORBIDDEN"


class WrongPasswordError(ServiceError):
    """Not "not logged in": the session is fine, so the web app must not end it."""

    code = "WRONG_PASSWORD"


class DemoAccountError(ServiceError):
    code = "DEMO_ACCOUNT"

    def __init__(self) -> None:
        super().__init__(
            "This is a shared demo account, so it can't be changed or deleted.",
            "Sign up for your own account to try this.",
        )


class AddressInUseError(ServiceError):
    code = "ADDRESS_IN_USE"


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


class OfferNotFoundError(ServiceError):
    code = "OFFER_NOT_FOUND"


class OfferNotApplicableError(ServiceError):
    """The offer exists, but the cart is too small for it."""

    code = "OFFER_NOT_APPLICABLE"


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


class CannotRateError(ServiceError):
    code = "CANNOT_RATE"


class GroupAlreadyOpenError(ServiceError):
    code = "GROUP_ALREADY_OPEN"


class GroupClosedError(ServiceError):
    code = "GROUP_CLOSED"


class GroupFullError(ServiceError):
    code = "GROUP_FULL"


class EmailTakenError(ServiceError):
    code = "EMAIL_TAKEN"


class RateLimitedError(ServiceError):
    code = "RATE_LIMITED"

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Too many requests.", f"Try again in {retry_after_seconds} seconds.")
        self.retry_after_seconds = retry_after_seconds


class DailyLimitError(ServiceError):
    code = "DAILY_LIMIT"

    def __init__(self) -> None:
        super().__init__(
            "That is all Genie can answer for you today. The menus, your cart, the Confirm button "
            "and your orders still work.",
            "Try again tomorrow.",
        )


class VoiceUnavailableError(ServiceError):
    code = "VOICE_UNAVAILABLE"

    def __init__(self) -> None:
        super().__init__("Voice is not available right now.", "You can always type.")


class VoiceLimitError(ServiceError):
    """For the rest of the day, so the web app switches voice off."""

    code = "VOICE_LIMIT"

    def __init__(self, message: str) -> None:
        super().__init__(message, "You can always type.")


class NothingHeardError(ServiceError):
    code = "NOTHING_HEARD"


def describe_problems(problems: Iterable[Mapping[str, Any]]) -> str:
    """What pydantic found wrong, without the values, because one could be a password."""
    texts = []
    for problem in problems:
        field = ".".join(str(part) for part in problem["loc"] if part != "body")
        text = problem["msg"].removeprefix("Value error, ")
        texts.append(f"{field}: {text}" if field else text)
    return "; ".join(texts)
