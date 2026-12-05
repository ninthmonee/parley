import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { AnimatePresence, motion, useSpring, useTransform } from 'motion/react';
import {
  LuArrowLeft, LuArrowUp, LuAudioLines, LuEye, LuEyeOff, LuFlag, LuHand, LuKeyboard, LuLanguages, LuLightbulb, LuMic, LuPencil,
  LuVolume2, LuVolumeX, LuX,
} from 'react-icons/lu';
import { api, invalidate, setQuery, streamSay, useQuery } from '../lib/api.js';
import { useSettings } from '../lib/settings.js';
import {
  blobToBase64, Voice, clean, sentenceFeeder, speechLevels, useBargeIn, useDictation, useMicLevel, useSpeaking,
  useServerDictation, useVoiceRecorder,
} from '../lib/voice.js';
import {
  Avatar, Button, CatTag, Confirm, ErrorBox, IconButton, Kbd, LinkButton, Sheet, Skeleton, Spinner, Steps, Tag, celebrate, useToast,
} from '@parley/ui';
import { BookmarkButton, ShadowButton, SpeakButton, WordText } from '../components.jsx';
import { DIFF, Diff, cx, go, useMedia, useMobile } from '../lib/util.jsx';
import { useMediaSrc } from '../local/media.js';

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);
const MOD = isMac ? '⌘' : 'Ctrl';
const rise = { initial: { opacity: 0, y: 12 }, animate: { opacity: 1, y: 0 }, transition: { type: 'spring', stiffness: 260, damping: 28 } };
const ASR_SETUP_ERRORS = new Set(['network', 'service-not-allowed', 'language-not-supported', 'recognizer-failed']);

export default function Scene({ id }) {
  const { data, error, reload } = useQuery(`/api/conversations/${id}`);
  if (error) return <div className="stage-page"><div className="stage-center"><ErrorBox error={error} onRetry={reload} /></div></div>;
  if (!data) return <div className="stage-page"><div className="stage-center"><Skeleton lines={5} className="on-dark" /></div></div>;
  return <Conversation key={data.id} initial={data} />;
}

