import { useMemo, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { LuSearch, LuStar, LuTrash2 } from 'react-icons/lu';
import { api, invalidate, setQuery, useQuery } from '../lib/api.js';
import { Empty, ErrorBox, IconButton, PageHead, Skeleton, Tabs, Tag, useToast } from '../ui.jsx';
import { SayRow } from '../components.jsx';
import { Diff, cx, shortDate } from '../lib/util.jsx';

export default function Notebook() {
  const { data, error, reload } = useQuery('/api/items');
  const toast = useToast();
  const [tab, setTab] = useState(0);
  const [type, setType] = useState('');
  const [q, setQ] = useState('');
  const kind = tab === 0 ? 'mistake' : 'expression';

  const list = useMemo(() => (data?.items || []).filter(i => i.kind === kind), [data, kind]);
  const counts = useMemo(() => {
    const c = {};
    list.forEach(i => { if (i.error_type) c[i.error_type] = (c[i.error_type] || 0) + 1; });
    return Object.entries(c).sort((a, b) => b[1] - a[1]);
  }, [list]);
  const ql = q.trim().toLowerCase();
  const shown = list.filter(i => (!type || i.error_type === type) && (!ql || JSON.stringify(i.data).toLowerCase().includes(ql)));

  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;

  const patch = (id, fn) => setQuery('/api/items', d => ({ ...d, items: d.items.map(i => (i.id === id ? fn(i) : i)) }));
  const remove = async item => {
    setQuery('/api/items', d => ({ ...d, items: d.items.filter(i => i.id !== item.id) }));
    try {
      await api('/api/items/' + item.id, { deleted: true });
      invalidate('/api/review');
      toast('已删除', {
        action: {
          label: '撤销', onClick: async () => {
            await api('/api/items/' + item.id, { deleted: false });
            setQuery('/api/items', d => ({ ...d, items: [item, ...d.items].sort((a, b) => b.id - a.id) }));
            invalidate('/api/review');
          },
        },
      });
    } catch (e) { toast(e.message, { tone: 'warn' }); reload(); }
  };
  const star = async item => {
    patch(item.id, i => ({ ...i, saved: !i.saved }));
    try { await api('/api/items/' + item.id, { saved: !item.saved }); invalidate('/api/review'); toast(item.saved ? '已移出复习' : '已加入复习，明天见'); }
    catch (e) { toast(e.message, { tone: 'warn' }); reload(); }
  };
  const all = data?.items || [];

  return (
    <div className="page" style={{ maxWidth: 920 }}>
      <PageHead title="笔记本" sub="每一条都来自你自己的对话和练习。错句自动进入复习，表达点星号后进入复习。" />
      <div className="toolbar">
        <Tabs variant="pill" label="类别" value={tab} onChange={i => { setTab(i); setType(''); }}
          items={[[0, `错句 ${all.filter(i => i.kind === 'mistake').length}`], [1, `表达 ${all.filter(i => i.kind === 'expression').length}`]]} />
        <label className="search"><LuSearch aria-hidden="true" /><input value={q} onChange={e => setQ(e.target.value)} placeholder="搜索" aria-label="搜索" /></label>
      </div>
      {kind === 'mistake' && counts.length > 0 && (
        <div className="chips">
          <button className={cx('chip', !type && 'on')} onClick={() => setType('')}>全部</button>
          {counts.map(([t, n]) => <button key={t} className={cx('chip', type === t && 'on')} onClick={() => setType(type === t ? '' : t)}>{data.error_types[t] || t}<b>{n}</b></button>)}
        </div>
      )}
      {!data ? <Skeleton lines={8} /> : shown.length === 0 ? (
        <Empty title={list.length ? '没有匹配的内容' : kind === 'mistake' ? '还没有错句' : '还没有表达'}>
          {list.length ? '换个关键词试试。' : kind === 'mistake' ? '完成一场对话的复盘或一组语法练习后，你的错句会出现在这里。' : '复盘里推荐的表达会出现在这里。'}
        </Empty>
      ) : (
        <div className="notes">
          <AnimatePresence initial={false}>
          {shown.map(i => (
            <motion.div key={i.id} className="note-row" layout initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, x: -24, transition: { duration: 0.2 } }}>
              <div className="turn">{shortDate(i.created_at)}</div>
              <div>
                {kind === 'mistake' ? (
                  <>
                    {i.data.original
                      ? <SayRow text={i.data.corrected}><Diff from={i.data.original} to={i.data.corrected} /></SayRow>
                      : <><p className="muted small">{i.data.practice?.prompt_zh}</p><SayRow text={i.data.corrected}><div className="upgrade-to">{i.data.corrected}</div></SayRow></>}
                    <p className="why">{i.data.explanation_zh}</p>
                    <div className="meta">
                      <Tag>{data.error_types[i.error_type] || i.error_type}</Tag>
                      {i.data.source === 'grammar' && <Tag tone="work">语法练习</Tag>}
                      <span className="muted small">下次复习 {shortDate(i.due)}</span>
                    </div>
                  </>
                ) : (
                  <>
                    <SayRow text={i.data.en}><div className="upgrade-to">{i.data.en}</div></SayRow>
                    <p className="why">{i.data.zh}{i.data.usage_zh ? `。${i.data.usage_zh}` : ''}</p>
                    {i.data.example && <p className="why muted"><i>{i.data.example}</i></p>}
                  </>
                )}
              </div>
              <div className="note-actions">
                {kind === 'expression' && <IconButton label={i.saved ? '移出复习' : '加入复习'} active={i.saved} className={cx('star', i.saved && 'on')} onClick={() => star(i)}><LuStar /></IconButton>}
                <IconButton label="删除" onClick={() => remove(i)}><LuTrash2 /></IconButton>
              </div>
            </motion.div>
          ))}
          </AnimatePresence>
        </div>
      )}
    </div>
  );
}
