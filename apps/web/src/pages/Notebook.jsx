import { useEffect, useMemo, useState } from 'react';
import { LuRotateCcw, LuSearch, LuStar, LuTrash2 } from 'react-icons/lu';
import { api, invalidate, setQuery, useQuery } from '../lib/api.js';
import { Button, Empty, ErrorBox, IconButton, LoadingPanel, PageHead, Tabs, Tag, useToast } from '@parley/ui';
import { SayRow } from '../components.jsx';
import { Diff, cx, shortDate } from '../lib/util.jsx';

const TABS = [
  { key: 'word', label: '生词' },
  { key: 'sentence', label: '句子' },
  { key: 'mistake', label: '错句' },
  { key: 'expression', label: '表达' },
  { key: 'all', label: '全部' },
];

const PAGE_SIZE = 50;

function queryFor(tab, q, offset) {
  const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
  if (q) params.set('q', q);
  if (tab === 'word') params.set('entry_type', 'word');
  if (tab === 'sentence') params.set('entry_type', 'sentence');
  if (tab === 'mistake') { params.set('entry_type', 'sentence'); params.set('kind', 'mistake'); }
  if (tab === 'expression') { params.set('entry_type', 'sentence'); params.set('kind', 'expression'); }
  return '/api/items?' + params.toString();
}

function readCount(counts, ...keys) {
  if (!counts) return null;
  for (const key of keys) {
    const value = counts[key];
    if (typeof value === 'number') return value;
    if (value && typeof value === 'object') {
      for (const field of ['total', 'count', 'due']) {
        if (typeof value[field] === 'number') return value[field];
      }
    }
  }
  return null;
}

function countFor(counts, tab) {
  if (tab === 'word') return readCount(counts, 'word', 'words', 'vocab');
  if (tab === 'sentence') return readCount(counts, 'sentence', 'sentences');
  if (tab === 'mistake') return readCount(counts, 'mistake', 'mistakes');
  if (tab === 'expression') return readCount(counts, 'expression', 'expressions');
  return readCount(counts, 'all', 'total');
}

function dedupe(items) {
  const seen = new Set();
  return items.filter(item => {
    if (item?.id == null || seen.has(item.id)) return false;
    seen.add(item.id);
    return true;
  });
}

function isWord(item) {
  return item?.entry_type === 'word';
}