function Conversation({ initial }) {
  const { settings, save } = useSettings();
  const toast = useToast();
  const mobile = useMobile();
  const wide = useMedia('(min-width: 1180px)');
  const [conv, setConv] = useState(initial);
  const [ended, setEnded] = useState(false);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [live, setLive] = useState(null); // streaming partner text
  const [hint, setHint] = useState(null); // {loading} | {tip_zh, options} | {error}
  const [revealed, setRevealed] = useState(() => new Set());
  const [finishing, setFinishing] = useState(false);
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [briefSheet, setBriefSheet] = useState(false);
  // Speech recognition: the service set in Settings when configured, else the browser's own.
  const serverAsr = !!settings.asr_ready;
  const canTalk = serverAsr || !!Voice.Rec;
  const [mode, setMode] = useState(() => (canTalk ? 'voice' : 'type'));
  const field = useRef(null);
  const scroller = useRef(null);
  const textRef = useRef('');
  textRef.current = text;
  const afterStop = useRef(null); // 'send' | 'cancel' | 'edit'
  const sc = conv.scenario, p = sc.partner;
  const active = conv.status === 'active';
  const userTurns = conv.messages.filter(m => m.role === 'user').length;
  const briefPinned = wide && settings.brief_open !== false;
  const speaking = useSpeaking();
  const partnerSpeaking = !!speaking && (
    conv.messages.some(m => m.role === 'partner' && (m.content === speaking || m.content.includes(speaking)))
    || live !== null
  );

  const dictError = useRef('');
  const onDictated = (value, err, code) => {
    if (err) {
      dictError.current = err;
      if (ASR_SETUP_ERRORS.has(code)) {
        setMode('type');
        setTimeout(() => field.current?.focus(), 30);
        return toast(err, {
          tone: 'warn',
          duration: 8000,
          action: { label: '语音设置', onClick: () => go('#settings/voice') },
        });
      }
      return toast(err, { tone: 'warn' });
    }
    dictError.current = '';
    setText(value);
  };
  const browserDict = useDictation(onDictated);
  const recorder = useVoiceRecorder();
  const serverDict = useServerDictation(recorder, onDictated, api);
  const dict = serverAsr ? serverDict : browserDict;
  const pendingAudio = useRef(null);
  const recordingRef = useRef(false);
  const sendingRef = useRef(false);

  useEffect(() => {
    Voice.fast = !!conv.listening;
    if (active && conv.messages.length === 1 && settings.tts_auto) Voice.speak(conv.messages[0].content, { conv: conv.id });
    return () => Voice.stop();
  }, []); // eslint-disable-line

  // Stop listening to a reply that is still streaming when the page is left.
  const streamCtl = useRef(null);
  useEffect(() => () => streamCtl.current?.abort(), []);

  const scrollEnd = useCallback((smooth = true) => requestAnimationFrame(() => {
    const el = scroller.current;
    el && el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' });
  }), []);
  useLayoutEffect(() => { scrollEnd(false); }, []); // eslint-disable-line
  useEffect(() => { if (live) scrollEnd(); }, [live, scrollEnd]);

  useLayoutEffect(() => {
    const el = field.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 180) + 'px';
  }, [text, mode]);

  const uploadSpeech = async (mid, clip, transcript) => {
    if (!clip?.blob || !mid) return;
    try {
      const audio_base64 = await blobToBase64(clip.blob);
      const speech = await api(`/api/messages/${mid}/speech`, {
        audio_base64,
        mime: clip.mime,
        duration_ms: clip.duration_ms,
        transcript,
        pauses: clip.pauses,
      });
      setConv(c => ({
        ...c,
        messages: c.messages.map(m => (m.id === mid ? { ...m, speech } : m)),
      }));
    } catch { /* audio is optional; the text turn is already saved */ }
  };

  const send = async (raw = text, { stopDictation = true } = {}) => {
    const value = String(raw || '').trim();
    if (!value || busy || sendingRef.current) return;
    sendingRef.current = true;
    const audioPromise = pendingAudio.current;
    pendingAudio.current = null;
    if (stopDictation) dict.stop();
    Voice.stop();
    const clip = audioPromise ? await Promise.race([
      audioPromise.catch(() => null),
      new Promise(resolve => setTimeout(() => resolve(null), 1500)),
    ]) : null;
    setBusy(true); setText(''); setHint(null);
    const userMsg = { id: 0, role: 'user', content: value, feedback: settings.live_check ? { pending: true } : null };
    setConv(c => ({ ...c, messages: [...c.messages, userMsg] }));
    setLive('');
    scrollEnd();
    const feeder = settings.tts_auto ? sentenceFeeder({ conv: conv.id }) : null;
    let userId = 0;
    const ctl = new AbortController();
    streamCtl.current = ctl;
    try {
      await streamSay(conv.id, value, ev => {
        if (ev.type === 'user') {
          userId = ev.id;
          setConv(c => ({ ...c, messages: c.messages.map(m => (m === userMsg ? { ...m, id: ev.id } : m)) }));
        } else if (ev.type === 'delta') {
          setLive(ev.text); feeder?.feed(ev.text, false);
        } else if (ev.type === 'done') {
          feeder?.feed(ev.text, true);
          setLive(null);
          setConv(c => ({ ...c, messages: [...c.messages, { id: ev.id, role: 'partner', content: ev.text }] }));
          if (clip?.blob && userId) uploadSpeech(userId, clip, value);
          // Check the line only once the turn is saved: a failed reply removes the line on the server.
          if (settings.live_check && userId) checkLine(userId, value);
          if (ev.ended) {
            setEnded(true);
            celebrate({ kicker: '这一场聊完了', title: '对话自然收尾', sub: '结束并复盘，看看目标达成了没有。' });
          }
        }
      }, ctl.signal);
    } catch (err) {
      if (ctl.signal.aborted) { sendingRef.current = false; return; } // the page was left; nothing to update
      toast(err.message, { tone: 'warn' });
      setLive(null);
      setConv(c => ({ ...c, messages: c.messages.filter(m => m !== userMsg && (!userId || m.id !== userId)) }));
      setText(value);
      setMode('type');
      setTimeout(() => field.current?.focus(), 30);
    }
    setBusy(false);
    sendingRef.current = false;
    scrollEnd();
    if (mode === 'type') field.current?.focus();
  };

  // When dictation stops, act on what the user asked for (send / discard / edit).
  useEffect(() => {
    if (dict.listening || !afterStop.current) return;
    const what = afterStop.current;
    afterStop.current = null;
    if (what === 'send') {
      const value = textRef.current.trim();
      if (value) send(value, { stopDictation: false });
      else if (!dictError.current) toast('没听清，请再说一次，或点键盘输入。', { tone: 'warn' });
      dictError.current = '';
    }
    else if (what === 'cancel') setText('');
    else if (what === 'edit') { setMode('type'); setTimeout(() => field.current?.focus(), 30); }
    else if (what.use) { setText(what.use); setMode('type'); setTimeout(() => field.current?.focus(), 30); }
  }, [dict.listening]); // eslint-disable-line

  useEffect(() => {
    if (!dict.listening && recorder.recording) recorder.stop();
  }, [dict.listening, recorder.recording, recorder.stop]);

  useEffect(() => {
    if (!serverAsr || !recorder.error) return;
    toast(recorder.error, { tone: 'warn' });
    if (dict.listening) dict.stop({ discard: true });
  }, [recorder.error]); // eslint-disable-line react-hooks/exhaustive-deps

  // Take a suggested line into the text box (if dictation is running, wait for it to stop first).
  const useHint = en => {
    setHint(null);
    if (dict.listening) { afterStop.current = { use: en }; dict.stop(); return; }
    setText(en); setMode('type'); setTimeout(() => field.current?.focus(), 30);
  };
  const startTalking = () => {
    dictError.current = '';
    pendingAudio.current = null;
    recordingRef.current = serverAsr || Voice.recordWhileDictating;
    if (recordingRef.current) recorder.start();
    dict.toggle(''); // an open hint stays visible while you speak
  };
  const stopTalking = what => {
    const captured = textRef.current;
    const sendCaptured = what === 'send' && !serverAsr && !!captured.trim();
    const clip = recordingRef.current ? recorder.stop() : (!serverAsr && Voice.takeNativeClip ? Voice.takeNativeClip() : null);
    recordingRef.current = false;
    pendingAudio.current = what === 'send' ? clip : null;
    afterStop.current = what;
    dict.stop({ discard: what === 'cancel' || sendCaptured || (what === 'edit' && dict.transcribing) });
    // On the phone the system recogniser can swallow its final "stopped" event.
    // If we already have words, send them now instead of waiting for that event.
    if (sendCaptured) {
      afterStop.current = null;
      send(captured, { stopDictation: false });
    }
  };
  const switchToText = () => {
    if (dict.listening) {
      afterStop.current = null;
      dict.stop({ discard: true });
      if (recordingRef.current) recorder.stop();
      recordingRef.current = false;
      pendingAudio.current = null;
    }
    setMode('type');
    setTimeout(() => field.current?.focus(), 30);
  };
  useEffect(() => {
    let pauseTimer;
    const discardOnLeave = () => {
      if (!dict.listening || dict.starting || recorder.starting) return;
      afterStop.current = null;
      dict.stop({ discard: true });
      if (recordingRef.current) recorder.stop();
      recordingRef.current = false;
      pendingAudio.current = null;
    };
    const onPause = () => {
      clearTimeout(pauseTimer);
      pauseTimer = setTimeout(() => {
        if (document.visibilityState === 'hidden') discardOnLeave();
      }, 80);
    };
    const onHidden = () => {
      if (document.visibilityState === 'hidden') discardOnLeave();
    };
    window.addEventListener('parley:pause', onPause);
    document.addEventListener('visibilitychange', onHidden);
    return () => {
      clearTimeout(pauseTimer);
      window.removeEventListener('parley:pause', onPause);
      document.removeEventListener('visibilitychange', onHidden);
    };
  }, [dict.listening, dict.starting, recorder.starting]); // eslint-disable-line react-hooks/exhaustive-deps
  const interrupt = () => {
    Voice.stop();
    if (mode === 'voice' && !dict.listening) startTalking();
  };
  useBargeIn(
    active && mode === 'voice' && partnerSpeaking && !dict.listening && settings.barge_in !== false,
    interrupt,
  );

  const checkLine = async (mid, content) => {
    let fb = null;
    try { fb = await api(`/api/messages/${mid}/check`, {}); } catch { /* checking is optional */ }
    setConv(c => ({ ...c, messages: c.messages.map(m => (m.id === mid && m.content === content ? { ...m, feedback: fb } : m)) }));
  };

  const askHint = async () => {
    setHint({ loading: true });
    try { setHint(await api(`/api/conversations/${conv.id}/hint`, { draft: text })); }
    catch (err) { setHint({ error: err.message }); }
  };

  const finish = async () => {
    Voice.stop(); dict.stop();
    setFinishing(true);
    try {
      const out = await api(`/api/conversations/${conv.id}/finish`, {});
      setQuery(`/api/conversations/${conv.id}`, out);
      invalidate('/api/today', '/api/history', '/api/review', '/api/stats', '/api/series');
      go('#debrief/' + conv.id);
    } catch (err) { toast(err.message, { tone: 'warn' }); setFinishing(false); }
  };
  const requestFinish = () => {
    if (userTurns === 0) return toast('至少说一句再结束，复盘才有内容。');
    if (userTurns < 3 && !ended) setConfirmEnd(true); else finish();
  };

  useEffect(() => {
    const on = e => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === 'm' && active) {
        e.preventDefault();
        if (mode === 'voice') (dict.listening ? stopTalking('send') : startTalking());
        else dict.toggle(text);
      }
      if (mod && e.key.toLowerCase() === 'j' && active) { e.preventDefault(); askHint(); }
      if (e.key === 'Escape' && hint) setHint(null);
    };
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  });

  if (finishing) {
    return (
      <div className="stage-page">
        <div className="stage-center">
          <Steps title="正在逐句复盘" hint="通常需要半分钟到一分钟。" steps={['读完整场对话', '检查每一句的语法', '评估目标是否达成', '挑出更地道的说法和值得学的表达']} />
        </div>
      </div>
    );
  }

  const status = dict.listening ? 'listening' : partnerSpeaking ? 'speaking' : busy ? 'thinking' : ended || !active ? 'done' : 'yours';
  const statusText = {
    listening: dict.transcribing ? '正在识别你说的话' : '在听你说',
    speaking: `${p.name} 正在说`, thinking: `${p.name} 在想怎么回`, done: '对话已结束', yours: '轮到你了',
  }[status];
  const lastPartner = [...conv.messages].reverse().find(m => m.role === 'partner')?.id;

  return (
    <div className={cx('stage-page', briefPinned && 'with-brief')}>
      <header className="stage-top">
        <div className="row gap-xs">
          <a className="icon-btn" href={sc.series_id ? `#series/${sc.series_id}` : '#today'} aria-label="返回" data-tip="返回"><LuArrowLeft /></a>
          <div className="stage-title">
            <span>{sc.title_zh}</span>
            <small>{sc.title}</small>
          </div>
        </div>
        <div className="row gap-xs">
          {active && partnerSpeaking && (
            wide
              ? <Button size="sm" variant="stage" icon={<LuVolumeX />} onClick={interrupt}>打断并说</Button>
              : <IconButton label="打断并说" onClick={interrupt}><LuHand /></IconButton>
          )}
          <IconButton label={settings.listen_first ? '显示对方的文字' : '只听不看'} active={settings.listen_first}
            onClick={() => save({ listen_first: !settings.listen_first })}>{settings.listen_first ? <LuEyeOff /> : <LuEye />}</IconButton>
          <IconButton label={settings.tts_auto ? '关闭自动朗读' : '自动朗读对方的话'} active={settings.tts_auto}
            onClick={() => { if (settings.tts_auto) Voice.stop(); save({ tts_auto: !settings.tts_auto }); }}>{settings.tts_auto ? <LuVolume2 /> : <LuVolumeX />}</IconButton>
          {wide
            ? <IconButton label={briefPinned ? '收起任务卡' : '展开任务卡'} active={briefPinned} onClick={() => save({ brief_open: !briefPinned })}><LuFlag /></IconButton>
            : <IconButton label="任务卡" onClick={() => setBriefSheet(true)}><LuFlag /></IconButton>}
          {active ? <Button size="sm" variant="stage" onClick={requestFinish} disabled={busy}>结束并复盘</Button>
            : <LinkButton size="sm" variant="primary" href={'#debrief/' + conv.id}>查看复盘</LinkButton>}
        </div>
      </header>

      <div className="stage-body">
        <AnimatePresence initial={false}>
          {briefPinned && (
            <motion.aside className="stage-brief" initial={{ opacity: 0, x: -24 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -24 }}
              transition={{ type: 'spring', stiffness: 320, damping: 34 }}>
              <Brief sc={sc} />
            </motion.aside>
          )}
        </AnimatePresence>

        <section className="stage-main">
          <Presence partner={p} status={status} statusText={statusText} size={mobile ? 76 : 108} conv={conv} />

          <div className="transcript" ref={scroller}>
            <div className="transcript-inner">
              {conv.messages.map(m => (m.role === 'partner'
                ? <PartnerLine key={m.id} m={m} conv={conv} latest={m.id === lastPartner && live === null}
                    veiled={settings.listen_first && active && !revealed.has(m.id)}
                    onReveal={() => setRevealed(s => new Set(s).add(m.id))} />
                : <UserLine key={m.id || 'pending'} m={m} conv={conv} />))}
              {live !== null && (
                <motion.div className="line partner latest" {...rise}>
                  <div className={cx('said', 'typing', settings.listen_first && 'veiled')}>{clean(live) || <span className="dots-typing"><i /><i /><i /></span>}</div>
                </motion.div>
              )}
              {ended && active && (
                <motion.div className="ended" {...rise}>
                  <span>对话自然结束了。看看这一场表现得怎么样？</span>
                  <Button variant="primary" size="sm" onClick={finish}>结束并复盘</Button>
                </motion.div>
              )}
            </div>
          </div>

          {active && (
            <div className="dock">
              <AnimatePresence>
                {hint && <HintPanel key="hint" hint={hint} onClose={() => setHint(null)} onRetry={askHint}
                  onUse={useHint} />}
              </AnimatePresence>

              {mode === 'voice' ? (
                <VoiceDock listening={dict.listening} transcribing={!!dict.transcribing} text={text} interim={dict.interim} busy={busy} name={p.name} hintOpen={!!hint}
                  onStart={startTalking} onSend={() => stopTalking('send')} onCancel={() => stopTalking('cancel')} onEdit={() => stopTalking('edit')}
                  onHint={() => (hint ? setHint(null) : askHint())} onKeyboard={switchToText} />
              ) : (
                <motion.div {...rise}>
                  <form className={cx('composer-box', dict.listening && 'listening')} onSubmit={e => { e.preventDefault(); send(); }}>
                    <textarea ref={field} rows={1} value={text} aria-label="你的回复"
                      placeholder={dict.listening ? '正在听…说完再点一次麦克风' : `用英文回复 ${p.name}…`}
                      onChange={e => setText(e.target.value)}
                      onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }} />
                    <div className="composer-tools">
                      {canTalk && <IconButton label="回到语音" onClick={() => { dict.stop(); setMode('voice'); }}><LuAudioLines /></IconButton>}
                      <IconButton label={`提示（${MOD} J）`} onClick={askHint}><LuLightbulb /></IconButton>
                      {dict.supported && <IconButton label={`语音输入（${MOD} M）`} className={cx('mic', dict.listening && 'listening')} onClick={() => dict.toggle(text)}><LuMic /></IconButton>}
                      <button type="submit" className="send" disabled={!text.trim() || busy} aria-label="发送">{busy ? <Spinner /> : <LuArrowUp />}</button>
                    </div>
                  </form>
                  {!mobile && (
                    <div className="composer-hint">
                      <span><Kbd>Enter</Kbd> 发送 <Kbd>Shift Enter</Kbd> 换行 <Kbd>{MOD} J</Kbd> 提示。不会说时，先打中文再点灯泡。</span>
                      <span>{settings.live_check ? '即时纠错已开启' : '即时纠错已关闭'}</span>
                    </div>
                  )}
                </motion.div>
              )}
            </div>
          )}
        </section>
      </div>

      <Sheet open={briefSheet} onClose={() => setBriefSheet(false)} title="任务卡" direction={mobile ? 'bottom' : 'right'} className="brief-sheet">
        <Brief sc={sc} />
      </Sheet>
      <Confirm open={confirmEnd} onClose={() => setConfirmEnd(false)} onConfirm={finish} title="现在就结束吗？" confirmLabel="结束并复盘">
        <p>你才说了 {userTurns} 句，目标可能还没达成，复盘能分析的内容也比较少。多聊几轮效果更好。</p>
      </Confirm>
    </div>
  );
}

