from __future__ import annotations

from typing import Protocol

from django.http import HttpRequest
from iopp_http.serve.contracts import ServeCapability, ServeCursor, ServedReadOutcome, ServeRequestScope


class ServeAuthError(Exception):
    def __init__(self, message: str, *, status_code: int = 401) -> None:
        super().__init__(message)
        self.status_code = status_code


class ServeAuthHook(Protocol):
    def __call__(self, request: HttpRequest) -> None:
        """Assert caller identity; raise ServeAuthError when unauthenticated."""


class ServeRateBudgetHook(Protocol):
    def __call__(self, request: HttpRequest, *, capability: ServeCapability) -> bool:
        """Return True when the application rate budget is exhausted (throttle)."""


class ServeReadCallback(Protocol):
    def __call__(
        self,
        request: HttpRequest,
        *,
        scope: ServeRequestScope,
        cursor: ServeCursor | None,
        correlation_ref: str,
    ) -> ServedReadOutcome:
        """Materialize one serve page from application read models."""