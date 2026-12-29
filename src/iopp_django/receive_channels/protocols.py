from __future__ import annotations

from typing import Protocol

from django.core.files.uploadedfile import UploadedFile
from django.http import HttpRequest
from iopp_http.receive.channels import FileDropDescriptor


class UploadAuthenticityHook(Protocol):
    def verify(self, request: HttpRequest, descriptor: FileDropDescriptor) -> None:
        """Assert trusted pickup; raise UploadAuthenticityError on failure."""


class PayloadStorageHook(Protocol):
    def store(
        self,
        request: HttpRequest,
        descriptor: FileDropDescriptor,
        payload: UploadedFile,
    ) -> str:
        """Persist uploaded bytes and return a durable payload_ref for the envelope."""


class UploadAuthenticityError(Exception):
    def __init__(self, message: str, *, status_code: int = 401) -> None:
        super().__init__(message)
        self.status_code = status_code