/**
 * Small, conservative synonym groups for deterministic answer comparison
 * (mirror of content/synonyms.py). Deliberately not a general thesaurus.
 */

export const GROUPS = [
  ['buy', 'purchase'],
  ['start', 'begin', 'commence'],
  ['end', 'finish', 'complete'],
  ['help', 'assist'],
  ['need', 'require'],
  ['choose', 'pick', 'select'],
  ['ask', 'request'],
  ['fix', 'repair', 'mend'],
  ['show', 'demonstrate'],
  ['tell', 'inform'],
  ['get', 'receive', 'obtain'],
  ['big', 'large'],
  ['small', 'little'],
  ['quick', 'fast', 'rapid'],
  ['difficult', 'hard', 'tough'],
  ['important', 'key', 'crucial'],
  ['maybe', 'perhaps', 'possibly'],
  ['because', 'since'],
  ['but', 'however'],
  ['problem', 'issue'],
  ['usually', 'normally'],
  ['a lot of', 'lots of', 'plenty of'],
  ['want to', 'would like to'],
  ['find out', 'discover'],
  ['look into', 'investigate'],
  ['set up', 'arrange'],
  ['go over', 'review'],
  ['come up with', 'think of'],
];

const KEY = tokens => tokens.join('\u0000');
export const PHRASE_MAP = new Map();
for (const group of GROUPS) {
  const canonical = group[0].replace(/ /g, '_');
  for (const phrase of group) PHRASE_MAP.set(KEY(phrase.split(/\s+/)), canonical);
}
export const MAX_PHRASE = Math.max(...[...PHRASE_MAP.keys()].map(k => k.split('\u0000').length));

/** Replace known synonym words and phrases with one canonical token. */
export function canonicalTokens(tokens) {
  const out = [];
  let index = 0;
  while (index < tokens.length) {
    let matched = null;
    for (let size = Math.min(MAX_PHRASE, tokens.length - index); size > 0; size -= 1) {
      const key = KEY(tokens.slice(index, index + size));
      if (PHRASE_MAP.has(key)) {
        matched = [PHRASE_MAP.get(key), size];
        break;
      }
    }
    if (matched) {
      out.push(matched[0]);
      index += matched[1];
    } else {
      out.push(tokens[index]);
      index += 1;
    }
  }
  return out;
}
