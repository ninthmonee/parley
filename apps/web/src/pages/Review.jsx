import { useEffect, useRef, useState } from 'react';
import { LuEye, LuMic, LuWandSparkles } from 'react-icons/lu';
import { api, invalidate, useQuery } from '../lib/api.js';
import { useSettings } from '../lib/settings.js';
import { Voice, useDictation } from '../lib/voice.js';
import { Button, Empty, ErrorBox, IconButton, Kbd, LinkButton, LoadingPanel, PageHead, Tag, useToast } from '@parley/ui';
import { SayRow } from '../components.jsx';
import { Diff, cx, shortDate } from '../lib/util.jsx';
import '../styles/review-v3.css';

const FILTERS = [
  ['all', '全部'],
  ['word', '单词'],
  ['sentence', '句子'],
];

const RATINGS = [
  ['again', '忘记了', '1'],
  ['hard', '有点模糊', '2'],
  ['good', '记住了', '3'],
  ['easy', '太简单了', '4'],
];

const EMPTY_DONE = { again: 0, hard: 0, good: 0, easy: 0 };

function entryTypeOf(item) {
  return item?.entry_type === 'word' ? 'word' : 'sentence';
}

function queueKey(item) {
  if (item?.entry_type === 'word') return 'word';
  return `${item?.entry_type || 'sentence'}:${item?.review?.phase || item?.kind || 'produce'}`;
}

/* Shuffle across cards, then greedily avoid two identical card types in a row. */
function mixQueue(items) {
  const pool = [...items];
  for (let i = pool.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [pool[i], pool[j]] = [pool[j], pool[i]];
  }
  const out = [];
  let last = null;
  while (pool.length) {
    let idx = pool.findIndex(item => queueKey(item) !== last);
    if (idx < 0) idx = 0;
    const [next] = pool.splice(idx, 1);
    out.push(next);
    last = queueKey(next);
  }
  return out;
}

function dueCount(counts, type) {
  if (!counts) return null;
  if (type !== 'all') return counts[type]?.due ?? null;
  if (counts.all?.due != null) return counts.all.due;
  const word = counts.word?.due;
  const sentence = counts.sentence?.due;
  return word == null && sentence == null ? null : (word || 0) + (sentence || 0);
}

function totalCount(counts, type) {
  if (!counts) return null;
  if (type !== 'all') return counts[type]?.total ?? null;
  if (counts.all?.total != null) return counts.all.total;
  const word = counts.word?.total;
  const sentence = counts.sentence?.total;
  return word == null && sentence == null ? null : (word || 0) + (sentence || 0);
}

function intervalText(preview) {
  const days = Number(preview?.interval_days);
  if (Number.isFinite(days)) {
    if (days <= 0) {
      const due = preview?.due ? new Date(preview.due) : null;
      if (due && !Number.isNaN(due.getTime())) {
        const minutes = Math.round((due.getTime() - Date.now()) / 60000);
        if (minutes >= 1) return minutes >= 60 ? `${Math.round(minutes / 60)} 小时后` : `${minutes} 分钟后`;
      }
      return '马上';
    }
    if (days < 1) {
      const minutes = Math.max(1, Math.round(days * 1440));
      return minutes >= 60 ? `${Math.round(minutes / 60)} 小时后` : `${minutes} 分钟后`;
    }
    return `${Math.round(days)} 天后`;
  }
  if (preview?.due) return shortDate(preview.due);
  return '稍后';
}

function reviewPreview(item, key) {
  const direct = item?.preview?.[key] || item?.fsrs?.preview?.[key]
    || item?.review?.preview?.[key] || item?.review_preview?.preview?.[key];
  if (direct) return direct;
  const days = item?.fsrs?.interval_days;
  if (key === 'again') return { interval_days: Math.min(Number(days) || 0, 0.007) };
  if (key === 'hard') return { interval_days: Number(days) ? Math.max(1, Number(days) * 0.6) : 1 };
  if (key === 'good') return { interval_days: Number(days) || 1 };
  return { interval_days: Math.max(1, Number(days) || 1) * 1.3 };
}

