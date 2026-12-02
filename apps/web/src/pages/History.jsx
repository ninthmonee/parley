import { useState } from 'react';
import { useQuery } from '../lib/api.js';
import { Avatar, CatTag, Empty, ErrorBox, LinkButton, LoadingPanel, PageHead, Tabs, Tag } from '@parley/ui';
import { DIFF, fmtMoney, fmtTokens, shortDate } from '../lib/util.jsx';

const FILTERS = [['all', '全部'], ['daily', '每日场景'], ['series', '连续剧'], ['active', '未完成']];

export default function History() {
  const { data, error, reload } = useQuery('/api/history');
  const { data: stats } = useQuery('/api/stats');
  const [f, setF] = useState(0);
  if (error) return <div className="page"><ErrorBox error={error} onRetry={reload} /></div>;
  const speechByConversation = new Map(
    (stats?.speech_by_conversation || []).map(s => [s.conversation_id, s]),
  );
  const key = FILTERS[f][0];
  const list = (data?.conversations || []).filter(c => key === 'all' || (key === 'series' ? c.episode : key === 'daily' ? !c.episode : c.status === 'active'));
  return (
    <div className="page" style={{ maxWidth: 920 }}>
      <PageHead title="记录" sub="所有排练过的对话。没结束的可以继续，结束的可以回看复盘。" />
      <Tabs className="mb" label="筛选" value={f} onChange={setF} items={FILTERS.map(([, l], i) => [i, l])} />
      <div className="history-body">
      {!data ? <LoadingPanel label="正在读取练习记录…" minHeight={420} /> : list.length === 0 ? <Empty title="这里还没有记录" action={<LinkButton variant="primary" href="#today">开始一场对话</LinkButton>} /> : (
        <div className="history-list">
          {list.map(c => (
            <a key={c.id} className="history-row" href={`#${c.status === 'done' ? 'debrief' : 'scene'}/${c.id}`}>
              <div className="h-date">{shortDate(c.day)}</div>
              <div>
                <div className="h-title">{c.partner?.name && <Avatar name={c.partner.name} size={24} />}{c.title}</div>
                <div className="h-sub">
                  <CatTag c={c.category} />
                  {c.episode && <span>《{c.episode.series_title_zh}》第 {c.episode.no} 集</span>}
                  <span>{c.title_zh}</span><span>{c.turns} 句</span>
                  {c.tokens > 0 && <span>{fmtTokens(c.tokens)} token · {fmtMoney(c.cost, c.unpriced === 0)}</span>}
                  {speechByConversation.get(c.id)?.samples > 0 && (
                    <span>
                      口语 {speechByConversation.get(c.id).avg_wpm} WPM · 停顿 {speechByConversation.get(c.id).avg_pauses} · 填充 {speechByConversation.get(c.id).avg_fillers}
                    </span>
                  )}
                  {c.difficulty && <span>{DIFF[c.difficulty]}</span>}
                  {c.status === 'active' && <Tag tone="work">未完成</Tag>}
                </div>
              </div>
              {c.scores ? (
                <div className="mini-scores">
                  <div><b>{c.scores.task}</b>任务</div><div><b>{c.scores.grammar}</b>语法</div><div><b>{c.scores.naturalness}</b>地道</div><div><b>{c.scores.tone}</b>语气</div>
                </div>
              ) : <div />}
            </a>
          ))}
        </div>
      )}
      </div>
    </div>
  );
}
