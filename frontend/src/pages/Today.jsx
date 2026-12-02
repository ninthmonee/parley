import { useEffect, useState, useSyncExternalStore } from 'react';
import { motion } from 'motion/react';
import { LuArrowRight, LuChevronDown, LuLock, LuPlay, LuRefreshCw, LuSparkles, LuTrophy, LuWandSparkles } from 'react-icons/lu';
import { api, invalidate, useQuery } from '../lib/api.js';
import { useSettings } from '../lib/settings.js';
import { Avatar, Button, CatTag, Empty, ErrorBox, LinkButton, Modal, Segmented, Skeleton, Spinner, Tag, celebrate, useToast } from '../ui.jsx';
import { DIFF, DIFF_HINT, cx, go, greeting } from '../lib/util.jsx';
import { SpeakButton } from '../components.jsx';

/* Scenario generation keeps running if you leave the page. */
let gen = null;
const genSubs = new Set();
const setGen = v => { gen = v; genSubs.forEach(f => f()); };
const useGenerating = () => useSyncExternalStore(cb => { genSubs.add(cb); return () => genSubs.delete(cb); }, () => gen);
function generate(body) {
  if (gen) return gen.promise;
  const replace = !!body.replace;
  const promise = (async () => {
    const started = await api('/api/today/generate/async', body);
    const jobId = started?.job_id || started?.id;
    if (!jobId) throw new Error('没有拿到场景生成任务，请重试');
    for (;;) {
      const job = await api('/api/jobs/' + jobId);
      setGen({ promise, replace, ...job });
      if (job.status === 'done') { invalidate('/api/today', '/api/review'); return job; }
      if (job.status === 'error') throw new Error(job.error || '场景生成失败');
      await new Promise(r => setTimeout(r, 650));
    }
  })().finally(() => { setGen(null); invalidate('/api/today'); });
  setGen({ promise, replace, progress: 0, stage: 'queued', message: '排队中' });
  return promise;
}

