/** Defaults and key-handling constants (mirror of core/config.py, single user on the phone). */

export const DEFAULT_CONFIG = {
  provider: 'demo', base_url: '', api_key: '', model: 'demo', analysis_model: '',
  extra: '', json_mode: true,
  profile: { name: '', job: '', city: '', goals: '', interests: '' },
  level: 'B1', daily_work: 3, daily_life: 3,
  plan_minutes: 20,
  review_new_limit: 20, review_daily_limit: 50, fsrs_target_retention: 0.9,
  budget_daily: 0, budget_monthly: 0, budget_alert_pct: 80, budget_hard_stop: false,
  live_check: true, tts_auto: true, voice: '', rate: 1.0,
  recording_retention_days: 0,
  listening_mode: 'sometimes', listen_first: false, onboarded: false, onboarding_step: 0, brief_open: true,
  barge_in: true,
  theme: 'paper', theme_custom: {},
  price_input: '', price_output: '',
  tts_provider: 'deepseek', tts_base_url: 'https://api.deepseek.com', tts_api_key: '', tts_model: '',
  tts_female: 'stella', tts_male: 'tide', tts_coach: 'stella', tts_tags: true, tts_default: 2,
  asr_provider: 'browser', asr_base_url: '', asr_api_key: '', asr_model: '',
  api_keys: {}, tts_api_keys: {}, asr_api_keys: {},
};

export const SECRETS = ['api_key', 'tts_api_key', 'asr_api_key'];

/** Keys are saved per service host, so a key is never sent to another company. */
export const KEY_STORES = {
  api_key: ['api_keys', 'base_url'],
  tts_api_key: ['tts_api_keys', 'tts_base_url'],
  asr_api_key: ['asr_api_keys', 'asr_base_url'],
};
export const KEY_MAPS = new Set(Object.values(KEY_STORES).map(([store]) => store));

/** How long voice recordings are kept (days); 0 keeps them until deleted. */
export const RETENTION_CHOICES = [0, 7, 30, 90, 365];

/** The one local "account" of the app; the web UI still expects a signed-in user. */
export const LOCAL_USER = { id: 1, username: 'me', display_name: '我', migrated: false };
