import { useEffect, useState } from 'react';
import { LuChevronLeft, LuChevronRight } from 'react-icons/lu';
import { useQuery } from '../lib/api.js';
import { CatTag, ErrorBox, LinkButton, Skeleton, Tag } from '@parley/ui';
import { DIFF, cx } from '../lib/util.jsx';

const WEEK = ['一', '二', '三', '四', '五', '六', '日'];
const pad = n => String(n).padStart(2, '0');
const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const monthKey = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
const shiftMonth = (key, by) => { const [y, m] = key.split('-').map(Number); return monthKey(new Date(y, m - 1 + by, 1)); };
const level = n => (n >= 15 ? 'l3' : n >= 6 ? 'l2' : n > 0 ? 'l1' : '');

/* A real month calendar of practice: spoken sentences shade each day; click a day for what happened. */
export default function PracticeCalendar() {
  const now = new Date();
  const [month, setMonth] = useState(monthKey(now));
  const [picked, setPicked] = useState(iso(now));
  const { data, error, reload } = useQuery(`/api/calendar?month=${month}`);
  const thisMonth = monthKey(now);
  const todayKey = data?.today || iso(now);

  // When the month changes, select today (if it is in view) or nothing.
  useEffect(() => { setPicked(month === thisMonth ? todayKey : null); }, [month]); // eslint-disable-line

  const [y, m] = month.split('-').map(Number);
  const first = new Date(y, m - 1, 1);
  const total = new Date(y, m, 0).getDate();
  const lead = (first.getDay() + 6) % 7; // Monday first
  const cells = [...Array(lead).fill(null), ...Array.from({ length: total }, (_, i) => `${month}-${pad(i + 1)}`)];
  while (cells.length % 7) cells.push(null);

  const canPrev = !data || month > data.first_month;
  const canNext = month < thisMonth;
  const sum = data?.summary;

  return (
    <section className="cal-block">
      <div className="cal-head">
        <h2 className="section-title">练习日历</h2>
        <div className="cal-nav">
          <button type="button" className="icon-btn" aria-label="上个月" disabled={!canPrev} onClick={() => setMonth(shiftMonth(month, -1))}><LuChevronLeft /></button>
          <strong aria-live="polite">{y} 年 {m} 月</strong>
          <button type="button" className="icon-btn" aria-label="下个月" disabled={!canNext} onClick={() => setMonth(shiftMonth(month, 1))}><LuChevronRight /></button>
          {month !== thisMonth && <button type="button" className="linklike" onClick={() => setMonth(thisMonth)}>回到本月</button>}
        </div>
      </div>
      {error ? <ErrorBox error={error} onRetry={reload} /> : (
        <>
          <p className="cal-summary muted">
            {sum ? (sum.practice_days
              ? <>这个月练了 <b>{sum.practice_days}</b> 天，说了 <b>{sum.sentences}</b> 句，完成 <b>{sum.conversations}</b> 场对话{sum.reviews ? <>，复习 <b>{sum.reviews}</b> 次</> : null}{sum.grammar ? <>，做了 <b>{sum.grammar}</b> 组语法练习</> : null}。</>
              : '这个月还没有开口练习。') : ' '}
          </p>
          <div className="cal-layout">
            <div>
              <div className="cal-grid" role="grid" aria-label={`${y} 年 ${m} 月练习日历`}>
                {WEEK.map(w => <div key={w} className="cal-dow" role="columnheader">{w}</div>)}
                {cells.map((key, i) => {
                  if (!key) return <div key={'b' + i} className="cal-cell blank" aria-hidden="true" />;
                  const d = data?.days?.[key];
                  const n = d?.sentences || 0;
                  const done = d?.conversations?.filter(c => c.status === 'done').length || 0;
                  const future = key > todayKey;
                  const parts = [n && `说了 ${n} 句`, done && `${done} 场对话`, d?.reviews && `复习 ${d.reviews} 次`, d?.grammar && `语法 ${d.grammar} 组`].filter(Boolean);
                  return (
                    <button key={key} type="button" role="gridcell" disabled={future || !data}
                      className={cx('cal-cell', level(n), key === todayKey && 'today', key === picked && 'picked', future && 'future')}
                      aria-pressed={key === picked} aria-label={`${m} 月 ${Number(key.slice(8))} 日${key === todayKey ? '（今天）' : ''}：${parts.join('，') || '没有练习'}`}
                      onClick={() => setPicked(key)}>
                      <span className="cal-num">{Number(key.slice(8))}</span>
                      {n > 0 && <span className="cal-n">{n} 句</span>}
                      <span className="cal-marks" aria-hidden="true">
                        {Array.from({ length: Math.min(done, 4) }, (_, j) => <i key={j} className="dot" />)}
                        {d?.reviews > 0 && <i className="ring" />}
                        {d?.grammar > 0 && <i className="sq" />}
                      </span>
                    </button>
                  );
                })}
              </div>
              <div className="cal-legend muted small" aria-hidden="true">
                <span>开口越多颜色越深</span>
                <span><i className="l1" /><i className="l2" /><i className="l3" /></span>
                <span><i className="dot" />完成的对话</span>
                <span><i className="ring" />复习</span>
                <span><i className="sq" />语法练习</span>
              </div>
            </div>
            <DayPanel day={picked} data={data} today={todayKey} />
          </div>
        </>
      )}
    </section>
  );
}

