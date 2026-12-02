"""Per-request model usage attribution (see services.usage)."""

from parley.services.usage import capture_request_usage as capture_usage

__all__ = ['capture_usage']
