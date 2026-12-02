import { useState } from 'react';
import { LuArrowUpRight } from 'react-icons/lu';
import { useQuery } from '../lib/api.js';
import { ErrorBox, LoadingPanel, PageHead } from '@parley/ui';
import { cx, fmtMoney, fmtTokens, fmtUsage, shortDate } from '../lib/util.jsx';
import EChart from '../components/EChart.jsx';
import '../styles/cost.css';

export const TASK_NAMES = {
  roleplay: '角色对话', debrief: '复盘', check: '即时纠错', hint: '提示', translate: '翻译',
  scenarios: '生成场景', scenario_custom: '生成自定义场景', series: '剧集设定', episode: '剧集',
  grammar_lesson: '语法讲解', grammar_drill: '语法练习', grammar_check: '语法批改',
  theme: '生成主题', test: '连接测试', lookup: '查词', review_check: '复习检查', tts: '语音合成',
  context_summary: '上下文摘要', pronunciation: '发音评估', review: '复习调度',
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
      {error ? <ErrorBox error={error} onRetry={reload} /> : !u ? <LoadingPanel label="正在汇总用量和成本…" minHeight={520} /> : <UsageBody u={u} onRefresh={reload} />}
    </div>
  );
}

function UsageBody({ u, onRefresh }) {
  const t = u.totals;
  const allPriced = t.calls === 0 || t.unpriced_calls === 0;
  const hasLatency = Number(t.total_latency_ms) > 0;
  const conversations = u.top_conversations || [];
  const [allRecent, setAllRecent] = useState(false);
  const recent = allRecent ? u.recent : u.recent.slice(0, 8);
  return (
    <>
      <div className="usage-totals">
        <div>
          <strong>{fmtMoney(t.cost, t.calls === 0 || t.priced_calls > 0)}</strong>
          <span>总费用 · 文本 {fmtMoney(t.llm_cost, t.llm_calls === 0 || t.llm_priced_calls > 0)} · 语音 {fmtMoney(t.tts_cost, t.tts_calls === 0 || t.tts_priced_calls > 0)}{!allPriced && t.priced_calls > 0 ? '（不含未定价）' : ''}</span>
        </div>
        <div><strong>{t.calls.toLocaleString()}</strong><span>调用次数 · 对话 {t.llm_calls} · 语音 {t.tts_calls}</span></div>
        <div>
          <strong>{fmtTokens(t.total_tokens)}</strong>
          <span>token · 输入 {fmtTokens(t.prompt_tokens)}{t.cached_tokens ? `（缓存 ${fmtTokens(t.cached_tokens)}）` : ''} · 输出 {fmtTokens(t.completion_tokens)}</span>
        </div>
        <div><strong>{fmtTokens(t.chars)}</strong><span>语音合成字符</span></div>
      </div>
      {t.calls > 0 && (
        <div className="usage-reliability">
          <span>成功率 <b>{Math.round(Number(t.success_rate ?? 1) * 100)}%</b></span>
          <span>失败调用 <b>{t.errors || 0}</b></span>
          <span>平均延迟 <b>{hasLatency ? `${Math.round(Number(t.avg_latency_ms || 0))} ms` : '未记录'}</b></span>
          <span>最长 <b>{hasLatency ? `${Math.round(Number(t.max_latency_ms || 0))} ms` : '未记录'}</b></span>
        </div>
      )}

      <BudgetCard budget={u.budget} />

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
                      <small>{when(r.created_at)} · {r.model || r.provider}{r.job_id ? ' · 后台生成' : ''}{r.estimated ? ' · 估算' : ''}</small>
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

function BudgetCard({ budget }) {
  if (!budget) return null;
  if (!budget.configured) {
    return (
      <div className="budget-card budget-empty">
        <div><strong>还没有设置成本预算</strong><span>设置每日/月预算后，这里会显示提醒和月末预计花费。</span></div>
        <a className="linklike" href="#settings/model">去设置预算</a>
      </div>
    );
  }
  const rows = [
    { key: 'daily', label: '今天', spend: budget.daily_spend, limit: budget.daily_limit, pct: budget.daily_pct, over: budget.daily_over, alert: budget.daily_alert },
    { key: 'monthly', label: '本月', spend: budget.monthly_spend, limit: budget.monthly_limit, pct: budget.monthly_pct, over: budget.monthly_over, alert: budget.monthly_alert },
  ].filter(x => x.limit > 0);
  return (
    <section className={cx('budget-card', (budget.daily_alert || budget.monthly_alert || budget.projected_over) && 'alert')}>
      <div className="budget-head">
        <div><strong>成本预算</strong><span>已定价调用 · 提醒线 {budget.alert_pct}%{budget.hard_stop ? ' · 超出后停止' : ''}</span></div>
        <span className="muted small">本月预计 {fmtMoney(budget.projected_month)}</span>
      </div>
      <div className="budget-rows">
        {rows.map(row => (
          <div className="budget-row" key={row.key}>
            <span>{row.label}</span>
            <i><b style={{ width: `${Math.min(100, Math.max(0, row.pct || 0))}%` }} /></i>
            <em>{fmtMoney(row.spend)} / {fmtMoney(row.limit)}</em>
            <small>{row.over ? '已超预算' : row.alert ? '接近预算' : `${Math.round(row.pct || 0)}%`}</small>
          </div>
        ))}
      </div>
      {budget.hard_stop && (budget.daily_over || budget.monthly_over) && (
        <p>已暂停调用付费的模型和语音，{budget.monthly_over ? '下个月' : '明天'}自动恢复；也可以去<a className="linklike" href="#settings/model">设置</a>调高预算。</p>
      )}
      {budget.projected_over && <p>按当前节奏，本月预计会超过预算。</p>}
    </section>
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
  if (!days.length) return null;
  const value = d => (metric === 'cost' ? d.cost : d.total_tokens + d.chars);
  const max = Math.max(...days.map(value));
  const fmt = v => (metric === 'cost' ? fmtMoney(v) : fmtTokens(v));
  const label = d => { const [, m, dd] = d.date.split('-'); return `${Number(m)}/${Number(dd)}`; };
  const option = {
    animationDuration: 420,
    grid: { left: 50, right: 12, top: 14, bottom: 28 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: 'var(--sheet)',
      borderColor: 'var(--rule)',
      borderWidth: 1,
      padding: [9, 11],
      textStyle: { color: 'var(--ink-2)', fontSize: 12 },
      extraCssText: 'border-radius:10px;box-shadow:var(--shadow);',
      formatter: params => {
        const day = days[params[0]?.dataIndex ?? 0];
        if (!day) return '';
        return `<strong style="display:block;margin-bottom:3px;color:var(--ink)">${shortDate(day.date)}</strong>`
          + `<span style="display:block;color:var(--muted)">${day.calls} 次调用</span>`
          + `<span style="display:block">${fmtUsage(day.total_tokens, day.chars)}</span>`
          + `<span style="display:block">${fmtMoney(day.cost, day.calls === 0 || day.unpriced_calls < day.calls)}</span>`;
      },
    },
    xAxis: {
      type: 'category',
      data: days.map(label),
      axisLine: { lineStyle: { color: 'var(--rule)' } },
      axisTick: { show: false },
      axisLabel: {
        color: 'var(--muted)',
        fontSize: 10,
        hideOverlap: true,
        interval: days.length <= 10 ? 0 : 'auto',
        margin: 10,
      },
    },
    yAxis: {
      type: 'value',
      splitNumber: 4,
      axisLabel: { color: 'var(--muted)', fontSize: 10, formatter: value => fmt(value) },
      splitLine: { lineStyle: { color: 'var(--rule-2)', type: 'dashed' } },
    },
    series: [{
      type: 'bar',
      data: days.map(value),
      barMaxWidth: 24,
      itemStyle: { color: 'var(--accent)', opacity: .42, borderRadius: [3, 3, 0, 0] },
      emphasis: { itemStyle: { opacity: 1 } },
    }],
  };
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
      <EChart option={option} height={172} ariaLabel={`每天的${metric === 'cost' ? '费用' : '用量'}，最高 ${fmt(max)}`} />
    </section>
  );
}
