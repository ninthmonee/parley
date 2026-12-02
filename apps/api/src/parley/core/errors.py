"""Shared API-facing exceptions."""


class UpstreamError(Exception):
    """An external service (model, speech) failed; reported to clients as 502.

    Providers subclass this so the HTTP layer can translate their failures
    without importing provider modules. ``status`` is the HTTP status used.
    """

    status = 502
    code = 'upstream'


class SpendGuard:
    """A check run before every paid provider call (installed by services.usage).

    Providers cannot read the account's spending themselves (they must not
    import services), so the service layer sets ``check`` to a callable that
    receives the provider config and a kind ('llm' or 'tts') and returns a
    message when the call must be refused, otherwise None.
    """

    check = None

    @classmethod
    def refusal(cls, cfg, kind):
        return cls.check(cfg, kind) if cls.check else None


class ApiError(Exception):
    """An expected client-facing failure with an HTTP status."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status
