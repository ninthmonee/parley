import { useState } from 'react';
import { LuArrowUpRight } from 'react-icons/lu';
import { useQuery } from '../lib/api.js';
import { ErrorBox, PageHead, Skeleton } from '../ui.jsx';
import { cx, fmtMoney, fmtTokens, fmtUsage, shortDate } from '../lib/util.jsx';

export const TASK_NAMES = {
  roleplay: '角色对话', debrief: '复盘', check: '即时纠错', hint: '提示', translate: '翻译',
  scenarios: '生成场景', scenario_custom: '生成自定义场景', series: '剧集设定', episode: '剧集',
  grammar_lesson: '语法讲解', grammar_drill: '语法练习', grammar_check: '语法批改',
  theme: '生成主题', test: '连接测试', lookup: '查词', review_check: '复习检查', tts: '语音合成',
};
const taskName = t => TASK_NAMES[t] || t || '其他';
const PERIODS = [[7, '7 天'], [30, '30 天'], [90, '90 天'], [0, '全部']];

export default function Usage() {
  const [days, setDays] = useState(30);
  const { data: u, error, reload } = useQuery(`/api/usage/summary?days=${days}`);
  return (
    <div className="page usage-page">
      <PageHead title="用量" sub="每次调用模型和语音服务的 token 与费用。记录只保存在这台电脑上。">
        <div className="usage-period" role="group" aria-label="统计时间范围">
          {PERIODS.map(([d, label]) => (
            <button key={d} type="button" className={cx(days === d && 'on')} aria-pressed={days === d} onClick={() => setDays(d)}>{label}</button>
          ))}
        </div>
      </PageHead>
      {error ? <ErrorBox error={error} onRetry={reload} /> : !u ? <Skeleton lines={10} /> : <UsageBody u={u} onRefresh={reload} />}
    </div>
  );
}

function UsageBody({ u, onRefresh }) {
  const t = u.totals;
  const allPriced = t.calls === 0 || t.unpriced_calls === 0;
  const conversations = u.top_conversations || [];
  const [allRecent, setAllRecent] = useState(false);
  const recent = allRecent ? u.recent : u.recent.slice(0, 8);
  return (
    <>
      <div className="usage-totals">
        <div>
          <strong>{fmtMoney(t.cost, t.calls === 0 || t.priced_calls > 0)}</strong>
          <span>总费用{!allPriced && t.priced_calls > 0 ? '（不含未定价）' : ''}</span>
        </div>
        <div><strong>{t.calls.toLocaleString()}</strong><span>调用次数 · 对话 {t.llm_calls} · 语音 {t.tts_calls}</span></div>
        <div>
          <strong>{fmtTokens(t.total_tokens)}</strong>
          <span>token · 输入 {fmtTokens(t.prompt_tokens)}{t.cached_tokens ? `（缓存 ${fmtTokens(t.cached_tokens)}）` : ''} · 输出 {fmtTokens(t.completion_tokens)}</span>
        </div>
        <div><strong>{fmtTokens(t.chars)}</strong><span>语音合成字符</span></div>
      </div>

      <DailyChart days={u.by_day} />

      <div className="two usage-two">
        <section>
          <h2 className="usage-subhead">按模型</h2>
          {u.by_model.length ? (
            <div className="usage-table">
              <div className="usage-tr head"><span>模型</span><span>调用</span><span>用量</span><span>费用</span></div>
              {u.by_model.map(m => (
                <div className="usage-tr" key={m.provider + '/' + m.model}>
                  <span title={m.provider + '/' + m.model}><b>{m.model || '未知模型'}</b><small>{m.provider}</small></span>
                  <span>{m.calls}</span>
                  <span>{fmtUsage(m.total_tokens, m.chars)}</span>
                  <span>{fmtMoney(m.cost, m.priced_calls > 0)}</span>
                </div>
              ))}
            </div>
          ) : <p className="muted">这段时间没有调用记录。</p>}
        </section>
        <section>
          <h2 className="usage-subhead">按用途</h2>
          {u.by_task.length ? (
            <div className="usage-tasks">
              {u.by_task.map(x => (
                <div key={x.task} className="usage-task">
                  <span>{taskName(x.task)}</span>
                  <i><b style={{ width: `${((x.total_tokens + x.chars) / Math.max(1, t.total_tokens + t.chars)) * 100}%` }} /></i>
                  <em>{fmtUsage(x.total_tokens, x.chars)}</em>
                  <em>{fmtMoney(x.cost, x.unpriced_calls === 0)}</em>
                </div>
              ))}
            </div>
          ) : <p className="muted">暂无数据。</p>}
        </section>
      </div>

      <div className="two usage-two">
        <section>
          <h2 className="usage-subhead">用得最多的对话</h2>
          {conversations.length ? (
            <div className="usage-list">
              {conversations.map(c => (
                <a key={c.conversation_id} className="usage-li" href={`#${c.status === 'done' ? 'debrief' : 'scene'}/${c.conversation_id}`}>
                  <span><b>{c.title_zh || c.title || `对话 #${c.conversation_id}`}</b><small>{shortDate(c.day)} · {c.calls} 次调用 · {fmtUsage(c.total_tokens, c.chars)}</small></span>
                  <em>{fmtMoney(c.cost, c.unpriced_calls === 0 || c.cost > 0)}</em>
                </a>
              ))}
            </div>
          ) : <p className="muted">这段时间还没有和对话相关的调用。</p>}
        </section>
        <section>
          <h2 className="usage-subhead">最近的调用</h2>
          {u.recent.length ? (
            <div className="usage-list">
              {recent.map(r => {
                const body = (
                  <>
                    <span>
                      <b>{taskName(r.kind === 'tts' ? 'tts' : r.task)}{r.title_zh && <i> · {r.title_zh}</i>}</b>
                      <small>{when(r.created_at)} · {r.model || r.provider}{r.estimated ? ' · 估算' : ''}</small>
                    </span>
                    <em title={r.kind === 'tts' ? '' : `输入 ${r.prompt_tokens} · 输出 ${r.completion_tokens}`}>
                      {r.kind === 'tts' ? `${fmtTokens(r.chars)} 字符` : `${fmtTokens(r.total_tokens)} token`}<br />{fmtMoney(r.cost, r.priced)}
                    </em>
                  </>
                );
                return r.conversation_id
                  ? <a key={r.id} className="usage-li" href={`#debrief/${r.conversation_id}`}>{body}</a>
                  : <div key={r.id} className="usage-li">{body}</div>;
              })}
              {u.recent.length > 8 && (
                <button type="button" className="linklike usage-more" onClick={() => setAllRecent(v => !v)}>
                  {allRecent ? '收起' : `显示最近 ${u.recent.length} 次`}
                </button>
              )}
            </div>
          ) : <p className="muted">还没有调用记录。</p>}
        </section>
      </div>

      <p className="muted small usage-foot">
        {u.price_note}
        {t.unpriced_calls > 0 && <> 有 {t.unpriced_calls} 次调用没有价格，<a className="linklike" href="#settings/model">去设置单价<LuArrowUpRight aria-hidden="true" /></a>。</>}
        {t.estimated_calls > 0 && ` 有 ${t.estimated_calls} 次的 token 数是按字数估算的（服务商没有返回用量）。`}
        {' '}<button type="button" className="linklike" onClick={() => onRefresh()}>刷新</button>
      </p>
    </>
  );
}

