"""Shared API-facing exceptions."""


class ApiError(Exception):
    """An expected client-facing failure with an HTTP status."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status