export default function Today({ preview }) {
  const { settings } = useSettings();
  const { data: t, error, reload } = useQuery('/api/today');
  const generating = useGenerating();
  const toast = useToast();
  const [genError, setGenError] = useState(null);

  useEffect(() => {
    if (t && t.scenarios.length === 0 && !gen && !genError) generate({}).catch(setGenError);
  }, [t, genError]);

  // Celebrate when the practice streak grows (compared with what this browser last saw).
  useEffect(() => {
    if (!t) return;
    let seen = null;
    try { seen = JSON.parse(localStorage.getItem('parley.streak') || 'null'); } catch { /* storage unavailable */ }
    if (seen && t.streak > seen.n && seen.date !== t.date && t.streak >= 2) {
      celebrate({ kicker: '连续打卡', title: `连续 ${t.streak} 天`, sub: t.streak % 7 === 0 ? `整整 ${t.streak / 7} 周，没有断过。` : '每天开口说一点，比一次说很多更有用。' });
    }
    try { localStorage.setItem('parley.streak', JSON.stringify({ n: t.streak, date: t.date })); } catch { /* ignore */ }
  }, [t?.streak, t?.date]); // eslint-disable-line

  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  const scenarios = t?.scenarios || [];
  const active = scenarios.find(s => s.conversation?.status === 'active');
  const main = active || scenarios.find(s => !s.conversation) || scenarios[0];
  const other = scenarios.filter(s => s.id !== main?.id);
  const work = other.filter(s => s.category === 'work');
  const life = other.filter(s => s.category === 'life');
  const done = scenarios.filter(s => s.conversation?.status === 'done').length;
  const name = settings.profile?.name ? `, ${settings.profile.name}` : '';
  const dateValue = t?.date ? new Date(t.date + 'T12:00:00') : new Date();
  const weekday = dateValue.toLocaleDateString('en-US', { weekday: 'long' });
  const monthDay = dateValue.toLocaleDateString('en-US', { month: 'long', day: 'numeric' });
  const loadingList = !t || (generating && !generating.replace) || (t.scenarios.length === 0 && !genError);
  const waits = generating?.created ? Math.max(0, Math.round((Date.now() - new Date(generating.created).getTime()) / 1000)) : 0;
  const warmup = t?.due > 0
    ? {
        href: '#review',
        icon: <LuRefreshCw />,
        label: '热身 · 先唤醒记忆',
        title: `${t.due} 条复习到期`,
        body: `大约 ${Math.max(2, Math.round(t.due * 0.6))} 分钟。先把快忘掉的表达重新说一遍，再进入主任务。`,
      }
    : t?.grammar
      ? {
          href: '#topic/' + t.grammar.key,
          icon: <LuSparkles />,
          label: '热身 · 一个语法点',
          title: `今日语法：${t.grammar.title_zh}`,
          body: t.grammar.reason === 'studying' ? '正在学的专题，再用一组短练习巩固一下。' : '最近对话里这类错误最多，练完马上用进场景。',
        }
      : null;

  return (
    <div className="page">
      {settings.provider === 'demo' && (
        <div className="notice"><span><strong>演示模式</strong> · 场景和批改都是示例</span><LinkButton size="sm" href="#settings">接入模型</LinkButton></div>
      )}
      <header className="today-head">
        <div>
          <p className="eyebrow">今日排练</p>
          <h1 className="today-date"><span className="today-weekday">{weekday}</span><span className="today-monthday">{monthDay}</span></h1>
          <p className="deck">
            {greeting()}{name}.{' '}
            {t ? `今天先专注一场。${done > 0 ? `已完成 ${done} 场，` : ''}任务和热身都放在下面，不用现在决定所有事。` : '正在准备今天的排练。'}
          </p>
        </div>
        <div className="today-side">
          <div className="figure"><strong>{t?.streak ?? '–'}</strong><span>连续练习天数</span></div>
          <a className="figure link" href="#review"><strong>{t?.due ?? '–'}</strong><span>待复习</span></a>
        </div>
      </header>

      {main
        ? <MainTask s={main} />
        : loadingList && (
          <div className="main-task main-task-loading" data-tour="scenes">
            <div className="main-task-copy"><Skeleton lines={5} /></div>
            <div className="main-task-art"><span className="main-task-no">01</span></div>
          </div>
        )}

      {warmup && main && (
        <a className="warmup-card" href={warmup.href}>
          <span className="warmup-icon">{warmup.icon}</span>
          <span className="warmup-copy">
            <small>{warmup.label}</small>
            <strong>{warmup.title}</strong>
            <span>{warmup.body}</span>
          </span>
          <span className="warmup-go">开始热身 <LuArrowRight /></span>
        </a>
      )}

      {generating && (
        <div className="gen-progress" role="status" aria-live="polite">
          <div className="gen-progress-head">
            <strong>{generating.replace ? '正在换一批场景' : '正在编排今天的场景'}</strong>
            <span>{generating.progress || 0}%{waits > 0 ? ` · ${waits}s` : ''}</span>
          </div>
          <div className="gen-bar"><i style={{ width: `${generating.progress || 0}%` }} /></div>
          <p className="muted small">{generating.message || '正在准备'} · 可以先去别的页面，生成完会自动出现</p>
        </div>
      )}
      {genError && t?.scenarios.length > 0 && (
        <div className="notice" role="alert"><span>换一批失败：{genError.message}</span><Button size="sm" variant="ghost" onClick={() => { setGenError(null); generate({ replace: true }).catch(setGenError); }}>重试</Button></div>
      )}
      {genError && t?.scenarios.length === 0 ? (
        <Empty title="今天的场景还没生成" action={<div className="row gap-sm center"><Button variant="primary" onClick={() => { setGenError(null); }}>重试</Button><LinkButton href="#settings">检查模型设置</LinkButton></div>}>{genError.message}</Empty>
      ) : (
        !loadingList && (work.length > 0 || life.length > 0) && (
          <>
            <div className="section-title">其他场景 <small>主任务之外，按你的时间和心情挑</small></div>
            <div className="programs">
              <Program title="工作沟通" en="At work" list={work} loading={loadingList} />
              <Program title="生活沟通" en="In life" list={life} loading={loadingList} />
            </div>
          </>
        )
      )}
      {loadingList && t && <p className="muted center gen-note"><Spinner /> 正在结合你的水平和最近的错误编排今天的场景，可以先去别的页面，生成完会自动出现。</p>}

      {t && (
        <section className="today-secondary">
          <div className="section-title">换换节奏 <small>连续剧更适合想多聊一会儿的时候</small></div>
          <SeriesCard ser={t.series} />
        </section>
      )}

      {t && <Challenges list={t.challenges} />}

      <div className="today-actions">
        <CustomScenario />
        <div className="row gap-xs wrap">
          <Button variant="ghost" size="sm" icon={<LuRefreshCw />} disabled={!!generating}
            onClick={() => generate({ replace: true }).catch(e => toast(e.message, { tone: 'warn' }))}>{generating ? '正在换一批…' : '换一批场景'}</Button>
          <LinkButton variant="ghost" size="sm" icon={<LuPlay />} href="#series/new">换一部连续剧</LinkButton>
        </div>
      </div>

      <ScenePreview id={preview} scenarios={t?.scenarios || []} />
    </div>
  );
}

