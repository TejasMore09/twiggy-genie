"""Every REST error has the same shape as an MCP tool error: code, message and hint."""

from typing import cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.services.errors import RateLimitedError, ServiceError

STATUS = {
    "INVALID_ARGUMENT": 422,
    "NOT_AUTHENTICATED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "RESTAURANT_NOT_FOUND": 404,
    "DISH_NOT_FOUND": 404,
    "DISH_NOT_IN_CART": 404,
    "CONFIRMATION_INVALID": 404,
    "ORDER_NOT_FOUND": 404,
    "INVALID_QUANTITY": 422,
    # The request makes sense, but not for this user, restaurant or cart right now.
    "ALLERGEN_CONFLICT": 409,
    "DIET_CONFLICT": 409,
    "RESTAURANT_CLOSED": 409,
    "CART_RESTAURANT_CONFLICT": 409,
    "CART_EMPTY": 409,
    "CART_CHANGED": 409,
    "MAX_TOTAL_EXCEEDED": 409,
    "OUT_OF_DELIVERY_AREA": 409,
    "CONFIRMATION_EXPIRED": 409,
    "CANNOT_CANCEL": 409,
    "EMAIL_TAKEN": 409,
    "RATE_LIMITED": 429,
}


async def service_error(_: Request, error: Exception) -> JSONResponse:
    error = cast(ServiceError, error)
    headers = {}
    if isinstance(error, RateLimitedError):
        headers["Retry-After"] = str(error.retry_after_seconds)
    return JSONResponse(
        {"code": error.code, "message": error.message, "hint": error.hint},
        status_code=STATUS.get(error.code, 400),
        headers=headers,
    )


async def validation_error(_: Request, error: Exception) -> JSONResponse:
    """FastAPI's own reply repeats the input, which could be a password."""
    problems = []
    for problem in cast(RequestValidationError, error).errors():
        field = ".".join(str(part) for part in problem["loc"] if part != "body")
        text = problem["msg"].removeprefix("Value error, ")
        problems.append(f"{field}: {text}" if field else text)
    return JSONResponse(
        {"code": "INVALID_ARGUMENT", "message": "; ".join(problems), "hint": ""}, status_code=422
    )


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ServiceError, service_error)
    app.add_exception_handler(RequestValidationError, validation_error)
