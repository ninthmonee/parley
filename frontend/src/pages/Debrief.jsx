import { useEffect, useState } from 'react';
import { LuArrowLeft, LuCheck, LuPlay, LuStar, LuX } from 'react-icons/lu';
import { api, invalidate, setQuery, useQuery } from '../lib/api.js';
import { useSettings } from '../lib/settings.js';
import { clean } from '../lib/voice.js';
import { motion } from 'motion/react';
import { Avatar, Button, CatTag, ErrorBox, IconButton, LinkButton, ScoreNumber, Skeleton, Tag, celebrate, useToast } from '../ui.jsx';
import { SayRow } from '../components.jsx';
import { DIFF, Diff, SCORE_NAMES, cx, fmtMoney, fmtTokens, fmtUsage, go } from '../lib/util.jsx';

export default function Debrief({ id }) {
  const key = `/api/conversations/${id}`;
  const { data: conv, error, reload } = useQuery(key);
  const { settings } = useSettings();
  const toast = useToast();
  const [section, setSection] = useState('overview');
  const [busy, setBusy] = useState(null);

  const d = conv?.debrief;
  const sections = d ? [
    ['overview', '总览'],
    d.previous && ['progress', '和上次比'],
    ['corrections', `纠错 ${d.corrections.length}`],
    d.upgrades.length && ['upgrades', `地道说法 ${d.upgrades.length}`],
    d.tone.length && ['tone', '语气'],
    ['expressions', '表达'],
    ['transcript', '对话'],
  ].filter(Boolean) : [];

  useEffect(() => {
    if (!d) return;
    const obs = new IntersectionObserver(entries => {
      const vis = entries.filter(e => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
      if (vis) setSection(vis.target.id);
    }, { rootMargin: '-80px 0px -60% 0px' });
    sections.forEach(([k]) => { const el = document.getElementById(k); el && obs.observe(el); });
    return () => obs.disconnect();
  }, [d]); // eslint-disable-line

  // Goal reached / challenge cleared: celebrate once per conversation.
  useEffect(() => {
    if (!d || !conv) return;
    const cleared = conv.scenario.challenge && d.scores.task >= 70;
    if (d.task.achieved !== 'yes' && !cleared) return;
    const k = 'parley.cheered.' + conv.id;
    try { if (sessionStorage.getItem(k)) return; sessionStorage.setItem(k, '1'); } catch { /* ignore */ }
    const t = setTimeout(() => celebrate(cleared
      ? { kicker: '挑战关卡', title: '通关！', sub: `任务得分 ${d.scores.task}，最难缠的对手也被你说服了。` }
      : { kicker: '目标达成', title: '这一场拿下了', sub: '目标完成了。往下看看哪些句子还能说得更好。' }), 450);
    return () => clearTimeout(t);
  }, [d, conv?.id]); // eslint-disable-line

  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  if (!conv) return <div className="page narrow"><Skeleton lines={10} /></div>;
  if (!d) { go('#scene/' + id); return null; }

  const sc = conv.scenario;
  const exprItems = (conv.items || []).filter(i => i.kind === 'expression');
  const verdict = { yes: '目标达成', partial: '部分达成', no: '这次没拿下' }[d.task.achieved];
  const diff = conv.difficulty || 2;

  const toggleStar = async (item, on) => {
    setQuery(key, c => ({ ...c, items: c.items.map(i => (i.id === item.id ? { ...i, saved: on } : i)) }));
    try { await api('/api/items/' + item.id, { saved: on }); invalidate('/api/review', '/api/items'); }
    catch (e) { toast(e.message, { tone: 'warn' }); reload(); }
  };
  const starAll = async () => {
    const todo = exprItems.filter(i => !i.saved);
    await Promise.all(todo.map(i => toggleStar(i, true)));
    toast(`已把 ${todo.length} 个表达加入复习，明天见`);
  };
  const retry = async level => {
    setBusy(level);
    try { const r = await api(`/api/conversations/${conv.id}/retry`, { difficulty: level }); invalidate('/api/today', '/api/history'); go('#scene/' + r.id); }
    catch (e) { toast(e.message, { tone: 'warn' }); setBusy(null); }
  };

  return (
    <div className="debrief-layout">
      <nav className="section-nav" aria-label="复盘目录">
        <a className="back" href={sc.series_id ? `#series/${sc.series_id}` : '#today'}><LuArrowLeft />返回</a>
        {sections.map(([k, label]) => (
          <a key={k} href={'#debrief/' + id} className={cx(section === k && 'active')}
            onClick={e => { e.preventDefault(); document.getElementById(k)?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }}>{label}</a>
        ))}
      </nav>

      <div className="debrief">
        <section id="overview" className="anchor">
          <div className="row gap-sm wrap">
            <CatTag c={sc.category} />
            <Tag tone={`diff-${diff}`}>{DIFF[diff]}</Tag>
            {sc.episode && <Tag>《{sc.episode.series_title_zh}》第 {sc.episode.no} 集</Tag>}
            <span className="muted small debrief-who"><Avatar name={sc.partner.name} size={20} />{sc.title}，与 {sc.partner.name}</span>
          </div>
          <motion.h1 className={cx('verdict', d.task.achieved)} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }}
            transition={{ type: 'spring', stiffness: 200, damping: 22 }}>{verdict}</motion.h1>
          <p className="verdict-sub">{d.task.summary_zh}</p>
          <div className="scores">
            {Object.entries(SCORE_NAMES).map(([k, v]) => (
              <div key={k} className="score"><ScoreNumber value={d.scores[k]} /><span>{v}</span><div className="bar">
                <motion.i initial={{ width: 0 }} animate={{ width: d.scores[k] + '%' }} transition={{ type: 'spring', stiffness: 60, damping: 18, delay: 0.15 }} /></div></div>
            ))}
          </div>
          {d.overall_zh && <p className="overall">{d.overall_zh}</p>}
          {conv.usage?.calls > 0 && (
            <div className="usage-card">
              <div className="usage-card-head">
                <strong>本次模型用量</strong>
                <span className="muted small">{conv.usage.calls} 次调用 · {conv.usage.models.length} 个模型 · 输入 {fmtTokens(conv.usage.prompt_tokens)} / 输出 {fmtTokens(conv.usage.completion_tokens)}</span>
              </div>
              <div className="usage-card-stats">
                <div><strong>{fmtTokens(conv.usage.total_tokens)}</strong><span>token</span></div>
                {conv.usage.chars > 0 && <div><strong>{fmtTokens(conv.usage.chars)}</strong><span>语音字符</span></div>}
                <div><strong>{fmtMoney(conv.usage.cost, conv.usage.priced_calls > 0)}</strong><span>费用（元）</span></div>
              </div>
              <div className="usage-models">
                {conv.usage.models.map(m => (
                  <span key={m.provider + '/' + m.model} className="usage-model">
                    <b>{m.model || m.provider || '未知模型'}</b>
                    <span>{fmtUsage(m.total_tokens, m.chars)}</span>
                    <span>{fmtMoney(m.cost, m.unpriced_calls === 0)}</span>
                  </span>
                ))}
              </div>
              <p className="muted usage-note">
                {conv.usage.unpriced_calls > 0
                  ? `其中 ${conv.usage.unpriced_calls} 次调用还没有定价，可在设置 → 模型 → 高级选项里填写单价。`
                  : conv.usage.price_note}
                {conv.usage.estimated_calls > 0 && ` 有 ${conv.usage.estimated_calls} 次 token 数为估算值。`}
              </p>
            </div>
          )}
          {d.task.criteria.length > 0 && (
            <ul className="check-list">
              {d.task.criteria.map(c => (
                <li key={c.text_zh}><span className={cx('mark', c.met ? 'y' : 'n')}>{c.met ? <LuCheck /> : <LuX />}</span><div>{c.text_zh}<small>{c.note_zh}</small></div></li>
              ))}
            </ul>
          )}
        </section>

        {d.previous && <Progress d={d} id="progress" />}

        <section id="corrections" className="anchor">
          <h2 className="section-title">语法纠错 <small>{d.corrections.length ? `${d.corrections.length} 处，已加入明天的复习` : '没有发现语法错误'}</small></h2>
          {d.corrections.length > 0 && (
            <div className="notes">
              {d.corrections.map((c, i) => (
                <div key={i} className="note-row">
                  <div className="turn">{c.turn ? `第 ${c.turn} 句` : ''}</div>
                  <div>
                    <SayRow text={c.corrected}><Diff from={c.original} to={c.corrected} /></SayRow>
                    <p className="why">{c.explanation_zh}</p>
                    <Tag>{settings.error_types?.[c.type] || c.type}</Tag>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {d.upgrades.length > 0 && (
          <section id="upgrades" className="anchor">
            <h2 className="section-title">更地道的说法 <small>语法没错，但母语者通常不这么说</small></h2>
            <div className="notes">
              {d.upgrades.map((u, i) => (
                <div key={i} className="note-row">
                  <div className="turn">{u.turn ? `第 ${u.turn} 句` : ''}</div>
                  <div>
                    <div className="upgrade-from">{u.original}</div>
                    <SayRow text={u.better}><div className="upgrade-to">{u.better}</div></SayRow>
                    <p className="why">{u.why_zh}</p>
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}

        {d.tone.length > 0 && (
          <section id="tone" className="anchor">
            <h2 className="section-title">语气与分寸</h2>
            <div className="notes">
              {d.tone.map((t, i) => (
                <div key={i} className="note-row">
                  <div className="turn">{t.turn ? `第 ${t.turn} 句` : ''}</div>
                  <div><p>{t.note_zh}</p>{t.alternative && <SayRow text={t.alternative}><div className="upgrade-to">{t.alternative}</div></SayRow>}</div>
                </div>
              ))}
            </div>
          </section>
        )}

        <section id="expressions" className="anchor">
          <h2 className="section-title">值得收下的表达
            {exprItems.some(i => !i.saved) && <Button size="sm" variant="ghost" icon={<LuStar />} onClick={starAll}>全部加入复习</Button>}
          </h2>
          <div className="expr-grid">
            {exprItems.map(i => (
              <div key={i.id} className="expr">
                <div className="expr-top">
                  <em>{i.data.en}</em>
                  <IconButton label={i.saved ? '移出复习' : '加入复习'} active={i.saved} className={cx('star', i.saved && 'on')} onClick={() => toggleStar(i, !i.saved)}><LuStar /></IconButton>
                </div>
                <div className="zh">{i.data.zh}</div>
                <div className="ex">{i.data.usage_zh}</div>
                {i.data.example && <SayRow text={i.data.example}><div className="ex"><i>{i.data.example}</i></div></SayRow>}
              </div>
            ))}
          </div>
        </section>

        <div className="next-focus">
          <p><small>下一次的重点</small>{d.next_focus_zh || '带着这次的修改，再打一遍同一个场景。'}</p>
          <div className="row gap-sm wrap">
            <Button loading={busy === diff} onClick={() => retry(diff)}>同样难度再练</Button>
            {diff < 3 && <Button variant="ghost-light" loading={busy === diff + 1} onClick={() => retry(diff + 1)}>提高难度：{DIFF[diff + 1]}</Button>}
          </div>
        </div>
        {sc.series_id && <div className="row" style={{ marginTop: 16 }}><LinkButton variant="primary" icon={<LuPlay />} href={'#series/' + sc.series_id}>回到剧集，看下一集</LinkButton></div>}

        <section id="transcript" className="anchor">
          <h2 className="section-title">完整对话</h2>
          <div className="script compact">
            {conv.messages.map(m => (
              <div key={m.id} className={cx('line', m.role)}>
                <div className="who">{m.role === 'partner' ? sc.partner.name : '你'}</div>
                <div className="said">{m.role === 'partner' ? clean(m.content) : m.content}</div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

function Progress({ d, id }) {
  const pr = d.progress || { fixed: [], still: [] };
  return (
    <section id={id} className="anchor progress-block">
      <h2 className="section-title">和上一次比 <small><a className="linklike" href={'#debrief/' + d.previous.conversation_id}>上一次的复盘</a></small></h2>
      <div className="deltas">
        {Object.entries(SCORE_NAMES).map(([k, v]) => {
          const n = d.scores[k] - d.previous.scores[k];
          return <div key={k}><span>{v}</span><strong>{d.previous.scores[k]} → {d.scores[k]}</strong><span className={cx('delta', n > 0 && 'up', n < 0 && 'down')}>{n > 0 ? '+' : ''}{n}</span></div>;
        })}
      </div>
      {pr.summary_zh && <p className="overall">{pr.summary_zh}</p>}
      {pr.fixed.length > 0 && (
        <div className="pairs">
          {pr.fixed.map((f, i) => (
            <div key={i} className="pair-row">
              <div className="before"><small>上一次</small><span>{f.before}</span></div>
              <div className="after"><small>这一次</small>{f.after}</div>
              <p className="why">{f.note_zh}</p>
            </div>
          ))}
        </div>
      )}
      {pr.still.length > 0 && <div className="still"><small>还在犯的</small>{pr.still.map((x, i) => <p key={i}>{x.issue_zh}{x.example && <span className="muted">：{x.example}</span>}</p>)}</div>}
    </section>
  );
}
