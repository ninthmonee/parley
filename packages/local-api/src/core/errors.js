/** Errors shared by services and the local router (mirror of core/errors.py). */

/** An expected client-facing failure with an HTTP status. */
export class ApiError extends Error {
  constructor(message, status = 400) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

/** An external service (model, speech) failed; reported as 502 unless a subclass says otherwise. */
export class UpstreamError extends Error {
  constructor(message) {
    super(message);
    this.name = 'UpstreamError';
  }
  get status() { return 502; }
  get code() { return 'upstream'; }
}

/**
 * Check run before every paid provider call. services/usage installs `check`;
 * it returns a refusal message or null.
 */
export const SpendGuard = {
  check: null,
  async refusal(cfg, kind) {
    return this.check ? this.check(cfg, kind) : null;
  },
};
