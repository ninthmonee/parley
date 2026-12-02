"""Request IDs and the application log.

Every HTTP request gets an ID (or keeps a sane ``X-Request-ID`` sent by the
client). It is returned in the response header, written on the request's log
line, stored with any model or speech call the request makes, and shown to the
user when something fails, so a problem report can be traced to the exact
calls behind it.
"""
import contextvars
import logging
import os
import re
import sys
import uuid

log = logging.getLogger('parley')

_request_id = contextvars.ContextVar('parley_request_id', default=None)
_VALID_ID = re.compile(r'^[A-Za-z0-9._-]{8,64}$')


def request_id():
    """The ID of the request being handled (None outside a request)."""
    return _request_id.get()


def new_request_id(incoming=None):
    if incoming and _VALID_ID.match(incoming):
        return incoming
    return uuid.uuid4().hex[:16]


def bind_request_id(value):
    return _request_id.set(value)


def reset_request_id(token):
    _request_id.reset(token)


def fields(**values):
    """``key=value`` pairs for a log line; values with spaces are quoted."""
    parts = []
    for key, value in values.items():
        if value is None or value == '':
            continue
        text = str(value)
        if any(ch.isspace() for ch in text) or '"' in text:
            text = '"' + text.replace('"', '\\"') + '"'
        parts.append(f'{key}={text}')
    return ' '.join(parts)


def configure_logging():
    """Send the ``parley`` log to stderr once (level from PARLEY_LOG_LEVEL, default INFO)."""
    if log.handlers:
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
    log.addHandler(handler)
    log.setLevel(os.environ.get('PARLEY_LOG_LEVEL', 'INFO').upper())
    log.propagate = False
