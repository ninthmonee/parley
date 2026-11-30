import { useEffect, useRef, useState } from 'react';
import { LuMic, LuRotateCcw, LuSquare, LuVolume2, LuRepeat2 } from 'react-icons/lu';
import { api } from './lib/api.js';
import { Voice, clean, shadowScore, useSpeaking } from './lib/voice.js';
import { Anchored, Button, IconButton, Popover, Spinner } from './ui.jsx';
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

function Lookup({ word, anchor, context, onClose }) {
  const [data, setData] = useState(lookupCache.get(word + context) || null);
  const [error, setError] = useState(null);
  useEffect(() => {
    if (data) return;
    let live = true;
    api('/api/lookup', { text: word, context }).then(d => { lookupCache.set(word + context, d); live && setData(d); }).catch(e => live && setError(e));
    return () => { live = false; };
  }, [word, context]); // eslint-disable-line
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
        </>
      )}
    </Anchored>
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
