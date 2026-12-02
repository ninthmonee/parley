/**
 * The port must give exactly what the Python back end gives for the same input.
 * Fixtures come from tools/golden.py (run it after changing either side).
 */
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { test } from 'node:test';

const MODULES = {
  'parley.content.prompts': '../src/content/prompts.js',
  'parley.content.synonyms': '../src/content/synonyms.js',
  'parley.content.review_prompts': '../src/content/review_prompts.js',
  'parley.content.grammar': '../src/content/grammar.js',
  'parley.content.story': '../src/content/story.js',
  'parley.providers.pricing': '../src/providers/pricing.js',
  'parley.providers.asr': '../src/providers/asr.js',
  'parley.providers.tts': '../src/providers/tts.js',
  'parley.providers.llm': '../src/providers/llm.js',
  __golden__: './golden-helpers.js',
};

const camel = name => name.replace(/^_+/, '').replace(/_([a-z0-9])/g, (_, c) => c.toUpperCase());
const dir = new URL('./golden/', import.meta.url);

for (const file of readdirSync(dir).filter(f => f.endsWith('.json'))) {
  const rows = JSON.parse(readFileSync(new URL(file, dir), 'utf8'));
  rows.forEach((row, index) => {
    test(`${file} #${index} ${row.function}`, async () => {
      const path = MODULES[row.module];
      assert.ok(path, `no JS module mapped for ${row.module}`);
      const mod = await import(path);
      const fn = mod[camel(row.function)];
      assert.equal(typeof fn, 'function', `${camel(row.function)} missing in ${path}`);
      const args = structuredClone(row.args);
      if ('error' in row) {
        await assert.rejects(async () => fn(...args));
        return;
      }
      const result = JSON.parse(JSON.stringify(await fn(...args)));
      assert.deepEqual(result, row.ok);
    });
  });
}
