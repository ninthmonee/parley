import { LuArrowUpRight } from 'react-icons/lu';
import { useQuery } from '../lib/api.js';
import { ErrorBox, LoadingPanel, PageHead } from '@parley/ui';
import { SCORE_NAMES } from '../lib/util.jsx';
import PracticeCalendar from '../components/PracticeCalendar.jsx';
import EChart from '../components/EChart.jsx';
import '../styles/progress.css';

const SERIES = [
  ['task', 'var(--accent)'],
  ['grammar', 'var(--wrong)'],
  ['naturalness', 'var(--right)'],
  ['tone', 'var(--life)'],
];
const ERROR_COLORS = ['var(--wrong)', 'var(--gold)', 'var(--right)'];

const n = value => Number(value || 0);
const fmt = value => {
  const number = n(value);
  return Number.isInteger(number) ? number : Number(number.toFixed(1));
};
const pct = value => `${Math.round(n(value) * 100)}%`;
const shortWeek = value => String(value || '').slice(5).replace('-', '/');
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));

const tooltip = {
  backgroundColor: 'var(--sheet)',
  borderColor: 'var(--rule)',
  borderWidth: 1,
  padding: [9, 11],
  textStyle: { color: 'var(--ink-2)', fontSize: 12 },
  extraCssText: 'border-radius:10px;box-shadow:var(--shadow);',
};