function MainTask({ s }) {
  const c = s.conversation;
  const cta = c?.status === 'active' ? '继续这场对话' : c?.status === 'done' ? '查看复盘，再练一次' : '开始这场对话';
  return (
    <motion.a
      className="main-task"
      href={'#today/' + s.id}
      data-tour="scenes"
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ type: 'spring', stiffness: 230, damping: 28 }}
      whileHover={{ y: -2 }}
    >
      <div className="main-task-copy">
        <div className="main-task-kicker">
          <span className="eyebrow">今天的主任务 · {s.category === 'work' ? '工作沟通' : '生活沟通'}</span>
          <span className="main-task-minute">{c?.status === 'active' ? '进行中' : `约 ${s.minutes} 分钟`}</span>
        </div>
        <h2>{s.title}</h2>
        <p className="main-task-zh">{s.title_zh}</p>
        <p className="main-task-goal">{s.goal_zh}</p>
        <div className="main-task-meta">
          <span className="scene-who"><Avatar name={s.partner.name} size={24} />{s.partner.name}，{s.partner.role}</span>
          <span className="main-task-diff"><Dots n={s.difficulty} />{DIFF[s.difficulty]}</span>
        </div>
        <span className="main-task-cta">{cta}<LuArrowRight aria-hidden="true" /></span>
      </div>
      <div className="main-task-art" aria-hidden="true">
        <span className="main-task-no">01</span>
        <div className="main-task-orbit">
          <span className="orbit-line a" />
          <span className="orbit-line b" />
          <Avatar name={s.partner.name} size={112} />
        </div>
        <span className="main-task-name">{s.partner.name}</span>
        <span className="main-task-role">{s.partner.role}</span>
      </div>
    </motion.a>
  );
}

function Program({ title, en, list, loading }) {
  return (
    <section>
      <div className="program-head"><h2>{title}</h2><span>{loading ? '' : `${list.length} 场`}</span></div>
      {loading ? [0, 1, 2].map(i => <div key={i} className="scene"><Skeleton lines={3} /></div>)
        : list.length === 0 ? <p className="muted pad">今天没有安排这一类。</p>
          : list.map((s, i) => <SceneRow key={s.id} s={s} i={i} />)}
    </section>
  );
}

function SceneRow({ s, i }) {
  const c = s.conversation;
  return (
    <motion.a className="scene" href={'#today/' + s.id} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}
      transition={{ delay: i * 0.05, type: 'spring', stiffness: 260, damping: 28 }} whileHover={{ x: 2 }}>
      {c && <span className={cx('scene-state', c.status === 'done' ? 'done' : 'going')}>{c.status === 'done' ? '已复盘' : '进行中'}</span>}
      {!c && s.custom && <span className="scene-state">自定义</span>}
      <div className="scene-title">{s.title}</div>
      <div className="scene-zh">{s.title_zh}</div>
      <p className="scene-goal">{s.goal_zh}</p>
      <div className="scene-meta">
        <span className="scene-who"><Avatar name={s.partner.name} size={22} />{s.partner.name}，{s.partner.role}</span><span>约 {s.minutes} 分钟</span>
        <Dots n={s.difficulty} />
        {s.functions_zh.slice(0, 2).map(f => <Tag key={f}>{f}</Tag>)}
      </div>
      <LuArrowRight className="scene-go" aria-hidden="true" />
    </motion.a>
  );
}

