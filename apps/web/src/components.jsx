import { useEffect, useRef, useState } from 'react';
import { LuBookmarkCheck, LuBookmarkPlus, LuMic, LuRotateCcw, LuSquare, LuVolume2, LuRepeat2 } from 'react-icons/lu';
import { api, invalidate } from './lib/api.js';
import { Voice, clean, shadowScore, useSpeaking } from './lib/voice.js';
import { Anchored, Button, IconButton, Popover, Spinner, useToast } from '@parley/ui';
import { cx } from './lib/util.jsx';

export function SpeakButton({ text, conv, label = '朗读' }) {
  const speaking = useSpeaking();
  const on = speaking && speaking === text;
  return (
    <IconButton label={on ? '停止' : label} active={on || undefined}
      onClick={e => { e.stopPropagation(); on ? Voice.stop() : Voice.speak(text, { conv }); }}>
      {on ? <LuSquare /> : <LuVolume2 />}
    </IconButton>
  );
}

/* Listen, then repeat; compares what you said with the sentence word by word. */
export function ShadowButton({ text, conv }) {
  if (!Voice.Rec) return null;
  return (
    <Popover title="跟读" className="shadow-panel" placement="bottom-end"
      trigger={p => <IconButton {...p} label="跟读"><LuRepeat2 /></IconButton>}>
      {({ close }) => <ShadowFlow text={text} conv={conv} close={close} />}
    </Popover>
  );
}

function ShadowFlow({ text, conv, close }) {
  const [phase, setPhase] = useState('listen'); // listen | speak | result | silent
  const [heard, setHeard] = useState('');
  const recRef = useRef(null);
  const start = () => {
    setPhase('listen'); setHeard('');
    Voice.speak(text, { conv }, record);
  };
  const record = () => {
    setPhase('speak');
    const rec = recRef.current = new Voice.Rec();
    rec.lang = 'en-US'; rec.interimResults = true; rec.continuous = false;
    let got = '';
    rec.onresult = e => { got = [...e.results].map(r => r[0].transcript).join(' '); setHeard(got); };
    rec.onend = () => { recRef.current = null; setPhase(got ? 'result' : 'silent'); };
    rec.start();
  };
  useEffect(() => { start(); return () => { Voice.stop(); recRef.current && recRef.current.abort(); }; }, []); // eslint-disable-line
  const r = phase === 'result' ? shadowScore(text, heard) : null;
  return (
    <div className="shadow-flow">
      <p className="shadow-target">
        {r ? r.tokens.map((t, i) => <span key={i} className={t.hit === undefined ? '' : t.hit ? 'w-hit' : 'w-miss'}>{t.text}</span>) : clean(text)}
      </p>
      {phase === 'listen' && <p className="shadow-state"><Spinner /> 先听一遍</p>}
      {phase === 'speak' && <p className="shadow-state"><span className="rec-dot" /> 现在跟着说{heard && <>：<i>{heard}</i></>}</p>}
      {phase === 'silent' && <p className="shadow-state">没听到声音。检查麦克风权限后再试一次。</p>}
      {r && (
        <>
          <p className="shadow-result"><strong>{r.pct}%</strong>{r.pct >= 90 ? '几乎一模一样' : r.pct >= 70 ? '不错，红色的词再练练' : '再听一遍，注意红色的词'}</p>
          <p className="muted small">识别到：{heard}</p>
        </>
      )}
      <div className="row gap-sm">
        <Button size="sm" icon={<LuVolume2 />} onClick={start} disabled={phase === 'listen'}>再听一遍</Button>
        <Button size="sm" icon={<LuMic />} onClick={record} disabled={phase === 'listen' || phase === 'speak'}>再说一次</Button>
        <Button size="sm" variant="ghost" onClick={close}>收起</Button>
      </div>
    </div>
  );
}