export default function Insights() {
  const { data: s, error, reload } = useQuery('/api/stats');
  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  if (!s) return <div className="page"><LoadingPanel label="正在整理进步数据…" minHeight={520} /></div>;

  const transfer = s.transfer || {};
  const transferTypes = transfer.by_type || [];
  const transferPct = Math.round(n(transfer.recurrence_rate) * 100);
  const reuse = transfer.expression_reuse || {};
  const reviewRecurrence = transfer.review_recurrence || {};
  const weekly = s.weekly || {};
  const current = weekly.current || {};
  const previous = weekly.previous || {};
  const mastery = s.mastery || {};
  const retention = s.review_retention || {};
  const trend = s.error_trend || [];
  const speech = s.speech || {};
  const recent = (s.sessions || []).slice(-20);
  const errorTypes = s.error_types || {};
  const reuseRate = current.expression_reuse_total > 0
    ? current.expression_reuse_rate
    : reuse.rate;

  const weeklyRows = [
    ['完成的对话', current.sessions, previous.sessions, '场'],
    ['复习次数', current.reviewed, previous.reviewed, '次'],
    ['复习保留率', Math.round(n(current.review_retention_rate) * 100), Math.round(n(previous.review_retention_rate) * 100), '%'],
    ['新错误', current.mistakes, previous.mistakes, '处', true],
    ['口语 WPM', current.speech?.avg_wpm, previous.speech?.avg_wpm, ''],
    ['平均停顿', current.speech?.avg_pauses, previous.speech?.avg_pauses, '次', true],
    ['填充词', current.speech?.avg_fillers, previous.speech?.avg_fillers, '次', true],
  ];

  return (
    <div className="page progress-page">
      <PageHead title="进步" sub="看结果，不看热闹：保留率、掌握时间和迁移效果比打卡数字更重要。">
        <a className="linklike head-link" href="#usage">模型用量与费用<LuArrowUpRight aria-hidden="true" /></a>
      </PageHead>

      <div className="outcome-row">
        <div className="outcome">
          <strong>{pct(current.review_retention_rate)}</strong>
          <span>本周复习保留率</span>
          <small>{current.reviewed || 0} 次复习</small>
        </div>
        <div className="outcome">
          <strong>{mastery.mastered_types || 0}</strong>
          <span>已稳定错误类型</span>
          <small>连续 30 天未复发</small>
        </div>
        <div className="outcome">
          <strong>{fmt(mastery.avg_mastery_days)}<em>天</em></strong>
          <span>平均掌握时间</span>
          <small>已稳定类型的观察周期</small>
        </div>
        <div className="outcome">
          <strong>{pct(reuseRate)}</strong>
          <span>表达主动复用</span>
          <small>{reuse.reused || 0} / {reuse.total || 0} 条收藏表达</small>
        </div>
      </div>
      <p className="progress-activity muted small">
        连续 {s.streak} 天 · 共完成 {s.sessions_total ?? s.sessions?.length ?? 0} 场 · 说出 {n(s.words).toLocaleString()} 词 · 复习 {s.reviewed || 0} 次
      </p>

      <section className="weekly-report">
        <h2 className="section-title">本周复盘 <small>和上周对比</small></h2>
        <div className="weekly-grid">
          {weeklyRows.map(([label, value, prev, unit, down]) => (
            <Compare key={label} label={label} value={value} previous={prev} unit={unit} goodWhenDown={down} />
          ))}
        </div>
        <p className="muted small">{weekly.summary_zh || '完成几场练习后，这里会给出本周结果和变化。'}</p>
      </section>

      <section className="progress-trend-section">
        <h2 className="section-title">错误类型趋势 <small>最近 8 周</small></h2>
        {trend.length && Object.keys(trend.reduce((all, week) => ({ ...all, ...week.types }), {})).length
          ? <ErrorTrend weeks={trend} errorTypes={errorTypes} />
          : <p className="muted">还没有足够的错误记录。完成几场带纠错的复盘后，这里会显示趋势。</p>}
      </section>

      <div className="progress-two">
        <section>
          <h2 className="section-title">掌握时间 <small>从首次出现到稳定</small></h2>
          {mastery.items?.length ? (
            <div className="mastery-list">
              {mastery.items.slice(0, 6).map(item => (
                <div key={item.type} className="mastery-row">
                  <span>{errorTypes[item.type] || item.type}</span>
                  <b>{item.days} 天</b>
                  <small className={item.fixed ? 'fixed' : ''}>{item.fixed ? '已稳定' : item.status === 'recurring' ? '仍在复发' : '观察中'}</small>
                </div>
              ))}
            </div>
          ) : <p className="muted">还没有可计算掌握周期的错误类型。</p>}
        </section>
        <section>
          <h2 className="section-title">复习保留率 <small>最近 8 周</small></h2>
          <div className="retention-head">
            <strong>{pct(retention.rate)}</strong>
            <span>{retention.retained || 0} / {retention.reviewed || 0} 次评 good 或 easy</span>
          </div>
          <RetentionChart weeks={retention.weeks || []} />
        </section>
      </div>

      <section className="speech-week">
        <h2 className="section-title">本周口语 <small>录音统计</small></h2>
        {current.speech?.samples > 0 || speech.samples > 0 ? (
          <>
            <div className="speech-summary-row">
              <div><strong>{fmt(current.speech?.avg_wpm || speech.avg_wpm)}</strong><span>WPM</span></div>
              <div><strong>{fmt(current.speech?.avg_pauses)}</strong><span>平均停顿</span></div>
              <div><strong>{fmt(current.speech?.avg_fillers)}</strong><span>填充词</span></div>
              <div><strong>{current.speech?.samples || speech.samples}</strong><span>录音片段</span></div>
            </div>
            {speech.weekly?.some(week => week.samples > 0) && (
              <SpeechChart weeks={speech.weekly} />
            )}
          </>
        ) : <p className="muted">开始使用语音练习后，这里会显示语速、停顿和填充词变化。</p>}
      </section>

      <section className="transfer">
        <h2 className="section-title">纠正后还在犯吗 <small>同类错误的迁移情况</small></h2>
        {transferTypes.length ? (
          <>
            <div className="transfer-summary">
              <div><strong>{transferPct}%</strong><span>同类错误复发占比</span></div>
              <div><strong>{transfer.repeated || 0}</strong><span>重复出现</span></div>
              <div><strong>{transfer.types_fixed || 0}</strong><span>近 {transfer.window_days || 30} 天未复发</span></div>
            </div>
            <TransferChart rows={transferTypes.slice(0, 6)} errorTypes={errorTypes} />
            <p className="muted small transfer-note">
              每一行是“后来重复出现 / 出现过的场次”。第一次出现只作为基准；数字越低，说明这个错误越少回来。
              {transfer.fixed_types?.length > 0 && ` 最近没再犯：${transfer.fixed_types.map(t => errorTypes[t.type] || t.type).join('、')}。`}
            </p>
            {reuse.total > 0 && (
              <p className="muted small transfer-note">
                收藏表达复用：{reuse.reused || 0} / {reuse.total} 条后来在对话里用上了（{pct(reuse.rate)}）。
              </p>
            )}
            {reviewRecurrence.reviewed_items > 0 && (
              <p className="muted small transfer-note">
                复习后迁移：{reviewRecurrence.recurrent_items || 0} / {reviewRecurrence.reviewed_items} 个复习条目后来又在对话里出现（{pct(reviewRecurrence.rate)}）。
                这个数字越低，说明复习越能带进真实表达。
              </p>
            )}
          </>
        ) : <p className="muted">完成几场有纠正的复盘后，这里会显示哪些错误在后来还会反复出现。</p>}
      </section>

      <section className="trend">
        <h2 className="section-title">得分趋势 <small>最近 {recent.length} 场</small></h2>
        {recent.length >= 2 ? (
          <>
            <ScoreTrend recent={recent} />
            <div className="legend">{SERIES.map(([k, c]) => <span key={k}><i style={{ background: c }} />{SCORE_NAMES[k]}</span>)}</div>
          </>
        ) : <p className="muted">完成两场以上的复盘后，这里会画出四项得分的变化。</p>}
      </section>

      <PracticeCalendar />
    </div>
  );
}