export const Dots = ({ n }) => <span className="dots" aria-label={`难度 ${n}/3`}>{[1, 2, 3].map(i => <i key={i} className={i <= n ? 'on' : ''} />)}</span>;

/* Preview before starting: the brief, the partner, and how tough they should be. */
function ScenePreview({ id, scenarios }) {
  const s = scenarios.find(x => String(x.id) === String(id));
  const [difficulty, setDifficulty] = useState(2);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  useEffect(() => { if (s) setDifficulty(s.difficulty || 2); }, [s?.id]); // eslint-disable-line
  const close = () => go('#today');
  if (!id) return null;
  const c = s?.conversation;
  const start = async () => {
    setBusy(true);
    try {
      const r = c && c.status === 'done'
        ? await api(`/api/conversations/${c.id}/retry`, { difficulty })
        : await api('/api/conversations', { scenario_id: s.id, difficulty });
      invalidate('/api/today');
      go('#scene/' + r.id);
    } catch (e) { toast(e.message, { tone: 'warn' }); setBusy(false); }
  };
  return (
    <Modal open={!!id} onClose={close} size="lg" title={s ? s.title : '加载中'} description={s?.title_zh}
      footer={s && <>
        {c && c.status === 'done' && <LinkButton variant="ghost" href={'#debrief/' + c.id}>看上次的复盘</LinkButton>}
        {c && c.status === 'active'
          ? <LinkButton variant="primary" href={'#scene/' + c.id} icon={<LuPlay />}>继续这场对话</LinkButton>
          : <Button variant="primary" icon={<LuPlay />} loading={busy} onClick={start}>{c ? '再练一次' : '开始对话'}</Button>}
      </>}>
      {!s ? <Skeleton lines={6} /> : (
        <div className="preview">
          <div className="row gap-sm wrap"><CatTag c={s.category} />{s.functions_zh.map(f => <Tag key={f}>{f}</Tag>)}<span className="muted small">约 {s.minutes} 分钟</span></div>
          <p className="preview-setting">{s.setting_zh}</p>
          <dl className="preview-grid">
            <div><dt>你的角色</dt><dd>{s.your_role_zh}</dd></div>
            <div><dt>对方</dt><dd className="preview-partner"><Avatar name={s.partner.name} size={40} /><span>{s.partner.name}，{s.partner.role}<br /><span className="muted small">{s.partner.persona_zh}</span></span></dd></div>
            <div className="full"><dt>你的目标</dt><dd className="goal">{s.goal_zh}</dd></div>
            <div className="full"><dt>完成标准</dt><dd><ul className="criteria">{s.success_criteria_zh.map(x => <li key={x}>{x}</li>)}</ul></dd></div>
          </dl>
          {s.key_phrases.length > 0 && (
            <div className="preview-phrases"><dt>可以用上的表达</dt>
              {s.key_phrases.map(k => <div key={k.en} className="phrase"><SpeakButton text={k.en} /><div><em>{k.en}</em><span>{k.zh}</span></div></div>)}
            </div>
          )}
          <p className="field-label" style={{ marginTop: 24 }}>对方的难度</p>
          <Segmented value={difficulty} onChange={setDifficulty}
            options={[1, 2, 3].map(v => ({ value: v, label: DIFF[v], description: DIFF_HINT[v] }))} />
        </div>
      )}
    </Modal>
  );
}