function DayPanel({ day, data, today }) {
  if (!data) return <aside className="cal-day"><Skeleton lines={4} /></aside>;
  if (!day) return <aside className="cal-day"><p className="muted">点日历上的某一天，查看那天练了什么。</p></aside>;
  const d = data.days[day] || { sentences: 0, conversations: [], reviews: 0, grammar: 0 };
  const date = new Date(day + 'T12:00:00');
  const title = `${date.getMonth() + 1} 月 ${date.getDate()} 日 星期${WEEK[(date.getDay() + 6) % 7]}`;
  const empty = !d.sentences && !d.conversations.length && !d.reviews && !d.grammar;
  return (
    <aside className="cal-day" aria-live="polite">
      <h3>{title}{day === today && <Tag>今天</Tag>}</h3>
      {empty ? (
        day === today
          ? <><p className="muted">今天还没有开口。</p><LinkButton variant="primary" size="sm" href="#today">去选一个场景</LinkButton></>
          : <p className="muted">这天没有练习。</p>
      ) : (
        <>
          <div className="cal-day-stats">
            <div><b>{d.sentences}</b>句英文</div>
            <div><b>{d.reviews}</b>次复习</div>
            <div><b>{d.grammar}</b>组语法</div>
          </div>
          {d.conversations.length > 0 && (
            <ul className="cal-convs">
              {d.conversations.map(c => (
                <li key={c.id}>
                  <a href={`#${c.status === 'done' ? 'debrief' : 'scene'}/${c.id}`}>
                    <span className="cal-conv-title">{c.title_zh || c.title}</span>
                    <span className="cal-conv-sub">
                      <CatTag c={c.category} />
                      {c.episode && <span>第 {c.episode.no} 集</span>}
                      {c.partner && <span>和 {c.partner}</span>}
                      <span>{c.turns} 句</span>
                      {c.difficulty && <span>{DIFF[c.difficulty]}</span>}
                      {c.status !== 'done' && <Tag tone="work">未完成</Tag>}
                    </span>
                    {c.scores && (
                      <span className="cal-conv-scores" aria-label={`任务 ${c.scores.task}，语法 ${c.scores.grammar}，地道 ${c.scores.naturalness}，语气 ${c.scores.tone}`}>
                        <span><b>{c.scores.task}</b>任务</span><span><b>{c.scores.grammar}</b>语法</span>
                        <span><b>{c.scores.naturalness}</b>地道</span><span><b>{c.scores.tone}</b>语气</span>
                      </span>
                    )}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </aside>
  );
}