/* The partner, center stage: portrait with a live waveform ring while they talk. */
function Presence({ partner, status, statusText, size, conv }) {
  return (
    <div className={cx('presence', status)}>
      <div className="portrait" style={{ '--s': size + 'px' }}>
        <Waveform active={status === 'speaking'} size={size} />
        <motion.div animate={status === 'speaking' ? { scale: [1, 1.035, 1] } : { scale: 1 }}
          transition={status === 'speaking' ? { repeat: Infinity, duration: 1.6, ease: 'easeInOut' } : { duration: 0.3 }}>
          <Avatar name={partner.name} size={size} />
        </motion.div>
      </div>
      <div className="presence-meta">
        <h1>{partner.name}</h1>
        <p>{partner.role}</p>
        <div className="row gap-xs center wrap">
          <Tag tone={`diff-${conv.difficulty || 2}`}>{DIFF[conv.difficulty || 2]}</Tag>
          {conv.listening ? <Tag tone="life" data-tip="对方语速更快、俚语更多，偶尔会打断你">听力挑战</Tag> : null}
        </div>
        <AnimatePresence mode="wait">
          <motion.p key={status} className="presence-status" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }}>
            <span className="status-dot" />{statusText}
          </motion.p>
        </AnimatePresence>
      </div>
    </div>
  );
}

