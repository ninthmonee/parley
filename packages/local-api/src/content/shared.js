/** Helpers several prompt modules share (prompts.py's _profile_text and friends). */

const S = value => (value === null || value === undefined ? '' : String(value));

export function profileText(profile) {
  const lines = [];
  for (const [key, label] of [['name', 'Name'], ['job', 'Occupation'], ['city', 'Lives in'],
    ['goals', 'Goals'], ['interests', 'Interests']]) {
    if (S(profile?.[key]).trim()) lines.push(`- ${label}: ${S(profile[key]).trim()}`);
  }
  return lines.join('\n') || '- (no profile given; use broadly relevant situations for an adult professional)';
}

export function stripChars(value, chars) {
  let start = 0;
  let end = value.length;
  while (start < end && chars.includes(value[start])) start += 1;
  while (end > start && chars.includes(value[end - 1])) end -= 1;
  return value.slice(start, end);
}