export default function Notebook() {
  const [tab, setTab] = useState('all');
  const [qInput, setQInput] = useState('');
  const [q, setQ] = useState('');
  const [more, setMore] = useState([]);
  const [nextOffset, setNextOffset] = useState(null);
  const [moreTotal, setMoreTotal] = useState(null);
  const [exhausted, setExhausted] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [deduping, setDeduping] = useState(false);
  const toast = useToast();

  useEffect(() => {
    const timer = setTimeout(() => setQ(qInput.trim()), 300);
    return () => clearTimeout(timer);
  }, [qInput]);

  const listKey = queryFor(tab, q, 0);
  const { data, error, reload } = useQuery(listKey);

  useEffect(() => {
    setMore([]);
    setNextOffset(null);
    setMoreTotal(null);
    setExhausted(false);
  }, [listKey]);

  useEffect(() => {
    if (data && nextOffset === null) setNextOffset((data.items || []).length);
  }, [data, nextOffset]);

  const first = data?.items || [];
  const all = useMemo(() => dedupe([...first, ...more]), [first, more]);
  const total = moreTotal ?? data?.total ?? all.length;
  const counts = data?.counts;
  const errorTypes = data?.error_types || {};
  const hasMore = !exhausted && all.length < total;

  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;

  const patchFirst = fn => setQuery(listKey, d => (d ? { ...d, items: fn(d.items || []) } : d));
  const patchAll = (id, fn) => {
    patchFirst(items => items.map(i => (i.id === id ? fn(i) : i)));
    setMore(items => items.map(i => (i.id === id ? fn(i) : i)));
  };
  const resetAndReload = () => {
    setMore([]);
    setNextOffset(null);
    setMoreTotal(null);
    setExhausted(false);
    reload();
  };
  const dedupeItems = async () => {
    if (deduping) return;
    setDeduping(true);
    try {
      const result = await api('/api/items/dedupe', {});
      resetAndReload();
      invalidate('/api/review');
      toast(result.removed ? `已合并 ${result.removed} 条重复内容` : '没有发现可安全合并的重复内容');
    } catch (e) {
      toast(e.message, { tone: 'warn' });
    }
    setDeduping(false);
  };

  const remove = async item => {
    const wasFirst = first.some(i => i.id === item.id);
    patchFirst(items => items.filter(i => i.id !== item.id));
    setMore(items => items.filter(i => i.id !== item.id));
    try {
      await api('/api/items/' + item.id, { deleted: true });
      invalidate('/api/review', '/api/items');
      toast('已删除', {
        action: {
          label: '撤销', onClick: async () => {
            try {
              await api('/api/items/' + item.id, { deleted: false });
              if (wasFirst) patchFirst(items => [item, ...items].sort((a, b) => b.id - a.id));
              else setMore(items => [item, ...items].sort((a, b) => b.id - a.id));
              invalidate('/api/review', '/api/items');
              toast('已撤销删除');
            } catch (e) { toast(e.message, { tone: 'warn' }); resetAndReload(); }
          },
        },
      });
    } catch (e) { toast(e.message, { tone: 'warn' }); resetAndReload(); }
  };

  const star = async item => {
    const next = !item.saved;
    patchAll(item.id, i => ({ ...i, saved: next }));
    try {
      await api('/api/items/' + item.id, { saved: next });
      invalidate('/api/review', '/api/items');
      toast(next ? '已加入复习，明天见' : '已移出复习');
    } catch (e) { toast(e.message, { tone: 'warn' }); resetAndReload(); }
  };

  const resume = async item => {
    patchAll(item.id, i => ({ ...i, suspended: 0 }));
    try {
      const out = await api('/api/items/' + item.id, { saved: true });
      patchAll(item.id, () => out);
      invalidate('/api/review', '/api/items');
      toast('已恢复复习，明天回来');
    } catch (e) {
      patchAll(item.id, i => ({ ...i, suspended: 1 }));
      toast(e.message, { tone: 'warn' });
    }
  };

  const loadMore = async () => {
    if (loadingMore || !hasMore) return;
    setLoadingMore(true);
    const offset = nextOffset ?? all.length;
    try {
      const result = await api(queryFor(tab, q, offset));
      const page = result.items || [];
      setMore(items => dedupe([...items, ...page]));
      setMoreTotal(result.total ?? total);
      setNextOffset(offset + page.length);
      if (!page.length) setExhausted(true);
    } catch (e) {
      toast(e.message, { tone: 'warn' });
    }
    setLoadingMore(false);
  };

  const tabItems = TABS.map(t => {
    const n = countFor(counts, t.key);
    return [t.key, n == null ? t.label : `${t.label} ${n}`];
  });
  const emptyTitle = tab === 'word' ? '还没有生词' : tab === 'sentence' ? '还没有句子' : tab === 'mistake' ? '还没有错句' : tab === 'expression' ? '还没有表达' : '笔记本还是空的';
  const emptyHint = q
    ? '换个关键词试试。'
    : tab === 'word'
      ? '在对话里点单词查词，然后加入生词本。'
      : tab === 'sentence'
        ? '收藏的句子、错句和表达都会汇总在这里。'
        : tab === 'mistake'
          ? '对话里被纠正过的句子会自动出现在这里。'
        : tab === 'expression'
          ? '收藏对方的好句子，或复盘里推荐的表达会出现在这里。'
          : '完成一场对话后，错句、表达和收藏的生词都会汇总到这里。';

  return (
    <div className="page notebook-page" style={{ maxWidth: 920 }}>
      <PageHead title="笔记本" sub="生词和句子分开复习，错句与表达再细分归档。搜索和翻页都在服务端完成。">
        {data && <span className="muted small">{all.length} / {total} 条</span>}
      </PageHead>

      <div className="toolbar" data-tour="notebook">
        <Tabs variant="pill" label="类别" value={tab} onChange={setTab} items={tabItems} />
        <label className="search">
          <LuSearch aria-hidden="true" />
          <input value={qInput} onChange={e => setQInput(e.target.value)} placeholder="搜索生词、句子或释义" aria-label="搜索" />
        </label>
        <Button size="sm" variant="ghost" loading={deduping} onClick={dedupeItems}>合并重复</Button>
      </div>

      {!data ? <LoadingPanel label="正在读取笔记本…" minHeight={320} /> : all.length === 0 ? (
        <Empty title={q ? '没有匹配的内容' : emptyTitle}>{q ? '换个关键词试试。' : emptyHint}</Empty>
      ) : (
        <>
          <div className="notes">
            {all.map(i => (
                <div key={i.id} className={cx('note-row', isWord(i) && 'word-note')}>
                  <div className="turn">{shortDate(i.created_at)}</div>
                  <div className="note-main">
                    {isWord(i) ? (
                      <WordNote item={i} />
                    ) : (
                      <SentenceNote item={i} errorTypes={errorTypes} />
                    )}
                    <div className="meta">
                      {isWord(i) && <Tag tone="life">生词</Tag>}
                      {!isWord(i) && i.kind === 'mistake' && <Tag>{errorTypes[i.error_type] || i.error_type || '错句'}</Tag>}
                      {!isWord(i) && i.kind === 'expression' && <Tag tone="life">表达</Tag>}
                      {i.data?.source === 'grammar' && <Tag tone="work">语法练习</Tag>}
                      {i.suspended && <Tag tone="work">已暂停</Tag>}
                      {i.due && <span className="muted small">下次复习 {shortDate(i.due)}</span>}
                      {i.saved && !i.suspended && <span className="muted small">已加入复习</span>}
                    </div>
                  </div>
                  <div className="note-actions">
                    {i.suspended && <IconButton label="恢复复习" onClick={() => resume(i)}><LuRotateCcw /></IconButton>}
                    <IconButton label={i.saved ? '移出复习' : '加入复习'} active={i.saved}
                      className={cx('star', i.saved && 'on')} onClick={() => star(i)}><LuStar /></IconButton>
                    <IconButton label="删除" onClick={() => remove(i)}><LuTrash2 /></IconButton>
                  </div>
                </div>
            ))}
          </div>
          {hasMore && (
            <div className="notebook-more">
              <Button loading={loadingMore} onClick={loadMore}>加载更多</Button>
              <span className="muted small">{all.length} / {total}</span>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function WordNote({ item }) {
  const d = item.data || {};
  const headword = d.headword || d.word || d.en || '生词';
  return (
    <div className="notebook-word">
      <div className="word-head">
        <strong>{headword}</strong>
        {d.ipa && <span className="ipa">{d.ipa}</span>}
        {d.pos && <span className="tag">{d.pos}</span>}
      </div>
      {d.meaning_zh && <p className="word-meaning">{d.meaning_zh}</p>}
      {d.usage_zh && <p className="why">{d.usage_zh}</p>}
      {d.example && (
        <p className="word-example">
          <i>{d.example}</i>
          {d.example_zh && <span>{d.example_zh}</span>}
        </p>
      )}
      {d.context && <p className="word-context">原句：{d.context}</p>}
    </div>
  );
}

function SentenceNote({ item, errorTypes }) {
  const d = item.data || {};
  const corrected = d.corrected || d.en || '';
  const hasDiff = d.original && corrected && d.original.trim() !== corrected.trim();
  if (item.kind === 'mistake' || hasDiff) {
    return (
      <>
        {hasDiff
          ? <SayRow text={corrected}><Diff from={d.original} to={corrected} /></SayRow>
          : <><p className="muted small">{d.practice?.prompt_zh}</p><SayRow text={corrected}><div className="upgrade-to">{corrected}</div></SayRow></>}
        {(d.explanation_zh || d.note_zh) && <p className="why">{d.explanation_zh || d.note_zh}</p>}
        {d.original && !hasDiff && d.original !== corrected && <p className="why muted">原句：{d.original}</p>}
        {d.type && <span className="sr-only">{errorTypes[d.type] || d.type}</span>}
      </>
    );
  }
  return (
    <>
      {d.original && <div className="upgrade-from">{d.original}</div>}
      <SayRow text={corrected}><div className="upgrade-to">{corrected}</div></SayRow>
      {(d.zh || d.usage_zh || d.explanation_zh) && (
        <p className="why">{[d.zh, d.usage_zh, d.explanation_zh].filter(Boolean).join('。')}</p>
      )}
      {d.example && <p className="why muted"><i>{d.example}</i></p>}
    </>
  );
}