/* Radial bars around the portrait, driven by the speech analyser (or a synthetic envelope). */
function Waveform({ active, size }) {
  const canvas = useRef(null);
  const activeRef = useRef(active);
  activeRef.current = active;
  useEffect(() => {
    const el = canvas.current;
    const g = el.getContext('2d');
    const dpr = window.devicePixelRatio || 1;
    const S = size + 96;
    el.width = S * dpr; el.height = S * dpr;
    el.style.width = el.style.height = S + 'px';
    g.scale(dpr, dpr);
    const color = getComputedStyle(el).getPropertyValue('--wave').trim() || '#e8b46a';
    const N = 64, levels = new Float32Array(N), shown = new Float32Array(N);
    let raf;
    const draw = t => {
      speechLevels(levels, t);
      g.clearRect(0, 0, S, S);
      const c = S / 2, r0 = size / 2 + 10;
      g.strokeStyle = color;
      g.lineCap = 'round';
      for (let i = 0; i < N; i++) {
        const target = activeRef.current ? levels[i] : 0.04 + 0.03 * Math.sin(t / 900 + i * 0.5);
        shown[i] += (target - shown[i]) * 0.25;
        const a = (i / N) * Math.PI * 2 - Math.PI / 2;
        const len = 3 + shown[i] * 34;
        g.globalAlpha = 0.35 + shown[i] * 0.65;
        g.lineWidth = 2.2;
        g.beginPath();
        g.moveTo(c + Math.cos(a) * r0, c + Math.sin(a) * r0);
        g.lineTo(c + Math.cos(a) * (r0 + len), c + Math.sin(a) * (r0 + len));
        g.stroke();
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [size]);
  return <canvas ref={canvas} className="waveform" aria-hidden="true" />;
}

/* Voice-first input: one big mic. Tap to talk, tap again to send. */
function VoiceDock({ listening, transcribing, text, interim, busy, name, hintOpen, onStart, onSend, onCancel, onEdit, onHint, onKeyboard }) {
  const mobile = useMobile();
  const { settings: voiceSettings } = useSettings();
  // On phones the recogniser owns the microphone; metering it at the same time would fail.
  const level = useMicLevel(listening && !transcribing && (!!voiceSettings?.asr_ready || Voice.recordWhileDictating || !!Voice.nativeLevel));
  const smooth = useSpring(level, { stiffness: 300, damping: 24 });
  const halo = useTransform(smooth, [0, 1], [1, 1.9]);
  const haloOpacity = useTransform(smooth, [0, 0.05, 1], [0, 0.35, 0.6]);
  return (
    <div className={cx('voice-dock', listening && 'listening')}>
      <div className="voice-draft" aria-live="polite">
        <AnimatePresence mode="wait">
          {listening ? (
            <motion.p key="live" className={cx('draft-text', !text && 'empty')} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
              {transcribing
                ? '正在识别你说的内容…'
                : text
                  ? <>{text.slice(0, text.length - (interim?.length || 0))}<span className="interim">{interim}</span></>
                  : '说吧，我在听…'}
            </motion.p>
          ) : (
            <motion.p key="idle" className="draft-hint" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
              {busy ? `${name} 在回复…` : '点一下麦克风，用英文回答'}
            </motion.p>
          )}
        </AnimatePresence>
      </div>
      <div className="voice-row">
        <AnimatePresence mode="popLayout" initial={false}>
          {listening
            ? <motion.span key="x" initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.6, opacity: 0 }}>
                <IconButton label="不发了" className="dock-side" onClick={onCancel}><LuX /></IconButton></motion.span>
            : <motion.span key="h" initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.6, opacity: 0 }}>
                <IconButton label={hintOpen ? '收起提示' : `提示（${MOD} J）`} active={hintOpen} className="dock-side" onClick={onHint} disabled={busy}><LuLightbulb /></IconButton></motion.span>}
        </AnimatePresence>

        <div className="mic-wrap">
          {listening && <>
            <motion.span className="mic-halo" style={{ scale: halo, opacity: haloOpacity }} />
            <span className="mic-breath" /><span className="mic-breath b2" />
          </>}
          <motion.button type="button" className={cx('mic-big', listening && 'on')} disabled={transcribing || (busy && !listening)}
            aria-label={listening ? '说完了，发送' : '开始说'} onClick={listening ? onSend : onStart}
            whileTap={{ scale: 0.92 }} transition={{ type: 'spring', stiffness: 500, damping: 26 }}>
            {transcribing ? <Spinner /> : busy && !listening ? <Spinner /> : listening ? <LuArrowUp /> : <LuMic />}
          </motion.button>
        </div>

        <AnimatePresence mode="popLayout" initial={false}>
          {listening
            ? <motion.span key="e" initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.6, opacity: 0 }}>
                <IconButton label="停下来改一改" className="dock-side" onClick={onEdit}><LuPencil /></IconButton></motion.span>
            : <motion.span key="k" initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.6, opacity: 0 }}>
                <IconButton label="打字" className="dock-side" onClick={onKeyboard}><LuKeyboard /></IconButton></motion.span>}
        </AnimatePresence>
      </div>
      <p className="voice-caption">
        {transcribing ? '正在把这句话转成文字…' : listening ? '说完点中间的按钮发送' : mobile ? '点一下开始，再点一下发送' : <><Kbd>{MOD} M</Kbd> 开始 / 发送</>}
        {listening && <button type="button" className="caption-link" onClick={onHint}>{hintOpen ? '收起提示' : '看提示'}</button>}
      </p>
    </div>
  );
}