function Compare({ label, value, previous, unit = '', goodWhenDown = false }) {
  const current = n(value);
  const before = n(previous);
  const delta = current - before;
  const direction = delta === 0 ? '' : (goodWhenDown ? delta < 0 : delta > 0) ? 'good' : 'bad';
  return (
    <div className="compare">
      <span>{label}</span>
      <strong>{fmt(current)}{unit}</strong>
      <small className={direction}>{delta > 0 ? '+' : ''}{fmt(delta)}{unit} vs 上周</small>
    </div>
  );
}

function ErrorTrend({ weeks, errorTypes }) {
  const totals = {};
  weeks.forEach(week => Object.entries(week.types || {}).forEach(([type, count]) => {
    totals[type] = (totals[type] || 0) + n(count);
  }));
  const types = Object.entries(totals).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([type]) => type);
  if (!types.length) return <p className="muted">还没有足够的错误记录。</p>;
  const option = {
    animationDuration: 420,
    grid: { left: 34, right: 14, top: 14, bottom: 28 },
    tooltip: {
      ...tooltip,
      trigger: 'axis',
      axisPointer: { type: 'line', lineStyle: { color: 'var(--rule)' } },
      formatter: params => {
        const week = weeks[params[0]?.dataIndex ?? 0];
        if (!week) return '';
        return `<strong style="display:block;margin-bottom:4px;color:var(--ink)">${shortWeek(week.week_start)}</strong>`
          + params.map(item => `<span style="display:flex;align-items:center;gap:6px;line-height:1.7"><i style="width:7px;height:7px;border-radius:50%;background:${item.color}"></i>${esc(item.seriesName)} <b style="margin-left:auto;color:var(--ink)">${item.value}</b></span>`).join('');
      },
    },
    xAxis: {
      type: 'category',
      data: weeks.map(week => shortWeek(week.week_start)),
      axisLine: { lineStyle: { color: 'var(--rule)' } },
      axisTick: { show: false },
      axisLabel: { color: 'var(--muted)', fontSize: 10, hideOverlap: true, margin: 10 },
    },
    yAxis: {
      type: 'value',
      minInterval: 1,
      splitNumber: 3,
      axisLabel: { color: 'var(--muted)', fontSize: 10 },
      splitLine: { lineStyle: { color: 'var(--rule-2)', type: 'dashed' } },
    },
    series: types.map((type, index) => ({
      name: errorTypes[type] || type,
      type: 'line',
      data: weeks.map(week => n(week.types?.[type])),
      symbol: 'circle',
      symbolSize: 5,
      lineStyle: { width: 2, color: ERROR_COLORS[index] },
      itemStyle: { color: ERROR_COLORS[index] },
      emphasis: { focus: 'series' },
    })),
  };
  return (
    <>
      <div className="progress-trend"><EChart option={option} height={210} ariaLabel="错误类型周趋势" /></div>
      <div className="trend-legend">
        {types.map((type, index) => (
          <span key={type}><i style={{ background: ERROR_COLORS[index] }} />{errorTypes[type] || type}</span>
        ))}
      </div>
    </>
  );
}

