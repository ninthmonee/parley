/** Checking one answer against a card, fully locally (mirror of services/review/checking.py). */
import { ApiError } from '../../core/errors.js';
import { intOr, isDict, round, slice } from '../../core/py.js';
import { rt } from '../../core/runtime.js';
import { itemRow } from '../catalog.js';
import {
  bestMeaningResult, cloze, clozeResult, inferEntryType, meaningValues, sentenceAnswers, sentenceReference,
  wordExample, wordFill, wordForm, wordMode, wordUseResult,
} from './cards.js';
import { bestSentenceResult, normalizeText, result, text, tokens, wordResult } from './matching.js';

export async function check(cfg = null, data = null) {
  if (data === null) data = isDict(cfg) ? cfg : {};
  data = data || {};
  const row = await rt.db.get('SELECT * FROM items WHERE id=? AND deleted=0', [intOr(data.id || 0, 0)]);
  if (!row) throw new ApiError('条目不存在', 404);
  const item = itemRow(row);
  let answer = data.answer ?? '';
  if (typeof answer !== 'string') throw new ApiError('answer 必须是文本');
  answer = slice(answer.trim(), 0, 600);
  if (!answer) throw new ApiError('answer 不能为空');

  const entryType = item.entry_type || inferEntryType(item.data);
  let mode;
  let res;
  let reference;
  if (entryType === 'word') {
    data = isDict(item.data) ? item.data : {};
    mode = String(data.mode ?? '') || '';
    if (data.mode === null || data.mode === undefined) mode = '';
    if (!['recognize', 'fill', 'produce', 'use'].includes(mode)) mode = wordMode(item);
    if (mode === 'recognize') {
      res = bestMeaningResult(answer, meaningValues(data));
      reference = res.better;
      const headword = wordForm(data);
      if (normalizeText(answer) === normalizeText(headword)) {
        res = result('wrong', '这是英文词形，试着说出中文意思。', reference, [], [], [headword], 0.2);
      }
    } else if (mode === 'fill') {
      const [, target] = wordFill(data);
      if (target) {
        res = clozeResult(answer, wordExample(data), target);
        reference = res.better;
      } else {
        mode = 'produce';
        reference = wordForm(data);
        res = wordResult(answer, reference);
      }
    } else if (mode === 'use') {
      res = wordUseResult(answer, item);
      reference = res.better;
    } else {
      mode = 'produce';
      reference = wordForm(data);
      res = wordResult(answer, reference);
    }
  } else {
    const requested = data.mode === null || data.mode === undefined ? '' : String(data.mode);
    if (requested === 'cloze') {
      mode = 'cloze';
      reference = sentenceReference(item, 'fix');
      const [, target] = cloze(reference);
      res = clozeResult(answer, reference, target);
    } else {
      mode = ['fix', 'translate', 'situation', 'speak', 'produce'].includes(requested) ? requested : 'produce';
      res = bestSentenceResult(answer, sentenceAnswers(item, mode));
      reference = res.better;
    }
    const original = text((item.data || {}).original);
    if (mode === 'fix' && original && normalizeText(answer) === normalizeText(original)
      && normalizeText(original) !== normalizeText(reference)) {
      res = result('wrong', '这还是原来的错误版本，再看看正确说法。', reference, [], tokens(reference), tokens(answer),
        round(Math.min(res.score, 0.25), 3));
    }
  }
  return { ...res, mode, entry_type: entryType };
}