function Brief({ sc }) {
  return (
    <div className="brief-inner">
      {sc.episode && <p className="eyebrow">《{sc.episode.series_title_zh}》第 {sc.episode.no} 集</p>}
      {sc.challenge && <p className="eyebrow">挑战关卡</p>}
      <CatTag c={sc.category} />
      <h2>{sc.title}</h2>
      <p className="zh">{sc.title_zh}</p>
      <dl>
        <div><dt>情境</dt><dd>{sc.setting_zh}</dd></div>
        <div><dt>你的角色</dt><dd>{sc.your_role_zh}</dd></div>
        <div><dt>你的目标</dt><dd className="goal">{sc.goal_zh}</dd></div>
        <div><dt>完成标准</dt><dd><ul className="criteria">{sc.success_criteria_zh.map(c => <li key={c}>{c}</li>)}</ul></dd></div>
        {sc.key_phrases.length > 0 && (
          <div><dt>可以用上的表达</dt><dd className="phrases">
            {sc.key_phrases.map(k => <div key={k.en} className="phrase"><SpeakButton text={k.en} /><div><em>{k.en}</em><span>{k.zh}</span></div></div>)}
          </dd></div>
        )}
        {sc.grammar_focus_zh && <div><dt>试着用上</dt><dd>{sc.grammar_focus_zh}</dd></div>}
      </dl>
    </div>
  );
}