export default function Review() {
  const [filter, setFilter] = useState('all');
  const reviewKey = `/api/review?type=${filter}`;
  const { data, error, reload } = useQuery(reviewKey, undefined, { revalidate: true });
  const [queue, setQueue] = useState(null);
  const [idx, setIdx] = useState(0);
  const [done, setDone] = useState(EMPTY_DONE);
  const [startTotal, setStartTotal] = useState(0);
  const queueFilter = useRef(null);

  useEffect(() => {
    if (!data) return;
    if (queueFilter.current === filter) return;
    const items = mixQueue((data.items || []).filter(i => filter === 'all' || entryTypeOf(i) === filter));
    queueFilter.current = filter;
    setQueue(items);
    setIdx(0);
    setDone(EMPTY_DONE);
    setStartTotal(data.queue_total ?? data.total ?? items.length);
  }, [data, filter]);

  const counts = data?.counts;
  const rated = done.again + done.hard + done.good + done.easy;
  const allDue = dueCount(counts, 'all');
  const todayTotal = totalCount(counts, 'all') ?? startTotal;
  const remaining = Math.max(0, startTotal - rated);
  const finished = queue !== null && idx >= queue.length;
  const switching = queueFilter.current !== filter;

  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;

  return (
    <div className="page narrow">
      <div data-tour="review">
        <PageHead title="复习" sub="生词、错句和收藏的表达，会按遗忘规律回来找你。错句先改错，再中译英，最后去提示输出。">
          {queue && <span className="muted small">{finished ? `已完成 ${rated} / ${startTotal}` : `${idx + 1} / ${queue.length}`}</span>}
        </PageHead>
        <div className="review-filters" role="tablist" aria-label="复习内容">
          {FILTERS.map(([key, label]) => {
            const due = dueCount(counts, key);
            return (
              <button key={key} type="button" role="tab" aria-selected={filter === key}
                className={cx('review-filter', filter === key && 'on')} onClick={() => setFilter(key)}>
                <span>{label}</span>
                <b>{due == null ? '—' : due}</b>
                <small>到期</small>
              </button>
            );
          })}
        </div>
        {data?.limits && (
          <div className="review-limits">
            <span>今日新卡 {data.limits.new_done_today} / {data.limits.new_limit || '不限'}</span>
            <span>今日复习 {data.limits.review_done_today} / {data.limits.review_limit || '不限'}</span>
            <span className="muted">到期：新卡 {data.limits.new_due} · 复习 {data.limits.review_due}</span>
          </div>
        )}
        {data?.calibration?.samples >= 10 && (
          <div className="review-calibration">
            <b>FSRS 校准</b>
            <span>{data.calibration.note_zh}</span>
          </div>
        )}
      </div>

      <div className="review-body">
      {queue === null || switching ? <LoadingPanel label="正在换成这一组复习…" minHeight={420} /> : !queue.length ? (
        <Empty title={`今天没有到期的${filter === 'word' ? '生词' : filter === 'sentence' ? '句子' : '内容'}`}
          action={<LinkButton variant="primary" href="#today">去练一场新对话</LinkButton>}>
          {data?.limits && (data.limits.new_remaining === 0 || data.limits.review_remaining === 0)
            ? '今天的新卡或复习额度已经用完，剩下的内容会留到明天。'
            : (allDue || 0) > 0 ? '试试切换到别的分类，或者去笔记本收藏新的表达。' : '新的生词和错句会在明天出现在这里。'}
        </Empty>
      ) : finished ? (
        <div className="steps-card review-done">
          <p className="eyebrow">今天的复习</p>
          <h2>这一轮完成了</h2>
          <p className="muted">
            今日总量 {startTotal || todayTotal} 条，剩余 {remaining} 条。记住 {done.good}，太简单 {done.easy}，模糊 {done.hard}，忘记 {done.again}。
          </p>
          <div className="review-done-counts">
            <span>单词 {queue.filter(i => entryTypeOf(i) === 'word').length}</span>
            <span>句子 {queue.filter(i => entryTypeOf(i) === 'sentence').length}</span>
            <span>还到期 {remaining} 条</span>
          </div>
          <div className="row gap-sm wrap" style={{ marginTop: 20 }}>
            <LinkButton variant="primary" href="#today">去今日排练</LinkButton>
            <LinkButton href="#notebook">看笔记本</LinkButton>
          </div>
        </div>
      ) : (
        <>
          <div className="progress"><i style={{ width: `${(idx / queue.length) * 100}%` }} /></div>
          <Card key={queue[idx].id} item={queue[idx]}
            onRated={r => {
              setDone(d => ({ ...d, [r]: (d[r] || 0) + 1 }));
              setIdx(i => i + 1);
              invalidate('/api/review');
            }} />
        </>
      )}
      </div>
    </div>
  );
}

