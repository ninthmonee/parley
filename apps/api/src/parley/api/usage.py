"""Per-request model usage attribution."""

from contextlib import contextmanager

from parley.providers import llm
from parley.services.usage import record_usage, request_conversation_id


@contextmanager
def capture_usage(path: str, job_id=None):
    """Record every model call made while handling one request."""
    conversation_id = request_conversation_id(path)
    with llm.capture_usage(lambda event: record_usage(event, conversation_id, job_id)):
        yield
