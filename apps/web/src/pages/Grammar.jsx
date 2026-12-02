import { useEffect, useRef, useState } from 'react';
import { LuArrowLeft, LuArrowRight, LuEye, LuMic, LuRefreshCw, LuSearch, LuSparkles } from 'react-icons/lu';
import { api, invalidate, setQuery, useQuery } from '../lib/api.js';
import { Voice, useDictation } from '../lib/voice.js';
import { Button, Empty, ErrorBox, IconButton, Kbd, LinkButton, LoadingPanel, PageHead, ScoreNumber, Steps, Tag, useToast } from '@parley/ui';
import { SayRow } from '../components.jsx';
import { Blanks, Diff, EX_TYPES, cx, go } from '../lib/util.jsx';

const statusText = t => (t.status === 'mastered' ? '已掌握' : t.status === 'learning' ? `练习中，最近 ${t.last} 分` : '未开始');

export function Grammar() {
  const { data: g, error, reload } = useQuery('/api/grammar');
  const [q, setQ] = useState('');
  const [filter, setFilter] = useState('all');
  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  if (!g) return <div className="page"><LoadingPanel label="正在整理语法专题…" minHeight={520} /></div>;
  const byKey = Object.fromEntries(g.topics.map(t => [t.key, t]));
  const mastered = g.topics.filter(t => t.status === 'mastered').length;
  const rec = [...new Set([...g.studying, ...g.recommended])].slice(0, 3).map(k => byKey[k]);
  const starters = rec.length ? rec : ['articles', 'present_perfect', 'modals_polite'].map(k => byKey[k]);
  const ql = q.trim().toLowerCase();
  const visible = g.topics.filter(t => (filter === 'all' || t.status === filter)
    && (!ql || (t.title_zh + t.title_en + t.why_zh).toLowerCase().includes(ql)));
  return (
    <div className="page">
      <PageHead title="语法" sub={`${g.topics.length} 个为沟通挑选的专题。先读讲解，再做 8 道串成小故事的混合题。做错的题进入复习，正在学的专题会出现在每天的对话里。`}>
        <div className="figure"><strong>{mastered}<small> / {g.topics.length}</small></strong><span>已掌握</span></div>
      </PageHead>
      <div className="grammar-top">
        <div className="rec">
          <h2>{rec.length ? '建议先学' : '从这里开始'}</h2>
          <p className="muted">{rec.length ? '依据你最近对话里的错误和正在学的专题。' : '完成几场对话后，这里会根据你的错误推荐专题。'}</p>
          <div className="rec-list">{starters.map(t => <a key={t.key} href={'#topic/' + t.key}><span>{t.title_zh}</span><small>{statusText(t)}</small></a>)}</div>
        </div>
        <div className="mix">
          <h2>综合练习</h2>
          <p>8 道题，混合你正在学和最常错的专题。适合每天开始对话前做一组。</p>
          <LinkButton variant="primary" href="#grammar/mix" icon={<LuSparkles />}>开始综合练习</LinkButton>
        </div>
      </div>
      <div className="toolbar">
        <label className="search"><LuSearch aria-hidden="true" /><input value={q} onChange={e => setQ(e.target.value)} placeholder="搜索专题，例如 冠词、would" aria-label="搜索专题" /></label>
        <div className="chips" style={{ margin: 0 }}>
          {[['all', '全部'], ['new', '未开始'], ['learning', '练习中'], ['mastered', '已掌握']].map(([k, l]) => <button key={k} className={cx('chip', filter === k && 'on')} onClick={() => setFilter(k)}>{l}</button>)}
        </div>
      </div>
      {visible.length === 0 ? <Empty title="没有匹配的专题" /> : (
        <div className="topic-groups">
          {g.groups.map(group => {
            const ts = visible.filter(t => t.group === group);
            if (!ts.length) return null;
            return (
              <section key={group}>
                <div className="program-head"><h2>{group}</h2><span>{ts.length} 个专题</span></div>
                {ts.map(t => (
                  <a key={t.key} className="topic-row" href={'#topic/' + t.key}>
                    <div><div className="topic-title">{t.title_zh}</div><div className="topic-en">{t.title_en}</div><p className="topic-why">{t.why_zh}</p></div>
                    <div className={cx('topic-state', t.status)}><span>{statusText(t)}</span><i style={{ '--w': `${t.status === 'new' ? 0 : Math.max(t.best, t.last)}%` }} /></div>
                  </a>
                ))}
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function Topic({ topicKey }) {
  const key = '/api/grammar/' + topicKey;
  const { data: d, error, reload } = useQuery(key);
  const [lessonError, setLessonError] = useState(null);
  const [regen, setRegen] = useState(false);
  const toast = useToast();
  useEffect(() => {
    if (d && !d.lesson && !lessonError) {
      api(`/api/grammar/${topicKey}/lesson`, {}).then(lesson => setQuery(key, x => ({ ...x, lesson }))).catch(setLessonError);
    }
  }, [d, lessonError]); // eslint-disable-line
  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  if (!d) return <div className="page lesson"><LoadingPanel label="正在读取语法讲解…" minHeight={480} /></div>;
  const t = d.topic, L = d.lesson;
  if (lessonError) return <div className="page narrow"><ErrorBox error={lessonError} onRetry={() => setLessonError(null)} /></div>;
  if (!L) return <div className="page narrow"><Steps title={`正在准备「${t.title_zh}」的讲解`} hint="第一次打开需要 20–40 秒，之后会保存下来。" steps={['梳理规则和句型', '挑选工作和生活例句', '整理中文母语者常犯的错']} /></div>;
  return (
    <div className="page lesson">
      <a className="back" href="#grammar"><LuArrowLeft />语法</a>
      <div className="row gap-sm wrap"><Tag>{t.group}</Tag>{d.score && <span className="muted small">{d.status === 'mastered' ? '已掌握' : '练习中'}，最好成绩 {d.score.best} 分，练过 {d.score.attempts} 次</span>}</div>
      <h1 className="lesson-title">{t.title_zh}</h1>
      <p className="lesson-en">{t.title_en}</p>
      <p className="lesson-summary">{L.summary_zh}</p>
      <div className="rules">
        {L.rules.map(r => (
          <section key={r.title_zh} className="rule">
            <h2>{r.title_zh}</h2>
            {r.pattern && <div className="pattern">{r.pattern}</div>}
            <p className="rule-explain">{r.explain_zh}</p>
            <ul className="examples">{r.examples.map(e => <li key={e.en}><SayRow text={e.en}><em>{e.en}</em></SayRow><span>{e.zh}</span></li>)}</ul>
          </section>
        ))}
      </div>
      {L.contrast?.title_zh && (
        <section className="contrast"><h2>{L.contrast.title_zh}</h2>
          <div className="pair"><div><small>A</small><em>{L.contrast.a}</em></div><div><small>B</small><em>{L.contrast.b}</em></div></div>
          <p>{L.contrast.explain_zh}</p>
        </section>
      )}
      {L.pitfalls.length > 0 && <>
        <h2 className="section-title">中文母语者常犯的错</h2>
        <div className="notes">{L.pitfalls.map(p => <div key={p.wrong} className="note-row"><div className="turn">常见错误</div><div><Diff from={p.wrong} to={p.right} /><p className="why">{p.why_zh}</p></div></div>)}</div>
      </>}
      {L.speaking_tips_zh.length > 0 && <><h2 className="section-title">说的时候</h2><ul className="tips">{L.speaking_tips_zh.map(x => <li key={x}>{x}</li>)}</ul></>}
      <p className="muted small" style={{ marginTop: 28 }}>讲解不清楚？<button className="linklike" disabled={regen} onClick={async () => {
        setRegen(true);
        try { const lesson = await api(`/api/grammar/${topicKey}/lesson`, { regenerate: true }); setQuery(key, x => ({ ...x, lesson })); window.scrollTo({ top: 0, behavior: 'smooth' }); }
        catch (e) { toast(e.message, { tone: 'warn' }); }
        setRegen(false);
      }}>{regen ? '正在重新生成…' : '换一种讲法'}</button></p>
      <div className="sticky-cta">
        <span>学完了？做 8 道题检验一下</span>
        <LinkButton variant="primary" href={'#drill/new-' + topicKey} icon={<LuArrowRight />}>开始练习</LinkButton>
      </div>
    </div>
  );
}

/* A drill session. `start` (or id "new-<topic>") creates one; otherwise loads by id. */
export function Drill({ id, start }) {
  const topic = start || (id?.startsWith('new-') ? id.slice(4) : null);
  const [error, setError] = useState(null);
  useEffect(() => {
    if (!topic) return;
    api('/api/grammar/drill', { topic }).then(s => { setQuery('/api/grammar/sessions/' + s.id, s); location.replace('#drill/' + s.id); }).catch(setError);
  }, [topic]);
  if (topic) {
    if (error) return <div className="page narrow"><ErrorBox error={error} onRetry={() => location.reload()} /></div>;
    return <div className="page narrow"><Steps title="正在出题" hint="8 道题会串成一个小故事。" steps={['构思故事', '安排五种题型', '核对参考答案']} /></div>;
  }
  return <DrillSession id={id} />;
}

function DrillSession({ id }) {
  const key = '/api/grammar/sessions/' + id;
  const { data: sess, error, reload } = useQuery(key);
  const [idx, setIdx] = useState(null);
  const { data: g } = useQuery('/api/grammar');
  useEffect(() => {
    if (sess && idx === null) { const i = sess.items.findIndex((_, k) => !sess.results[k]); setIdx(i < 0 ? sess.items.length : i); }
  }, [sess, idx]);
  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  if (!sess || idx === null) return <div className="page narrow"><LoadingPanel label="正在准备练习…" minHeight={420} /></div>;
  if (sess.finished_at || idx >= sess.items.length) return <Summary sess={sess} sessKey={key} />;
  const it = sess.items[idx];
  const topicName = k => g?.topics.find(t => t.key === k)?.title_zh || k;
  return (
    <div className="page narrow">
      <PageHead title={sess.title_zh}><span className="muted">{idx + 1} / {sess.items.length}</span></PageHead>
      <div className="progress segmented">{sess.items.map((_, k) => <i key={k} className={cx(k < idx && (sess.results[k]?.verdict || 'wrong'), k === idx && 'now')} />)}</div>
      <Item key={idx} sess={sess} idx={idx} it={it} topicName={topicName}
        onResult={r => setQuery(key, s => ({ ...s, results: { ...s.results, [idx]: r } }))}
        onNext={() => setIdx(idx + 1)} />
    </div>
  );
}

function Item({ sess, idx, it, topicName, onResult, onNext }) {
  const toast = useToast();
  const [answer, setAnswer] = useState('');
  const [r, setR] = useState(null);
  const [busy, setBusy] = useState(false);
  const nextBtn = useRef(null);
  const dict = useDictation((v, err) => (err ? toast(err) : setAnswer(v)));
  const submit = async skip => {
    if (busy || (!skip && !answer.trim())) return;
    dict.stop();
    setBusy(true);
    try {
      const res = await api(`/api/grammar/sessions/${sess.id}/check`, skip ? { index: idx, skip: true } : { index: idx, answer: answer.trim() });
      setR(res); onResult(res);
      Voice.speak(res.verdict !== 'correct' && res.answer ? res.better : it.answers[0]);
      setTimeout(() => nextBtn.current?.focus(), 50);
    } catch (e) { toast(e.message, { tone: 'warn' }); }
    setBusy(false);
  };
  const wrongish = r && r.verdict !== 'correct';
  const shown = wrongish && r.answer ? r.better : it.answers[0];
  return (
    <div className="card">
      {sess.story?.title_zh && (
        <div className="story-head"><span>《{sess.story.title_zh}》第 {idx + 1} 幕</span>{idx === 0 && sess.story.setup_zh && <p>{sess.story.setup_zh}</p>}</div>
      )}
      {it.context_zh && <p className="story-beat">{it.context_zh}</p>}
      <div className="card-kind"><Tag tone="work">{EX_TYPES[it.type]}</Tag>{sess.topic === 'mix' && <Tag>{topicName(it.topic)}</Tag>}</div>
      <p className="card-ask">{it.instruction_zh}</p>
      <div className={cx('card-prompt', it.type === 'fix' && 'wrongline')}><Blanks text={it.prompt} /></div>
      {it.hint && <p className="card-context">提示：{it.hint}</p>}
      <form className="answer-box" onSubmit={e => { e.preventDefault(); submit(false); }}>
        <textarea rows={2} value={answer} autoFocus disabled={!!r} onChange={e => setAnswer(e.target.value)}
          placeholder={it.type === 'fill' ? '只写空格里的内容，或写整句' : '写下或说出你的答案'} aria-label="你的答案"
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(false); } }} />
        {dict.supported && !r && <IconButton label="语音输入" className={cx('mic', dict.listening && 'listening')} onClick={() => dict.toggle(answer)}><LuMic /></IconButton>}
      </form>
      {!r && <div className="card-actions"><Button variant="primary" loading={busy} disabled={!answer.trim()} onClick={() => submit(false)}>检查 <Kbd>Enter</Kbd></Button><Button variant="ghost" icon={<LuEye />} onClick={() => submit(true)}>不会，看答案</Button></div>}
      {r && (
        <div className="result">
          <div className={cx('result-verdict', r.verdict)}>{{ correct: '说对了', close: '差一点', wrong: r.skipped ? '参考答案' : '还不对' }[r.verdict]}</div>
          {r.feedback_zh && <p className="fb">{r.feedback_zh}</p>}
          {wrongish && r.answer && <p className="fb"><Diff from={r.answer} to={r.better} /></p>}
          <SayRow text={shown}><div className="ref">{shown}</div></SayRow>
          {it.answers.length > 1 && <p className="fb muted">也可以说：{it.answers.slice(1).join(' / ')}</p>}
          {it.explanation_zh && <p className="fb">{it.explanation_zh}</p>}
          {wrongish && <p className="fb muted">这题已加入明天的复习。</p>}
          <div className="card-actions"><button ref={nextBtn} className="btn primary" onClick={onNext}>{idx + 1 < sess.items.length ? '下一题' : '看结果'} <Kbd>Enter</Kbd></button></div>
        </div>
      )}
    </div>
  );
}

function Summary({ sess, sessKey }) {
  const [final, setFinal] = useState(sess.finished_at ? sess : null);
  const toast = useToast();
  useEffect(() => {
    if (final) return;
    api(`/api/grammar/sessions/${sess.id}/finish`, {}).then(s => { setFinal(s); setQuery(sessKey, s); invalidate('/api/grammar', '/api/review', '/api/today'); })
      .catch(e => toast(e.message, { tone: 'warn' }));
  }, []); // eslint-disable-line
  if (!final) return <div className="page narrow"><LoadingPanel label="正在汇总这次练习…" minHeight={360} /></div>;
  const wrong = final.items.map((it, i) => ({ it, r: final.results[i] })).filter(x => !x.r || x.r.verdict !== 'correct');
  const msg = final.score >= 80 ? '掌握得不错。去今天的对话里用一用。' : final.score >= 50 ? '基本会了，还有几处要巩固。错题明天会在复习里再出现。' : '这个点还不稳。回去再看一遍讲解，然后再练一组。';
  return (
    <div className="page" style={{ maxWidth: 820 }}>
      <a className="back" href="#grammar"><LuArrowLeft />语法</a>
      <p className="muted">{final.title_zh}{final.story?.title_zh ? `，《${final.story.title_zh}》` : ''}</p>
      <div className="drill-score"><ScoreNumber value={final.score} /><span>/ 100</span></div>
      <p className="verdict-sub">{msg}</p>
      {wrong.length ? <>
        <h2 className="section-title">需要再看的 {wrong.length} 题</h2>
        <div className="notes">
          {wrong.map(({ it, r }, i) => (
            <div key={i} className="note-row"><div className="turn">{EX_TYPES[it.type]}</div><div>
              <p className="muted small"><Blanks text={it.prompt} /></p>
              {r && r.answer ? <Diff from={r.answer} to={r.better || it.answers[0]} /> : <div className="upgrade-to">{it.answers[0]}</div>}
              <p className="why">{(r && r.feedback_zh) || it.explanation_zh}</p>
            </div></div>
          ))}
        </div>
      </> : <p className="overall">全部答对。</p>}
      <div className="row gap-sm wrap" style={{ marginTop: 36 }}>
        <Button variant="primary" icon={<LuRefreshCw />} onClick={() => go(final.topic === 'mix' ? '#grammar/mix' : '#drill/new-' + final.topic)}>再练一组</Button>
        {final.topic !== 'mix' && <LinkButton href={'#topic/' + final.topic}>回看讲解</LinkButton>}
        <LinkButton variant="ghost" href="#today">去今日对话</LinkButton>
      </div>
    </div>
  );
}
