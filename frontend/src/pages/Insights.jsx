import { useState } from 'react';
import { useQuery } from '../lib/api.js';
import { ErrorBox, PageHead, Skeleton } from '../ui.jsx';
import { SCORE_NAMES, cx } from '../lib/util.jsx';

const SERIES = [['task', 'var(--accent)'], ['grammar', 'var(--wrong)'], ['naturalness', 'var(--right)'], ['tone', 'var(--life)']];

export default function Insights() {
  const { data: s, error, reload } = useQuery('/api/stats');
  const [hover, setHover] = useState(null);
  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  if (!s) return <div className="page"><Skeleton lines={10} /></div>;

  const errs = Object.entries(s.errors);
  const max = Math.max(1, ...errs.map(e => e[1]));
  const days = [];
  const end = new Date(); end.setHours(12, 0, 0, 0);
  const start = new Date(end); start.setDate(start.getDate() - 83 - start.getDay());
  for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    days.push({ key, n: s.activity[key] || 0 });
  }
  const recent = s.sessions.slice(-20);
  const W = 600, H = 180;
  const x = i => (recent.length < 2 ? W / 2 : (i * W) / (recent.length - 1));
  const y = v => H - (v / 100) * H;

  return (
    <div className="page">
      <PageHead title="进步" sub="错误类型的分布决定了每天的场景和推荐的语法专题。" />
      <div className="stat-row">
        <div className="stat"><strong>{s.streak}</strong><span>连续天数</span></div>
        <div className="stat"><strong>{s.sessions.length}</strong><span>完成的对话</span></div>
        <div className="stat"><strong>{s.words.toLocaleString()}</strong><span>说出的英文单词</span></div>
        <div className="stat"><strong>{s.reviewed}</strong><span>复习次数</span></div>
      </div>
      <div className="two">
        <section>
          <h2 className="section-title">最近 30 天的错误类型</h2>
          {errs.length ? (
            <div className="bars">
              {errs.map(([t, n]) => (
                <div key={t} className="bar-row"><span>{s.error_types[t] || t}</span><div className="track"><i style={{ width: `${(n / max) * 100}%` }} /></div><b>{n}</b></div>
              ))}
            </div>
          ) : <p className="muted">完成几场复盘后，这里会显示你最常犯的错误。</p>}
        </section>
        <section>
          <h2 className="section-title">练习日历 <small>最近 12 周</small></h2>
          <div className="heat">{days.map(d => <i key={d.key} title={`${d.key}：${d.n} 句`} className={cx(d.n >= 15 ? 'l3' : d.n >= 6 ? 'l2' : d.n ? 'l1' : '')} />)}</div>
        </section>
      </div>
      <section className="trend">
        <h2 className="section-title">得分趋势 <small>最近 {recent.length} 场</small></h2>
        {recent.length >= 2 ? (
          <>
            <div className="trend-chart" onMouseLeave={() => setHover(null)}>
              <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="得分趋势"
                onMouseMove={e => { const r = e.currentTarget.getBoundingClientRect(); setHover(Math.round(((e.clientX - r.left) / r.width) * (recent.length - 1))); }}>
                {[25, 50, 75].map(v => <line key={v} x1="0" x2={W} y1={y(v)} y2={y(v)} stroke="var(--rule)" strokeDasharray="3 4" vectorEffect="non-scaling-stroke" />)}
                {hover != null && <line x1={x(hover)} x2={x(hover)} y1="0" y2={H} stroke="var(--muted)" vectorEffect="non-scaling-stroke" />}
                {SERIES.map(([k, c]) => <polyline key={k} fill="none" stroke={c} strokeWidth="1.8" strokeLinejoin="round" vectorEffect="non-scaling-stroke" points={recent.map((r, i) => `${x(i)},${y(r.scores[k])}`).join(' ')} />)}
              </svg>
              {hover != null && recent[hover] && (
                <div className="chart-tip" style={{ left: `${(x(hover) / W) * 100}%` }}>
                  <strong>{recent[hover].title}</strong><span className="muted small">{recent[hover].date}</span>
                  {SERIES.map(([k, c]) => <span key={k}><i style={{ background: c }} />{SCORE_NAMES[k]} {recent[hover].scores[k]}</span>)}
                </div>
              )}
            </div>
            <div className="legend">{SERIES.map(([k, c]) => <span key={k}><i style={{ background: c }} />{SCORE_NAMES[k]}</span>)}</div>
          </>
        ) : <p className="muted">完成两场以上的复盘后，这里会画出四项得分的变化。</p>}
      </section>
    </div>
  );
}