function SeriesCard({ ser }) {
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  if (!ser) {
    return (
      <a className="series-card empty-series" href="#series">
        <div><small>连续剧</small><h2>开始一部连续剧</h2><p>固定的几个人物、一条主线，8 集一季。每集是一场对话，角色会记得你们之前发生过什么。</p></div>
        <span className="btn primary">选一个故事</span>
      </a>
    );
  }
  const ep = ser.next;
  return (
    <div className="series-card">
      <div>
        <small>连续剧《{ser.title_zh}》，第 {ep ? ep.no : ser.total} 集，共 {ser.total} 集</small>
        <h2>{ep ? (ep.title_zh || ep.title) : '这一季已完结'}</h2>
        <p>{ep ? ep.beat_zh : '全部剧集都完成了，可以开始新的一季。'}</p>
        <div className="ep-dots" aria-label={`已完成 ${ser.done} 集`}>
          {Array.from({ length: ser.total }, (_, i) => <i key={i} className={i < ser.done ? 'on' : i === ser.done ? 'now' : ''} />)}
        </div>
      </div>
      <div className="series-actions">
        {ep ? <Button loading={busy} icon={<LuPlay />} onClick={async () => {
          setBusy(true);
          try { await playEpisode(ser.id); } catch (e) { toast(e.message, { tone: 'warn' }); setBusy(false); }
        }}>{ep.state === 'current' ? '继续这一集' : '开始这一集'}</Button>
          : <LinkButton href="#series/new">开始新的一季</LinkButton>}
        <a className="linklike" href={'#series/' + ser.id}>剧集与人物</a>
      </div>
    </div>
  );
}

export async function playEpisode(seriesId) {
  const r = await api(`/api/series/${seriesId}/next`, {});
  const c = await api('/api/conversations', { scenario_id: r.scenario_id });
  invalidate('/api/today', '/api/series');
  go('#scene/' + c.id);
}

function Challenges({ list }) {
  const [busy, setBusy] = useState(null);
  const toast = useToast();
  if (!list?.length) return null;
  const cleared = list.filter(c => c.cleared).length;
  return (
    <details className="challenge-fold">
      <summary>
        <span className="challenge-summary-copy">
          <strong>挑战关卡</strong>
          <small>已通过 {cleared} / {list.length}，对手最难缠，任务分 70 以上算通过</small>
        </span>
        <span className="challenge-summary-go">查看关卡 <LuChevronDown aria-hidden="true" /></span>
      </summary>
      <div className="challenge-grid">
        {list.map((c, i) => (
          <button key={c.key} className={cx('challenge', !c.unlocked && 'locked', c.cleared && 'cleared')} disabled={!c.unlocked || busy}
            onClick={async () => {
              setBusy(c.key);
              try { const r = await api(`/api/challenges/${c.key}/start`, {}); invalidate('/api/today'); go('#scene/' + r.id); }
              catch (e) { toast(e.message, { tone: 'warn' }); setBusy(null); }
            }}>
            <span className="ch-no">{c.cleared ? <LuTrophy /> : i + 1}</span>
            <span className="ch-title">{c.title_zh}</span>
            <span className="ch-state">{busy === c.key ? <><Spinner /> 正在布置关卡…</> : c.cleared ? `通过，最高 ${c.best} 分` : c.unlocked ? (c.best != null ? `最高 ${c.best} 分，再试一次` : '已解锁') : <><LuLock />再完成 {c.remaining} 场达标对话</>}</span>
          </button>
        ))}
      </div>
    </details>
  );
}

function CustomScenario() {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  return (
    <form className="custom-box" onSubmit={async e => {
      e.preventDefault();
      if (!text.trim()) return;
      setBusy(true);
      try { const r = await api('/api/scenarios/custom', { description: text.trim() }); setText(''); invalidate('/api/today'); go('#today/' + r.scenario_id); }
      catch (err) { toast(err.message, { tone: 'warn' }); }
      setBusy(false);
    }}>
      <LuWandSparkles className="custom-icon" aria-hidden="true" />
      <input value={text} onChange={e => setText(e.target.value)} maxLength={500} placeholder="想练别的？描述一个场景，例如：和房东谈续租涨价" aria-label="自定义场景" />
      <Button type="submit" loading={busy} disabled={!text.trim()}>生成</Button>
    </form>
  );
}