function ScoreTrend({ recent }) {
  const option = {
    animationDuration: 420,
    grid: { left: 34, right: 14, top: 14, bottom: 28 },
    tooltip: {
      ...tooltip,
      trigger: 'axis',
      axisPointer: { type: 'line', lineStyle: { color: 'var(--rule)' } },
      formatter: params => {
        const session = recent[params[0]?.dataIndex ?? 0];
        if (!session) return '';
        return `<strong style="display:block;color:var(--ink)">${esc(session.title)}</strong>`
          + `<span style="display:block;margin-bottom:5px;color:var(--muted);font-size:11px">${esc(session.date)}</span>`
          + params.map(item => `<span style="display:flex;align-items:center;gap:6px;line-height:1.7"><i style="width:7px;height:7px;border-radius:50%;background:${item.color}"></i>${esc(item.seriesName)} <b style="margin-left:auto;color:var(--ink)">${item.value}</b></span>`).join('');
      },
    },
    xAxis: {
      type: 'category',
      data: recent.map(session => String(session.date || '').slice(5).replace('-', '/')),
      boundaryGap: false,
      axisLine: { lineStyle: { color: 'var(--rule)' } },
      axisTick: { show: false },
      axisLabel: { color: 'var(--muted)', fontSize: 10, hideOverlap: true, margin: 10 },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      interval: 25,
      axisLabel: { color: 'var(--muted)', fontSize: 10 },
      splitLine: { lineStyle: { color: 'var(--rule-2)', type: 'dashed' } },
    },
    series: SERIES.map(([key, color]) => ({
      name: SCORE_NAMES[key],
      type: 'line',
      data: recent.map(session => n(session.scores?.[key])),
      showSymbol: recent.length <= 14,
      symbol: 'circle',
      symbolSize: 5,
      lineStyle: { width: 1.8, color },
      itemStyle: { color },
      emphasis: { focus: 'series' },
    })),
  };
  return <div className="trend-chart"><EChart option={option} height={200} ariaLabel="得分趋势" /></div>;
}

function RetentionChart({ weeks }) {
  const option = {
    animationDuration: 380,
    grid: { left: 34, right: 8, top: 10, bottom: 26 },
    tooltip: {
      ...tooltip,
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: params => {
        const week = weeks[params[0]?.dataIndex ?? 0];
        if (!week) return '';
        return `<strong style="display:block;margin-bottom:3px;color:var(--ink)">${esc(week.week_start)}</strong>`
          + `<span style="display:block">保留率 ${pct(week.rate)}</span>`
          + `<span style="display:block;color:var(--muted)">${week.retained} / ${week.reviewed} 次</span>`;
      },
    },
    xAxis: {
      type: 'category',
      data: weeks.map(week => shortWeek(week.week_start)),
      axisLine: { lineStyle: { color: 'var(--rule)' } },
      axisTick: { show: false },
      axisLabel: { color: 'var(--muted)', fontSize: 9, hideOverlap: true, margin: 8 },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      splitNumber: 2,
      axisLabel: { color: 'var(--muted)', fontSize: 9, formatter: '{value}%' },
      splitLine: { lineStyle: { color: 'var(--rule-2)', type: 'dashed' } },
    },
    series: [{
      type: 'bar',
      data: weeks.map(week => Math.round(n(week.rate) * 100)),
      barMaxWidth: 22,
      itemStyle: { color: 'var(--accent)', opacity: .72, borderRadius: [3, 3, 0, 0] },
      emphasis: { itemStyle: { opacity: 1 } },
    }],
  };
  return <div className="retention-chart"><EChart option={option} height={124} ariaLabel="每周复习保留率" /></div>;
}

