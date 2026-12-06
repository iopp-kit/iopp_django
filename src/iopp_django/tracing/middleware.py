from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

from iopp_django.tracing.settings import is_tracing_enabled


class DjangoTracingMiddleware:
    """Opt-in server spans for Django requests; never reads request bodies."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not is_tracing_enabled():
            return self.get_response(request)
        try:
            from opentelemetry import trace
            from opentelemetry.trace import SpanKind
        except ImportError:
            return self.get_response(request)
        tracer = trace.get_tracer("iopp_django.tracing")
        span_name = f"{request.method} {request.path}"
        attributes: dict[str, str | int] = {
            "http.method": request.method,
            "http.route": request.path,
        }
        with tracer.start_as_current_span(
            span_name,
            kind=SpanKind.SERVER,
            attributes=attributes,
        ) as span:
            response = self.get_response(request)
            span.set_attribute("http.status_code", response.status_code)
            return response