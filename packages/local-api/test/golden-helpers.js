/** JavaScript twins of the helper functions in tools/golden.py. */
import { respond } from '../src/content/demo.js';

export function demoRespond(task, messages) {
  const out = respond(task, messages);
  try { return JSON.parse(out); } catch { return out; }
}