function SpeechChart({ weeks }) {
  const option = {
    animationDuration: 380,
    grid: { left: 34, right: 8, top: 10, bottom: 26 },
    tooltip: {
      ...tooltip,
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: params => {
        const week = weeks[params[0]?.dataIndex ?? 0];
        if (!week) return '';
        return `<strong style="display:block;margin-bottom:3px;color:var(--ink)">${esc(week.week_start)}</strong>`
          + `<span style="display:block">${week.avg_wpm} WPM</span>`
          + `<span style="display:block;color:var(--muted)">${week.samples} 个录音片段</span>`;
      },
    },
    xAxis: {
      type: 'category',
      data: weeks.map(week => shortWeek(week.week_start)),
      axisLine: { lineStyle: { color: 'var(--rule)' } },
      axisTick: { show: false },
      axisLabel: { color: 'var(--muted)', fontSize: 9, hideOverlap: true, margin: 8 },
    },
    yAxis: {
      type: 'value',
      splitNumber: 2,
      axisLabel: { color: 'var(--muted)', fontSize: 9 },
      splitLine: { lineStyle: { color: 'var(--rule-2)', type: 'dashed' } },
    },
    series: [{
      type: 'bar',
      data: weeks.map(week => n(week.avg_wpm)),
      barMaxWidth: 22,
      itemStyle: { color: 'var(--accent)', opacity: .62, borderRadius: [3, 3, 0, 0] },
      emphasis: { itemStyle: { opacity: 1 } },
    }],
  };
  return <div className="speech-chart"><EChart option={option} height={124} ariaLabel="每周口语语速" /></div>;
}

function TransferChart({ rows, errorTypes }) {
  const option = {
    animationDuration: 380,
    grid: { left: 112, right: 42, top: 6, bottom: 10 },
    tooltip: {
      ...tooltip,
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: params => {
        const row = rows[params[0]?.dataIndex ?? 0];
        if (!row) return '';
        return `<strong style="display:block;margin-bottom:3px;color:var(--ink)">${esc(errorTypes[row.type] || row.type)}</strong>`
          + `<span style="display:block">复发 ${row.recurred} / ${row.appearances} 场（${pct(row.rate)}）</span>`;
      },
    },
    xAxis: {
      type: 'value',
      min: 0,
      max: 100,
      axisLabel: { show: false },
      splitLine: { show: false },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: rows.map(row => errorTypes[row.type] || row.type),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: 'var(--ink-2)', fontSize: 11, width: 104, overflow: 'truncate' },
    },
    series: [{
      type: 'bar',
      data: rows.map(row => Math.round(Math.max(0, Math.min(1, n(row.rate))) * 100)),
      barWidth: 8,
      itemStyle: { color: 'var(--wrong)', opacity: .62, borderRadius: [0, 4, 4, 0] },
      label: {
        show: true,
        position: 'right',
        color: 'var(--muted)',
        fontSize: 10,
        formatter: params => `${rows[params.dataIndex]?.recurred ?? 0}/${rows[params.dataIndex]?.appearances ?? 0}`,
      },
      emphasis: { itemStyle: { opacity: .9 } },
    }],
  };
  return <div className="transfer-chart"><EChart option={option} height={Math.max(100, rows.length * 28 + 16)} ariaLabel="错误类型复发比例" /></div>;
}
