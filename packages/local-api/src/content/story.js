/** Series (connected episodes) and challenge levels (mirror of content/story.py). */
import { isDict, pyJson, truthy } from '../core/py.js';
import { CHALLENGES, EPISODES, PREMISES, SERIES_SCHEMA } from './data.generated.js';
import { SCENARIO_SCHEMA, list, text } from './prompts.js';
import { profileText } from './shared.js';

export { CHALLENGES, EPISODES, PREMISES, SERIES_SCHEMA };

export function seriesMessages(profile, level, premise) {
  const system = 'You are the showrunner of a short slice-of-life drama used for English speaking practice. The learner is the '
    + 'main character and every episode is one spoken conversation between the learner and one cast member. '
    + 'Write grounded, warm, a little funny, with real stakes. Reply with JSON only.';
  const user = `Create season one.
Premise: ${premise}
Learner profile:
${profileText(profile)}
- English level: ${level}

Requirements:
- 4-5 recurring cast members with distinct personalities, mixed genders. At least one ally and one difficult person.
- Exactly ${EPISODES} episodes, about half "work" and half "life". Stakes rise; later episodes call back to earlier ones
  (promises made, problems left open, relationships that changed). Episode ${EPISODES} is a satisfying finale.
- Each episode needs a clear goal the learner must reach by talking (ask, explain, negotiate, apologise, persuade, comfort, celebrate…).
- Vary which cast member each episode is with; the main characters appear several times.
Return JSON exactly in this shape:
${SERIES_SCHEMA}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

export function cleanSeries(raw) {
  const cast = [];
  for (const c of list(raw.cast, 6)) {
    if (isDict(c) && text(c.name)) {
      cast.push({
        name: text(c.name, 40), gender: ['female', 'male'].includes(c.gender) ? c.gender : '',
        role: text(c.role, 80), relation_zh: text(c.relation_zh, 80),
        persona_zh: text(c.persona_zh, 300), voice: text(c.voice, 300),
      });
    }
  }
  const names = new Set(cast.map(c => c.name.toLowerCase()));
  const episodes = [];
  list(raw.episodes, EPISODES).forEach((e, i) => {
    if (!isDict(e) || !text(e.beat_zh)) return;
    let partner = text(e.partner, 40);
    if (!names.has(partner.toLowerCase()) && cast.length) partner = cast[i % cast.length].name;
    episodes.push({
      no: episodes.length + 1, title: text(e.title, 120), title_zh: text(e.title_zh, 120),
      category: e.category === 'life' ? 'life' : 'work', partner, beat_zh: text(e.beat_zh, 500),
    });
  });
  const out = {
    title: text(raw.title, 120), title_zh: text(raw.title_zh, 120),
    premise_zh: text(raw.premise_zh, 800), your_role_zh: text(raw.your_role_zh, 200),
    setting_zh: text(raw.setting_zh, 300), cast, episodes,
  };
  if (cast.length < 2 || episodes.length < 3 || !out.title) throw new Error('incomplete series');
  return out;
}

export function castMember(series, name) {
  return series.cast.find(c => c.name.toLowerCase() === String(name || '').toLowerCase()) ?? series.cast[0];
}

export function episodeMessages(series, ep, recaps, level, weak) {
  const partner = castMember(series, ep.partner);
  const history = recaps.map(([n, r]) => `- Episode ${n}: ${r}`).join('\n') || '- (this is the first episode)';
  const system = 'You turn one episode outline of a drama into a speaking-practice scenario for a Chinese learner of English. '
    + 'Keep continuity with what already happened. Reply with JSON only.';
  const user = `Season: ${series.title} / ${series.title_zh}
Premise: ${series.premise_zh}
Setting: ${series.setting_zh}
Learner plays: ${series.your_role_zh}
Cast: ${pyJson(series.cast)}

What has happened so far (from the learner's actual conversations):
${history}

Now write Episode ${ep.no}: ${ep.title} / ${ep.title_zh} (${ep.category})
Outline: ${ep.beat_zh}
The learner talks with ${partner.name} (${partner.role}). Use exactly that cast member as "partner", with the same gender, persona and voice.
Adjust the outline if earlier episodes went differently than planned; refer back to earlier events where natural, especially in the opening line.
Learner level: ${level}. Grammar areas to give natural chances to practise: ${truthy(weak) ? weak.join(', ') : 'none'}.
Return JSON {"scenarios": [one scenario]} where the scenario has this shape:
${SCENARIO_SCHEMA}`;
  return [{ role: 'system', content: system }, { role: 'user', content: user }];
}

export function challengeRequest(desc) {
  return `${desc} This is a boss-level challenge: difficulty 3, the partner is realistic but tough and does not give in easily; `
    + 'the goal must be concrete and the success criteria demanding.';
}
