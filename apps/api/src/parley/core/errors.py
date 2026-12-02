"""Shared API-facing exceptions."""


class UpstreamError(Exception):
    """An external service (model, speech) failed; reported to clients as 502.

    Providers subclass this so the HTTP layer can translate their failures
    without importing provider modules.
    """


class ApiError(Exception):
    """An expected client-facing failure with an HTTP status."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status