function PartnerLine({ m, conv, veiled, onReveal, latest }) {
  const [tr, setTr] = useState(m.translation ? { data: m.translation } : null);
  const translate = async () => {
    if (tr?.data) { setTr(t => ({ ...t, hidden: !t.hidden })); return; }
    setTr({ loading: true });
    try { setTr({ data: await api(`/api/messages/${m.id}/translate`, {}) }); }
    catch (err) { setTr({ error: err.message }); }
  };
  return (
    <motion.div className={cx('line', 'partner', latest && 'latest')} {...rise}>
      <div className="said-row">
        {veiled
          ? <button className="said veiled" onClick={onReveal} aria-label="显示文字"><span>{clean(m.content)}</span><small>点一下显示文字</small></button>
          : <div className="said"><WordText text={clean(m.content)} /></div>}
      </div>
      <div className="row-actions">
        <SpeakButton text={m.content} conv={conv.id} />
        <IconButton label="翻译" active={!!(tr?.data && !tr.hidden)} onClick={translate}><LuLanguages /></IconButton>
        <ShadowButton text={m.content} conv={conv.id} />
        <BookmarkButton text={clean(m.content)} conversationId={conv.id} kind="expression" />
      </div>
      <AnimatePresence>
        {(tr?.loading || tr?.error || (tr?.data && !tr.hidden)) && (
          <motion.div className="translation" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }}>
            {tr.loading && <p className="muted"><Spinner /> 翻译中…</p>}
            {tr.error && <p className="error-text">{tr.error}</p>}
            {tr.data && <><p>{tr.data.zh}</p>{tr.data.note_zh && <p className="muted small">{tr.data.note_zh}</p>}</>}
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

function UserLine({ m, conv }) {
  const f = m.feedback;
  return (
    <motion.div className="line user" {...rise}>
      <div className="said">{m.content}</div>
      {m.speech && <SpeechMeta speech={m.speech} />}
      <AnimatePresence mode="wait">
        {f?.pending && <motion.div key="p" className="feedback" exit={{ opacity: 0 }}><span className="pending"><Spinner /> 正在检查这句</span></motion.div>}
        {f && !f.pending && f.ok && (f.natural && f.natural.trim() !== m.content.trim()
          ? <motion.div key="n" className="feedback" initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }}><span className="fb-label">更地道</span><Diff from={m.content} to={f.natural} /></motion.div>
          : <motion.div key="o" className="feedback ok" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>这句没问题</motion.div>)}
        {f && !f.pending && !f.ok && (
          <motion.div key="w" className="feedback" initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }}>
            <Diff from={m.content} to={f.corrected || m.content} />
            {f.note_zh && <div className="note">{f.note_zh}</div>}
          </motion.div>
        )}
      </AnimatePresence>
      <div className="user-actions">
        <BookmarkButton text={m.content} feedback={f && !f.pending ? f : null} conversationId={conv?.id}
          kind={f && !f.pending && !f.ok ? 'mistake' : 'expression'} />
      </div>
    </motion.div>
  );
}