/* Text where every English word can be clicked to see its meaning in context. */
export function WordText({ text, className }) {
  const [open, setOpen] = useState(null); // { word, el }
  const parts = String(text).split(/([A-Za-z][A-Za-z'’-]*)/);
  return (
    <span className={cx('wordtext', className)}>
      {parts.map((p, i) => (i % 2 === 1
        ? <span key={i} className={cx('w', open?.i === i && 'w-open')} role="button" tabIndex={-1}
            onClick={e => { e.stopPropagation(); setOpen(open?.i === i ? null : { word: p, el: e.currentTarget, i }); }}>{p}</span>
        : <span key={i}>{p}</span>))}
      {open && <Lookup word={open.word} anchor={open.el} context={text} onClose={() => setOpen(null)} />}
    </span>
  );
}

const lookupCache = new Map();
const savedWords = new Set();
const savedSentences = new Set();

function Lookup({ word, anchor, context, onClose }) {
  const [data, setData] = useState(lookupCache.get(word + context) || null);
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(savedWords.has(word));
  const toast = useToast();
  useEffect(() => {
    if (data) return;
    let live = true;
    api('/api/lookup', { text: word, context }).then(d => { lookupCache.set(word + context, d); live && setData(d); }).catch(e => live && setError(e));
    return () => { live = false; };
  }, [word, context]); // eslint-disable-line
  const addWord = async () => {
    if (!data || saving || saved) return;
    setSaving(true);
    try {
      await api('/api/items', {
        entry_type: 'word',
        saved: true,
        data: {
          headword: data.headword || word,
          ipa: data.ipa || '',
          pos: data.pos || '',
          meaning_zh: data.meaning_zh || '',
          usage_zh: data.usage_zh || '',
          example: data.example || '',
          example_zh: data.example_zh || '',
          context: context || '',
        },
      });
      savedWords.add(word);
      setSaved(true);
      invalidate('/api/items', '/api/review');
      toast('已加入生词本');
    } catch (e) {
      toast(e.message, { tone: 'warn' });
    }
    setSaving(false);
  };
  return (
    <Anchored anchor={anchor} open onClose={onClose} title={word} className="lookup">
      <div className="lookup-head">
        <strong>{data?.headword || word}</strong>
        {data?.ipa && <span className="ipa">{data.ipa}</span>}
        {data?.pos && <span className="tag">{data.pos}</span>}
        <SpeakButton text={data?.headword || word} />
      </div>
      {!data && !error && <p className="muted"><Spinner /> 结合这句话查询中…</p>}
      {error && <p className="error-text">{error.message}</p>}
      {data && (
        <>
          <p className="lookup-meaning">{data.meaning_zh}</p>
          {data.usage_zh && <p className="muted small">{data.usage_zh}</p>}
          {data.example && <p className="lookup-ex"><i>{data.example}</i><br /><span className="muted small">{data.example_zh}</span></p>}
          <div className="lookup-actions">
            <Button size="sm" loading={saving} disabled={saved} icon={saved ? <LuBookmarkCheck /> : <LuBookmarkPlus />} onClick={addWord}>
              {saved ? '已在生词本' : '加入生词本'}
            </Button>
          </div>
        </>
      )}
    </Anchored>
  );
}

/* Save a sentence from the conversation into the notebook. When the live check
   found a correction, keep both the learner's line and the improved wording. */
export function BookmarkButton({ text, feedback, conversationId, kind = 'expression', className }) {
  const toast = useToast();
  const cacheKey = `${conversationId || ''}:${String(text || '').trim()}`;
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(savedSentences.has(cacheKey));
  const save = async () => {
    const original = String(text || '').trim();
    if (!original || saving || saved) return;
    setSaving(true);
    let entryKind = kind;
    const data = { en: original };
    if (feedback && !feedback.pending) {
      const corrected = String(feedback.corrected || (feedback.ok ? feedback.natural : '') || '').trim();
      if (corrected && corrected !== original) {
        entryKind = feedback.ok ? 'expression' : 'mistake';
        Object.assign(data, {
          original,
          corrected,
          en: corrected,
          explanation_zh: feedback.note_zh || feedback.explanation_zh || '',
        });
      } else if (!feedback.ok) {
        entryKind = 'mistake';
        Object.assign(data, {
          original,
          corrected: feedback.corrected || original,
          explanation_zh: feedback.note_zh || feedback.explanation_zh || '',
        });
      }
    }
    try {
      await api('/api/items', {
        entry_type: 'sentence',
        kind: entryKind,
        conversation_id: conversationId,
        data,
        saved: true,
      });
      savedSentences.add(cacheKey);
      setSaved(true);
      invalidate('/api/items', '/api/review');
      toast(entryKind === 'mistake' ? '已收藏这句，连纠正一起放进笔记本' : '已收藏到笔记本');
    } catch (e) {
      toast(e.message, { tone: 'warn' });
    }
    setSaving(false);
  };
  return (
    <IconButton label={saved ? '已收藏' : '收藏到笔记本'} className={cx('bookmark-btn', saved && 'on', className)}
      active={saved || undefined} disabled={saving} onClick={e => { e.stopPropagation(); save(); }}>
      {saved ? <LuBookmarkCheck /> : <LuBookmarkPlus />}
    </IconButton>
  );
}

export function SayRow({ text, conv, children, shadow = true }) {
  return (
    <div className="said-row">
      {children}
      <span className="row-actions">
        <SpeakButton text={text} conv={conv} />
        {shadow && <ShadowButton text={text} conv={conv} />}
      </span>
    </div>
  );
}

export function RetryIcon() { return <LuRotateCcw />; }
