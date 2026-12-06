from django.contrib import admin
from django.http import JsonResponse
from django.urls import path


def _serve_test_stub(_request: object) -> JsonResponse:
    return JsonResponse({"status": "stub"})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("integrations/test/serve-stub/", _serve_test_stub),
]