function when(iso) {
  if (!iso) return '';
  const day = shortDate(iso.slice(0, 10));
  return `${day} ${iso.slice(11, 16)}`;
}

/* Bars per day; switch between token and cost, hover for the numbers. */
function DailyChart({ days }) {
  const [metric, setMetric] = useState('tokens');
  const [hover, setHover] = useState(null);
  if (!days.length) return null;
  const value = d => (metric === 'cost' ? d.cost : d.total_tokens + d.chars);
  const max = Math.max(...days.map(value));
  const fmt = v => (metric === 'cost' ? fmtMoney(v) : fmtTokens(v));
  const ticks = days.length <= 10 ? days.map((_, i) => i) : [0, Math.floor((days.length - 1) / 2), days.length - 1];
  const label = d => { const [, m, dd] = d.date.split('-'); return `${Number(m)}/${Number(dd)}`; };
  const h = hover != null ? days[hover] : null;
  return (
    <section className="usage-chart-wrap">
      <div className="usage-chart-head">
        <h2 className="usage-subhead">每天</h2>
        <div className="usage-period small" role="group" aria-label="图表指标">
          <button type="button" className={cx(metric === 'tokens' && 'on')} aria-pressed={metric === 'tokens'} onClick={() => setMetric('tokens')}>用量</button>
          <button type="button" className={cx(metric === 'cost' && 'on')} aria-pressed={metric === 'cost'} onClick={() => setMetric('cost')}>费用</button>
        </div>
        <span className="usage-chart-max muted small">{max > 0 ? `最高 ${fmt(max)}` : '这段时间没有调用'}</span>
      </div>
      <div className="usage-chart" onMouseLeave={() => setHover(null)} role="img"
        aria-label={`每天的${metric === 'cost' ? '费用' : '用量'}，最高 ${fmt(max)}`}>
        {days.map((d, i) => (
          <div key={d.date} className={cx('usage-col', hover === i && 'on')} onMouseEnter={() => setHover(i)}>
            <i style={{ height: max > 0 && value(d) > 0 ? `${Math.max(3, (value(d) / max) * 100)}%` : 0 }} />
          </div>
        ))}
        {h && (
          <div className="chart-tip usage-tip" style={{ left: `${((hover + 0.5) / days.length) * 100}%` }}>
            <strong>{shortDate(h.date)}</strong>
            <span>{h.calls} 次调用</span>
            <span>{fmtUsage(h.total_tokens, h.chars)}</span>
            <span>{fmtMoney(h.cost, h.calls === 0 || h.unpriced_calls < h.calls)}</span>
          </div>
        )}
      </div>
      <div className="usage-axis">
        {ticks.map(i => <span key={i} style={{ left: `${((i + 0.5) / days.length) * 100}%` }}>{label(days[i])}</span>)}
      </div>
    </section>
  );
}
