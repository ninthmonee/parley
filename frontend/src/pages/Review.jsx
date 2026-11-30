import { useEffect, useRef, useState } from 'react';
import { LuEye, LuMic } from 'react-icons/lu';
import { api, invalidate, useQuery } from '../lib/api.js';
import { useSettings } from '../lib/settings.js';
import { Voice, useDictation } from '../lib/voice.js';
import { Button, Empty, ErrorBox, IconButton, Kbd, LinkButton, PageHead, Skeleton, Tag, useToast } from '../ui.jsx';
import { SayRow } from '../components.jsx';
import { Diff, cx } from '../lib/util.jsx';

const INTERVALS = [1, 3, 7, 14, 30, 60];

export default function Review() {
  const { data, error, reload } = useQuery('/api/review', undefined, { revalidate: true });
  const [queue, setQueue] = useState(null);
  const [idx, setIdx] = useState(0);
  const [done, setDone] = useState({ good: 0, hard: 0, again: 0 });
  useEffect(() => { if (data && queue === null) setQueue(data.items); }, [data, queue]);

  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  if (!queue) return <div className="page narrow"><Skeleton lines={6} /></div>;
  if (!queue.length) {
    return (
      <div className="page narrow">
        <PageHead title="复习" sub="你在对话和语法练习里说错的句子、收藏的表达，会按遗忘规律回来找你。" />
        <Empty title="今天没有到期的内容" action={<LinkButton variant="primary" href="#today">去练一场新对话</LinkButton>}>新的错句会在第二天出现在这里。</Empty>
      </div>
    );
  }
  if (idx >= queue.length) {
    const total = done.good + done.hard + done.again;
    return (
      <div className="page narrow">
        <div className="steps-card">
          <h2>热身完成</h2>
          <p className="muted">复习了 {total} 条：记住 {done.good}，模糊 {done.hard}，忘记 {done.again}。忘记和模糊的明天会再出现。</p>
          <div className="row gap-sm" style={{ marginTop: 20 }}><LinkButton variant="primary" href="#today">去今日排练</LinkButton><LinkButton href="#notebook">看笔记本</LinkButton></div>
        </div>
      </div>
    );
  }
  return (
    <div className="page narrow">
      <PageHead title="复习"><span className="muted">{idx + 1} / {queue.length}</span></PageHead>
      <div className="progress"><i style={{ width: `${(idx / queue.length) * 100}%` }} /></div>
      <Card key={queue[idx].id} item={queue[idx]} onRated={r => { setDone(d => ({ ...d, [r]: d[r] + 1 })); setIdx(i => i + 1); invalidate('/api/review'); }} />
    </div>
  );
}

function Card({ item, onRated }) {
  const { settings } = useSettings();
  const toast = useToast();
  const d = item.data;
  const mode = item.kind === 'mistake' ? (d.original && (item.stage % 2 === 0 || !d.practice?.prompt_zh) ? 'fix' : 'produce') : 'produce';
  let ask, prompt, ctx, reference;
  if (item.kind === 'mistake' && mode === 'fix') { ask = '这是你之前说过的一句话，有错。说出正确版本：'; prompt = d.original; reference = d.corrected; ctx = settings.error_types?.[d.type]; }
  else if (item.kind === 'mistake') { ask = '用英文说出这句话，注意之前错过的规则：'; prompt = d.practice.prompt_zh; reference = d.practice.answer; ctx = d.explanation_zh; }
  else { ask = '用一个地道的英文表达说出：'; prompt = d.zh; reference = d.en; ctx = d.usage_zh; }

  const [answer, setAnswer] = useState('');
  const [result, setResult] = useState(null); // {verdict, feedback_zh, better} or {revealed:true}
  const [checking, setChecking] = useState(false);
  const [rating, setRating] = useState(null);
  const field = useRef(null);
  const dict = useDictation((v, err) => (err ? toast(err) : setAnswer(v)));

  const check = async () => {
    if (!answer.trim() || checking) return;
    dict.stop();
    setChecking(true);
    try { const r = await api('/api/review/check', { id: item.id, mode, answer: answer.trim() }); setResult(r); Voice.speak(r.better || reference); }
    catch (e) { toast(e.message, { tone: 'warn' }); }
    setChecking(false);
  };
  const reveal = () => { setResult({ revealed: true }); Voice.speak(reference); };
  const rate = async r => {
    if (rating) return;
    setRating(r);
    try { await api('/api/review/rate', { id: item.id, result: r }); onRated(r); }
    catch (e) { toast(e.message, { tone: 'warn' }); setRating(null); }
  };
  const suggest = result?.verdict === 'correct' ? 'good' : result?.verdict === 'close' ? 'hard' : 'again';

  useEffect(() => {
    const on = e => {
      if (!result) return;
      if (e.target.tagName === 'TEXTAREA' && e.key !== 'Enter') return;
      if (e.key === '1') rate('again');
      if (e.key === '2') rate('hard');
      if (e.key === '3') rate('good');
      if (e.key === 'Enter') { e.preventDefault(); rate(suggest); }
    };
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  });

  const better = result?.better || reference;
  return (
    <div className="card">
      <div className="card-kind"><Tag tone={item.kind === 'mistake' ? '' : 'life'}>{item.kind === 'mistake' ? (d.source === 'grammar' ? '语法错题' : '错句重练') : '表达'}</Tag></div>
      <p className="card-ask">{ask}</p>
      <div className={cx('card-prompt', mode === 'fix' && 'wrongline')}>{prompt}</div>
      {ctx && <p className="card-context">{ctx}</p>}
      <form className="answer-box" onSubmit={e => { e.preventDefault(); check(); }}>
        <textarea ref={field} rows={2} value={answer} autoFocus disabled={!!result} onChange={e => setAnswer(e.target.value)}
          placeholder="写下或说出你的答案" aria-label="你的答案"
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
          {result.verdict && <div className={cx('result-verdict', result.verdict)}>{{ correct: '说对了', close: '差一点', wrong: '还不对' }[result.verdict]}</div>}
          {result.feedback_zh && <p className="fb">{result.feedback_zh}</p>}
          {result.verdict && result.verdict !== 'correct' && answer && <p className="fb"><Diff from={answer} to={better} /></p>}
          <SayRow text={better}><div className="ref">{better}</div></SayRow>
          {result.better && result.better !== reference && <p className="fb muted">参考：{reference}</p>}
          <div className="rate">
            {[['again', '忘记了', '明天再来', '1'], ['hard', '有点模糊', '明天再来', '2'], ['good', '记住了', `${INTERVALS[Math.min(item.stage, 5)]} 天后`, '3']].map(([k, label, sub, key]) => (
              <button key={k} className={cx('btn', result.revealed ? '' : suggest === k && 'suggest')} disabled={!!rating} onClick={() => rate(k)}>
                <span>{label} <Kbd>{key}</Kbd></span><small>{sub}</small>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
