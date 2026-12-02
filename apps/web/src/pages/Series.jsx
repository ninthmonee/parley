import { useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { LuArrowLeft, LuChevronDown, LuLock, LuPlay } from 'react-icons/lu';
import { api, invalidate, useQuery } from '../lib/api.js';
import { Avatar, Button, CatTag, ErrorBox, LinkButton, LoadingPanel, PageHead, Steps, useToast } from '@parley/ui';
import { cx, go, shortDate } from '../lib/util.jsx';
import { playEpisode } from './Today.jsx';

export default function Series({ id }) {
  const { data: all, error, reload } = useQuery('/api/series');
  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  if (!all) return <div className="page"><LoadingPanel label="正在读取连续剧…" minHeight={480} /></div>;
  const ser = id === 'new' ? null : id ? all.series.find(x => String(x.id) === String(id)) : all.series.find(x => x.status === 'active');
  return ser ? <Detail ser={ser} /> : <Chooser all={all} />;
}

const PREMISE_NOTES = {
  new_job: '经理、同事、客户和楼上的邻居',
  new_city: '房东、邻居、医生和新朋友',
  team_lead: '难缠的利益相关方、需要帮助的队友',
  freelance: '客户、品牌方、谈价格和范围',
};

function Chooser({ all }) {
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState('');
  const toast = useToast();
  const create = async body => {
    setBusy(true);
    try { const s = await api('/api/series', body); invalidate('/api/series', '/api/today'); go('#series/' + s.id); }
    catch (e) { toast(e.message, { tone: 'warn' }); setBusy(false); }
  };
  if (busy) return <div className="page narrow"><Steps title="正在写这一季的剧本" hint="通常需要半分钟到一分钟。" steps={['设计 4–5 个人物', '写 8 集大纲和主线', '安排前后呼应的情节']} /></div>;
  return (
    <div className="page narrow">
      <a className="back" href="#today"><LuArrowLeft />今日</a>
      <PageHead title="选一个故事" sub="一季 8 集，每集是和剧中某个人的一场对话。人物固定，故事接着上一集发展；你说过的话、答应过的事，后面的角色都会记得。" />
      <div className="premises">
        {all.premises.map(p => (
          <motion.button key={p.key} className="premise" onClick={() => create({ premise_key: p.key })}
            initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.18 }} whileHover={{ y: -3 }}>
            <span>{p.title_zh}</span><small>{PREMISE_NOTES[p.key]}</small>
          </motion.button>
        ))}
      </div>
      <form className="custom-box" style={{ marginTop: 16 }} onSubmit={e => { e.preventDefault(); if (text.trim()) create({ premise: text.trim() }); }}>
        <input value={text} onChange={e => setText(e.target.value)} maxLength={400} placeholder="或者写下你想要的故事，例如：在伦敦读研的一学期" aria-label="自定义故事" />
        <Button type="submit" disabled={!text.trim()}>用这个故事</Button>
      </form>
      {all.series.length > 0 && <>
        <h2 className="section-title">以前的剧</h2>
        {all.series.map(x => (
          <a key={x.id} className="history-row" href={'#series/' + x.id}>
            <div className="h-date">{shortDate(x.created_at)}</div>
            <div><div className="h-title">{x.title_zh}</div><div className="h-sub">{x.done} / {x.episodes.length} 集{x.status === 'active' && '，正在播出'}</div></div><div />
          </a>
        ))}
      </>}
    </div>
  );
}

function Detail({ ser }) {
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const play = async () => {
    setBusy(true);
    try { await playEpisode(ser.id); } catch (e) { toast(e.message, { tone: 'warn' }); setBusy(false); }
  };
  return (
    <div className="page" style={{ maxWidth: 980 }}>
      <a className="back" href="#today"><LuArrowLeft />今日</a>
      <p className="eyebrow">{ser.status === 'active' ? '正在播出' : '已归档'} · 已完成 {ser.done} / {ser.episodes.length} 集</p>
      <h1 className="lesson-title">{ser.title_zh}</h1>
      <p className="lesson-en">{ser.title}</p>
      <p className="lesson-summary">{ser.premise_zh}</p>
      <p className="muted" style={{ marginTop: 10 }}>你在剧中：{ser.your_role_zh}。{ser.setting_zh}</p>

      <h2 className="section-title">人物</h2>
      <div className="cast-grid">
        {ser.cast.map(c => <div key={c.name} className="cast-card"><Avatar name={c.name} size={44} /><div className="cast-name">{c.name}</div><div className="cast-role">{c.relation_zh || c.role}</div><p>{c.persona_zh}</p></div>)}
      </div>

      <h2 className="section-title">剧集</h2>
      <ol className="episodes">
        {ser.episodes.map(e => (
          <li key={e.no} className={cx('episode', e.state)}>
            <span className="ep-no">{e.state === 'locked' ? <LuLock /> : e.no}</span>
            <div>
              <div className="ep-title">{e.title_zh || e.title} <small>{e.title}</small></div>
              <p>{e.state === 'locked' ? '完成前面的剧集后解锁' : e.beat_zh}</p>
              <div className="h-sub"><CatTag c={e.category} /><span>与 {e.partner}</span>
                {e.conversation?.scores && <span>任务 {e.conversation.scores.task}，语法 {e.conversation.scores.grammar}</span>}</div>
            </div>
            <div>
              {e.state === 'done' && <LinkButton size="sm" href={'#debrief/' + e.conversation.id}>看复盘</LinkButton>}
              {(e.state === 'current' || e.state === 'next') && ser.status === 'active' && <Button size="sm" variant="primary" icon={<LuPlay />} loading={busy} onClick={play}>{e.state === 'current' ? '继续' : '开始'}</Button>}
            </div>
          </li>
        ))}
      </ol>

      {ser.recaps.length > 0 && (
        <Collapsible title="前情提要（角色记得的事）">
          <ol className="recaps">{ser.recaps.map(([n, r]) => <li key={n}><strong>第 {n} 集</strong> {r}</li>)}</ol>
        </Collapsible>
      )}
      <div className="row" style={{ marginTop: 40 }}><LinkButton variant="ghost" href="#series/new">{ser.done === ser.episodes.length ? '开始新的一季' : '换一部剧'}</LinkButton></div>
    </div>
  );
}

function Collapsible({ title, children }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={cx('disclosure', open && 'open')}>
      <button type="button" className="disclosure-btn" aria-expanded={open} onClick={() => setOpen(o => !o)}>{title}<LuChevronDown /></button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div className="disclosure-panel" initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }}
            transition={{ type: 'spring', stiffness: 260, damping: 32 }}>
            {children}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