function Card({ item, onRated }) {
  const { settings } = useSettings();
  const toast = useToast();
  const [extraPractice, setExtraPractice] = useState(null);
  const d = extraPractice
    ? { ...(item.data || {}), practice: { ...(item.data?.practice || {}), ...extraPractice } }
    : (item.data || {});
  const entryType = entryTypeOf(item);
  const word = entryType === 'word';
  const meta = item.review || item.review_preview || {};
  const stage = Number(item.stage) || 0;
  const hasZh = !!(d.practice?.prompt_zh || d.zh || d.meaning_zh);
  const hasSituation = !!(d.practice?.situation_zh || d.situation_zh);
  const answers = d.practice?.answers ?? d.practice?.accepted ?? d.practice?.alternatives ?? d.practice?.answer;
  const hasAnswers = Array.isArray(answers) ? answers.some(Boolean) : !!answers;
  const missingPractice = !word && item.kind === 'mistake'
    && (!d.practice?.prompt_zh || !hasAnswers || !d.practice?.situation_zh);
  const fallbackMode = word ? 'produce'
    : item.kind !== 'mistake' ? 'produce'
      : stage <= 0 && d.original ? 'fix'
        : stage <= 1 && hasZh ? 'translate'
          : hasSituation ? 'situation' : 'cloze';
  const mode = meta.mode || fallbackMode;
  const phaseIndex = Number(meta.phase_index) || ({ fix: 1, translate: 2, situation: 3, speak: 3, cloze: 3 }[mode] || 1);

  let ask, prompt, context, reference;
  if (word) {
    ask = meta.ask || '看中文释义，回忆英文词形：';
    prompt = meta.prompt || d.meaning_zh || d.example_zh || d.context || '生词';
    context = '';
    reference = meta.reference || d.headword || d.word || d.en || '';
  } else if (item.kind === 'mistake' && mode === 'fix') {
    ask = '这是你之前说过的一句话，有错。先改成正确说法：';
    prompt = d.original;
    reference = d.corrected;
    context = settings.error_types?.[d.type] || d.type;
  } else if (item.kind === 'mistake' && mode === 'translate') {
    ask = '不看原句，用英文表达：';
    prompt = d.practice?.prompt_zh || d.zh || d.meaning_zh || '把这句话说成英文';
    reference = d.practice?.answer || d.corrected || '';
    context = d.explanation_zh;
  } else if (item.kind === 'mistake' && mode === 'situation') {
    ask = '根据这个场景，用英文说出来：';
    prompt = d.practice?.situation_zh || d.situation_zh || d.practice?.prompt_zh || d.zh || '把这个场景说出来';
    reference = d.practice?.answer || d.corrected || '';
    context = d.explanation_zh;
  } else if (item.kind === 'mistake' && mode === 'speak') {
    ask = '不看提示，直接口头说出来（可点麦克风）：';
    prompt = d.practice?.situation_zh || d.situation_zh || d.practice?.prompt_zh || d.zh || '用英文说出来';
    reference = d.practice?.answer || d.corrected || '';
    context = d.explanation_zh;
  } else if (item.kind === 'mistake') {
    ask = '补全正确句子里遮住的词：';
    prompt = '';
    reference = d.corrected || '';
    context = d.explanation_zh;
  } else {
    ask = '用一个地道的英文表达说出：';
    prompt = d.zh || d.en || '';
    reference = d.en || d.corrected || '';
    context = d.usage_zh;
  }
  if (mode === 'cloze') ask = '补全这句话里遮住的词：';
  const wordContext = word ? [d.ipa, d.pos].filter(Boolean).join(' · ') : '';
  prompt = meta.prompt || prompt;
  reference = meta.reference || meta.better || reference;
  context = word ? (meta.hint_zh || d.usage_zh || d.context || '') : (meta.hint_zh || context);

  const [answer, setAnswer] = useState('');
  const [result, setResult] = useState(null);
  const [checking, setChecking] = useState(false);
  const [rating, setRating] = useState(null);
  const [confirmRating, setConfirmRating] = useState(null);
  const [enriching, setEnriching] = useState(false);
  const field = useRef(null);
  const dict = useDictation((v, err) => (err ? toast(err) : setAnswer(v)));

  const check = async () => {
    if (!answer.trim() || checking) return;
    dict.stop();
    setChecking(true);
    try {
      const r = await api('/api/review/check', { id: item.id, mode, answer: answer.trim() });
      setResult(r);
      if (!(word && mode === 'recognize')) Voice.speak(r.better || reference);
    } catch (e) {
      toast(e.message, { tone: 'warn' });
    }
    setChecking(false);
  };
  const reveal = () => {
    setResult({ revealed: true });
    Voice.speak(word ? (d.headword || prompt) : reference);
  };
  const enrich = async () => {
    if (enriching) return;
    setEnriching(true);
    try {
      const out = await api(`/api/items/${item.id}/enrich`, {});
      setExtraPractice(out.data?.practice || {});
      toast('中文提示和情境已补齐');
    } catch (e) {
      toast(e.message, { tone: 'warn' });
    }
    setEnriching(false);
  };
  const rate = async r => {
    if (rating) return;
    setConfirmRating(null);
    setRating(r);
    try {
      await api('/api/review/rate', { id: item.id, result: r });
      onRated(r);
    } catch (e) {
      toast(e.message, { tone: 'warn' });
      setRating(null);
    }
  };
  const requestRate = r => {
    if (rating) return;
    if ((r === 'good' || r === 'easy') && result?.verdict && result.verdict !== 'correct') {
      setConfirmRating(r);
      return;
    }
    rate(r);
  };
  const suggest = result?.revealed ? null : result?.verdict === 'correct' ? 'good' : result?.verdict === 'close' ? 'hard' : 'again';

  useEffect(() => {
    const on = e => {
      if (!result) return;
      if (e.target.tagName === 'TEXTAREA' && e.key !== 'Enter') return;
      const hit = RATINGS.find(([, , key]) => key === e.key);
      if (hit) requestRate(hit[0]);
      if (e.key === 'Enter' && suggest) { e.preventDefault(); requestRate(suggest); }
    };
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  });

  const better = result?.better || reference;
  const missing = Array.isArray(result?.missing) ? result.missing : [];
  const extra = Array.isArray(result?.extra) ? result.extra : [];
  const matched = Array.isArray(result?.matched) ? result.matched : [];
  const fsrs = item.fsrs || {};
  const kindLabel = word ? '生词' : item.kind === 'mistake' ? '错句' : '表达';

  return (
    <div className="card review-card">
      <div className="card-kind">
        <Tag tone={word ? 'life' : item.kind === 'mistake' ? '' : 'life'}>{kindLabel}</Tag>
        {!word && item.kind === 'mistake' && (
          <span className="phase-dots" role="img" aria-label={`第 ${phaseIndex} / 3 阶段`}>
            {[1, 2, 3].map(n => <i key={n} className={cx(n <= phaseIndex && 'on', n === phaseIndex && 'now')} />)}
          </span>
        )}
        {word && d.pos && <Tag>{d.pos}</Tag>}
        {fsrs.reps != null && <span className="muted small review-reps">第 {fsrs.reps + 1} 次复习</span>}
        {missingPractice && !result && (
          <Button size="sm" variant="ghost" icon={<LuWandSparkles />} loading={enriching}
            onClick={enrich} className="review-enrich">补齐提示</Button>
        )}
      </div>
      <p className="card-ask">{ask}</p>
      <div className={cx('card-prompt', !word && mode === 'fix' && 'wrongline')}>{prompt}</div>
      {word && wordContext && <p className="review-word-meta">{wordContext}</p>}
      {context && <p className="card-context">{context}</p>}
      <form className="answer-box" onSubmit={e => { e.preventDefault(); check(); }}>
        <textarea ref={field} rows={2} value={answer} autoFocus disabled={!!result} onChange={e => setAnswer(e.target.value)}
          placeholder={word
            ? (meta.placeholder || '写下对应的英文生词…')
            : mode === 'cloze' ? '补上遮住的词，或写出完整句子…' : '写下或说出你的答案'} aria-label="你的答案"
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && !result) { e.preventDefault(); check(); } }} />
        {dict.supported && !result && <IconButton label="语音输入" className={cx('mic', dict.listening && 'listening')} onClick={() => dict.toggle(answer)}><LuMic /></IconButton>}
      </form>
      {!result && (
        <div className="card-actions">
          <Button variant="primary" loading={checking} disabled={!answer.trim()} onClick={check}>检查 <Kbd>Enter</Kbd></Button>
          <Button variant="ghost" icon={<LuEye />} onClick={reveal}>不会，直接看答案</Button>
        </div>
      )}
      {result && (
        <div className="result">
          {result.verdict && (
            <div className="result-heading">
              <div className={cx('result-verdict', result.verdict)}>
                {{ correct: '说对了', close: '差一点', wrong: '还不对' }[result.verdict]}
              </div>
              {result.score != null && (
                <span className="result-score">
                  {Number(result.score) <= 1 ? Math.round(Number(result.score) * 100) : Math.round(Number(result.score))} 分
                </span>
              )}
            </div>
          )}
          {result.feedback_zh && <p className="fb">{result.feedback_zh}</p>}
          {result.verdict && result.verdict !== 'correct' && answer && <p className="fb"><Diff from={answer} to={better} /></p>}
          {word && mode === 'recognize'
            ? <div className="ref">{better}</div>
            : <SayRow text={better}><div className="ref">{better}</div></SayRow>}
          {word && (d.example || d.example_zh) && (
            <p className="review-word-example">
              {d.example && <i>{d.example}</i>}
              {d.example_zh && <span>{d.example_zh}</span>}
            </p>
          )}
          {result.better && result.better !== reference && <p className="fb muted">参考：{reference}</p>}
          {(missing.length > 0 || extra.length > 0 || matched.length > 0) && (
            <div className="review-tokens" aria-label="代码对比结果">
              {matched.length > 0 && (
                <div><span className="review-token-label">命中</span>{matched.map((w, i) => <span key={'m' + i} className="review-token hit">{w}</span>)}</div>
              )}
              {missing.length > 0 && (
                <div><span className="review-token-label">漏词</span>{missing.map((w, i) => <span key={'x' + i} className="review-token miss">{w}</span>)}</div>
              )}
              {extra.length > 0 && (
                <div><span className="review-token-label">多词</span>{extra.map((w, i) => <span key={'e' + i} className="review-token extra">{w}</span>)}</div>
              )}
            </div>
          )}
          <div className="rate rate-four">
            {RATINGS.map(([k, label, key]) => {
              const preview = reviewPreview(item, k);
              return (
                <button key={k} className={cx('btn', result.revealed ? '' : suggest === k && 'suggest')} disabled={!!rating} onClick={() => requestRate(k)}>
                  <span>{label} <Kbd>{key}</Kbd></span>
                  <small>{intervalText(preview)}</small>
                </button>
              );
            })}
          </div>
          {confirmRating && (
            <div className="review-override" role="alert">
              <span>这句还没答对，仍要标记为“{RATINGS.find(([key]) => key === confirmRating)?.[1]}”？</span>
              <div className="row gap-sm">
                <Button size="sm" variant="primary" onClick={() => rate(confirmRating)}>确认</Button>
                <Button size="sm" variant="ghost" onClick={() => setConfirmRating(null)}>取消</Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