function SpeechMeta({ speech }) {
  const seconds = Math.max(0.1, Number(speech.duration_ms || 0) / 1000);
  const [deleted, setDeleted] = useState(!speech.audio_url);
  const audioSrc = useMediaSrc(speech.audio_url, !deleted);
  const remove = async () => {
    try { await api(`/api/speech/${speech.id}/delete`, {}); setDeleted(true); invalidate('/api/recordings'); }
    catch { /* keep the player; the next load shows the real state */ }
  };
  return (
    <div className="speech-meta">
      {deleted
        ? <span className="muted">录音已删除</span>
        : <>
            <audio className="speech-audio" controls preload="none" src={audioSrc || undefined}
              aria-label="回放这次录音" />
            <button type="button" className="linklike small" onClick={remove}>删除录音</button>
          </>}
      <span>{speech.wpm ? `${speech.wpm} wpm` : '语速 —'}</span>
      <span>{seconds.toFixed(1)} 秒</span>
      {speech.pauses > 0 && <span>停顿 {speech.pauses}</span>}
      {speech.fillers > 0 && <span>填充词 {speech.fillers}</span>}
    </div>
  );
}

function HintPanel({ hint, onClose, onUse, onRetry }) {
  return (
    <motion.div className="hint-panel" role="dialog" aria-label="提示"
      initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 10, scale: 0.98 }}
      transition={{ type: 'spring', stiffness: 380, damping: 30 }}>
      <div className="hint-head">
        <span className="row gap-xs"><LuLightbulb />{hint.loading ? '正在想办法…' : '可以这样说'}</span>
        <IconButton label="关闭（Esc）" onClick={onClose}><LuX /></IconButton>
      </div>
      {hint.loading && <Skeleton lines={3} className="on-dark" />}
      {hint.error && <p className="error-text">{hint.error} <button className="linklike" onClick={onRetry}>重试</button></p>}
      {hint.tip_zh && <p className="tip">{hint.tip_zh}</p>}
      {hint.options?.map(o => (
        <div key={o.en} className="hint-option">
          <span className="style">{o.style}</span>
          <div><em>{o.en}</em><span>{o.zh}</span></div>
          <span className="row-actions"><SpeakButton text={o.en} /><Button size="sm" onClick={() => onUse(o.en)}>用这句</Button></span>
        </div>
      ))}
    </motion.div>
  );
}
