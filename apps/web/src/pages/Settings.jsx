import { useEffect, useRef, useState } from 'react';
import { motion } from 'motion/react';
import { LuCheck, LuDownload, LuPalette, LuPlay, LuUpload, LuWandSparkles } from 'react-icons/lu';
import { api, invalidate, useQuery } from '../lib/api.js';
import { useSettings } from '../lib/settings.js';
import { LOCAL, NATIVE, PLATFORM } from '../local/mode.js';
import { exportBackup } from '../local/media.js';
import { Voice } from '../lib/voice.js';
import { THEME_MODES, THEME_PRESETS } from '../lib/theme.js';
import { LEVELS } from '../lib/levels.js';
import { Button, LinkButton, PageHead, Segmented, Select, Spinner, Switch, Tabs, TextField, useToast } from '@parley/ui';
import { useAuth } from '../lib/auth.js';
import { cx, go, useMobile } from '../lib/util.jsx';
import '../styles/cost.css';

const TABS = [['model', '模型'], ['voice', '语音'], ['appearance', '外观'], ['practice', '练习'], ['me', '关于你'], ['data', LOCAL ? '数据' : '账户与数据']];

/* Text input that saves when it loses focus. */
function AutoField({ name, value, onSave, ...rest }) {
  const [v, setV] = useState(value ?? '');
  useEffect(() => setV(value ?? ''), [value]);
  return <TextField {...rest} value={v} onChange={e => setV(e.target.value)} onBlur={() => { if (v !== (value ?? '')) onSave(v); }} />;
}

function RecordingsCard({ s, put }) {
  const toast = useToast();
  const { data, reload } = useQuery('/api/recordings');
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const mb = data ? (data.bytes / 1024 / 1024).toFixed(1) : '…';
  const clear = async () => {
    if (!confirming) { setConfirming(true); return; }
    setBusy(true);
    try {
      const out = await api('/api/recordings/clear', {});
      toast(`已删除 ${out.deleted} 条录音`);
      invalidate('/api/conversations/');
      reload();
    } catch (err) { toast(err.message, { tone: 'warn' }); }
    finally { setBusy(false); setConfirming(false); }
  };
  return (
    <div className="settings-card">
      <h3>录音</h3>
      <p className="muted small">
        语音练习时每句话的录音只存在本机，用来回放。删除录音不会影响语速、停顿等统计。
        现在共有 {data ? data.count : '…'} 条，约 {mb} MB。
      </p>
      <div className="form-grid">
        <Select label="录音保留" value={s.recording_retention_days ?? 0}
          onChange={v => put({ recording_retention_days: Number(v) })}
          options={[
            { value: 0, label: '一直保留' }, { value: 7, label: '7 天' }, { value: 30, label: '30 天' },
            { value: 90, label: '90 天' }, { value: 365, label: '1 年' },
          ]} />
      </div>
      <p className="muted small">超过保留期限的录音会在下次启动 Parley 或保存新录音时自动删除。</p>
      <div className="row gap-sm wrap">
        <Button onClick={clear} disabled={busy || !data?.count}>
          {confirming ? '再点一次，确认清空' : '清空全部录音'}
        </Button>
        {confirming && <Button onClick={() => setConfirming(false)}>取消</Button>}
      </div>
    </div>
  );
}

function RestoreBackup() {
  const toast = useToast();
  const input = useRef(null);
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const choose = e => {
    const next = e.target.files?.[0] || null;
    setFile(next);
  };
  const restore = async () => {
    if (!file || busy) return;
    setBusy(true);
    try {
      const res = await fetch('/api/backup/restore', {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: await file.arrayBuffer(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || '恢复失败');
      toast('备份已恢复，正在重新加载');
      setTimeout(() => location.reload(), 500);
    } catch (e) {
      toast(e.message, { tone: 'warn' });
      setBusy(false);
    }
  };
  return (
    <>
      <input ref={input} type="file" accept=".sqlite3,.db,application/x-sqlite3" hidden onChange={choose} />
      <Button variant="secondary" icon={<LuUpload />} onClick={() => input.current?.click()}>恢复备份</Button>
      {file && (
        <span className="restore-confirm">
          <span>{file.name}</span>
          <Button size="sm" variant="danger" loading={busy} onClick={restore}>确认覆盖当前数据</Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => { setFile(null); if (input.current) input.current.value = ''; }}>取消</Button>
        </span>
      )}
    </>
  );
}

export default function Settings({ tab }) {
  const { settings: s, save } = useSettings();
  const mobile = useMobile();
  const toast = useToast();
  const [saved, setSaved] = useState(null);
  const cur = TABS.some(t => t[0] === tab) ? tab : 'model';

  const put = async patch => {
    setSaved('saving');
    try { await save(patch); setSaved('ok'); setTimeout(() => setSaved(null), 1600); }
    catch (e) { setSaved(null); toast(e.message, { tone: 'warn' }); }
  };
  const putProfile = (k, v) => put({ profile: { ...s.profile, [k]: v } });

  return (
    <div className="page" style={{ maxWidth: 920 }}>
      <PageHead title="设置" sub={`所有内容只保存在${LOCAL ? '这台设备' : '你的电脑'}上。改动会自动保存。`}>
        <span className={cx('save-state', saved)}>{saved === 'saving' ? <><Spinner /> 保存中</> : saved === 'ok' ? <><LuCheck /> 已保存</> : null}</span>
      </PageHead>
      <Tabs label="设置分类" value={cur} onChange={k => go('#settings/' + k)} items={TABS} />
      <div className="tab-stack">
        <motion.div key={cur} className="tab-panels" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.16, ease: 'easeOut' }}>
          {cur === 'model' && <ModelTab s={s} put={put} />}
          {cur === 'voice' && <VoiceTab s={s} put={put} />}
          {cur === 'appearance' && <AppearanceTab s={s} put={put} />}
          {cur === 'practice' && <>
            <div className="settings-card">
              <h3>英语水平</h3>
              <p className="muted small">决定对方说话的难度和语速，以及题目的难度。</p>
              <Segmented value={s.level} onChange={v => put({ level: v })} options={LEVELS} />
            </div>
            <div className="settings-card">
              <h3>每日场景</h3>
              <div className="form-grid">
                <Select label="工作沟通" value={s.daily_work} onChange={v => put({ daily_work: v })} options={[0, 1, 2, 3, 4, 5].map(n => ({ value: n, label: `${n} 个` }))} />
                <Select label="生活沟通" value={s.daily_life} onChange={v => put({ daily_life: v })} options={[0, 1, 2, 3, 4, 5].map(n => ({ value: n, label: `${n} 个` }))} />
              </div>
            </div>
            <div className="settings-card">
              <h3>复习节奏</h3>
              <p className="muted small">限制每天的新卡和复习量，避免积压时一次爆量。0 表示不限制。</p>
              <div className="form-grid">
                <Select label="每日新卡上限" value={s.review_new_limit} onChange={v => put({ review_new_limit: v })}
                  options={[0, 10, 20, 30, 50].map(n => ({ value: n, label: n ? `${n} 张` : '不限制' }))} />
                <Select label="每日复习上限" value={s.review_daily_limit} onChange={v => put({ review_daily_limit: v })}
                  options={[0, 20, 30, 50, 80, 100].map(n => ({ value: n, label: n ? `${n} 张` : '不限制' }))} />
                <Select label="FSRS 目标保留率" value={s.fsrs_target_retention} onChange={v => put({ fsrs_target_retention: v })}
                  hint="越高越稳妥，但复习间隔会更短、复习量更大。"
                  options={[0.85, 0.9, 0.92, 0.95].map(n => ({ value: n, label: `${Math.round(n * 100)}%` }))} />
              </div>
            </div>
            <div className="settings-card">
              <h3>对话</h3>
              <Switch checked={s.live_check} onChange={v => put({ live_check: v })} label="即时纠错" description="每说一句就在下面小字标出问题，对方不会因此打断你。关掉可以节省调用次数。" />
              <Switch checked={s.listen_first} onChange={v => put({ listen_first: v })} label="只听不看" description="对方的话先只播声音，点一下才显示文字。对话页右上角的眼睛按钮也可以切换。" />
              <Select label="听力挑战" value={s.listening_mode} onChange={v => put({ listening_mode: v })}
                hint="开启时对方语速更快、俚语更多，偶尔打断你，朗读也会快一点。"
                options={[{ value: 'off', label: '关闭' }, { value: 'sometimes', label: '偶尔（约三成对话）' }, { value: 'always', label: '每次' }]} />
            </div>
          </>}
          {cur === 'me' && <>
            <div className="settings-card" data-tour="profile">
              <h3>关于你</h3>
              <p className="muted small">用来生成和你生活、工作相关的场景与题目。都可以不填。</p>
              <div className="form-grid">
                <AutoField label="称呼" value={s.profile.name} onSave={v => putProfile('name', v)} placeholder="例如 Tian" />
                <AutoField label="职业" value={s.profile.job} onSave={v => putProfile('job', v)} placeholder="例如 软件工程师、内容创作者" />
                <AutoField label="所在城市" value={s.profile.city} onSave={v => putProfile('city', v)} placeholder="例如 New York" />
                <AutoField label="兴趣" value={s.profile.interests} onSave={v => putProfile('interests', v)} placeholder="例如 AI、心理学、跑步" />
                <AutoField className="full" multiline rows={3} label="想达成的目标" value={s.profile.goals} onSave={v => putProfile('goals', v)} placeholder="例如 在会议上自然地发表意见；和邻居、客服打交道不紧张" />
              </div>
            </div>
          </>}
          {cur === 'data' && <>
            {!LOCAL && <AccountCard />}
            <div className="settings-card">
              <h3>备份</h3>
              <p className="muted small">{LOCAL
                ? '你的练习记录只保存在这台设备上。导出的备份文件和电脑版通用，可以在电脑版的“恢复备份”里导入，反之亦然。'
                : '你的练习记录保存在项目的 data/users 文件夹里，每个账户一个子文件夹。下载的是当前账户的数据。'}</p>
              <div className="row gap-sm wrap">
                {LOCAL
                  ? <Button icon={<LuDownload />} onClick={() => exportBackup().catch(e => toast(e.message, { tone: 'warn' }))}>{NATIVE ? '导出数据备份' : '下载数据备份'}</Button>
                  : <LinkButton href="/api/backup" download icon={<LuDownload />}>下载数据备份</LinkButton>}
                <RestoreBackup />
              </div>
            </div>
            <RecordingsCard s={s} put={put} />
            {!NATIVE && !mobile && (
              <div className="settings-card">
                <h3>首次引导</h3>
                <p className="muted small">重新走一遍接入模型和填写个人情况的引导。</p>
                <Button onClick={async () => { await put({ onboarded: false, onboarding_step: 0 }); location.reload(); }}>重新开始引导</Button>
              </div>
            )}
          </>}
        </motion.div>
      </div>
    </div>
  );
}

function ModelTab({ s, put }) {
  const [key, setKey] = useState('');
  const [test, setTest] = useState(null);
  const [testing, setTesting] = useState(false);
  const runTest = async () => {
    setTesting(true); setTest(null);
    try {
      if (key.trim()) { await put({ api_key: key.trim() }); setKey(''); }
      const r = await api('/api/settings/test', {});
      setTest({ ok: true, text: `连接成功，模型回复：${r.reply}` });
      invalidate('/api/today');
    } catch (e) { setTest({ ok: false, text: e.message }); }
    setTesting(false);
  };
  return (
    <>
      <div className="settings-card" data-tour="model">
        <h3>对话与批改的模型</h3>
        <p className="muted small">支持所有兼容 OpenAI 接口的服务。对话和复盘可以用不同模型：对话用快的，复盘用强的。</p>
        <div className="form-grid">
          <Select label="服务商" value={s.provider} className="full"
            onChange={v => { const p = s.presets[v]; put({ provider: v, base_url: p.base_url, model: p.model }); setTest(null); }}
            options={Object.entries(s.presets).map(([k, v]) => ({ value: k, label: v.label }))} />
          {s.provider !== 'demo' && <>
            <AutoField className="full" label="API 地址" value={s.base_url} onSave={v => put({ base_url: v })} />
            <AutoField label="对话模型" value={s.model} onSave={v => put({ model: v })} hint="角色扮演、即时纠错、提示" />
            <AutoField label="复盘模型（可选）" value={s.analysis_model} onSave={v => put({ analysis_model: v })} placeholder="留空则同上" hint="复盘、讲解和剧本，建议用更强的模型" />
            <TextField className="full" label="API key" type="password" autoComplete="off" value={key} onChange={e => setKey(e.target.value)}
              placeholder={s.api_key_set ? `已保存：${s.api_key_hint}（留空表示不修改）` : '粘贴你的 API key'} />
          </>}
        </div>
        <div className="row gap-sm wrap" style={{ marginTop: 16 }}>
          <Button variant="primary" loading={testing} onClick={runTest}>{key.trim() ? '保存并测试连接' : '测试连接'}</Button>
          {test && <span className={cx('test-result', test.ok ? 'ok' : 'bad')}>{test.text}</span>}
        </div>
      </div>
      {s.provider !== 'demo' && (
        <details className="settings-card">
          <summary>高级选项</summary>
          <AutoField multiline rows={2} label="额外请求参数（JSON）" value={s.extra} onSave={v => put({ extra: v })}
            placeholder='例如 {"thinking": {"type": "disabled"}}' hint="会合并进每次请求，用于关闭思考模式、设置 max_tokens 等。" />
          <Switch checked={s.json_mode} onChange={v => put({ json_mode: v })} label="使用 JSON 输出模式" description="大多数服务支持。如果某个模型报错，可以关掉。" />
          <div className="form-grid">
            <AutoField type="number" min="0" step="0.01" label="输入单价（元 / 百万 token）" value={s.price_input}
              onSave={v => put({ price_input: v })} placeholder="留空使用内置参考价" hint="用于统计页面计算费用" />
            <AutoField type="number" min="0" step="0.01" label="输出单价（元 / 百万 token）" value={s.price_output}
              onSave={v => put({ price_output: v })} placeholder="留空使用内置参考价" hint="自定义模型建议填写" />
          </div>
        </details>
      )}
      <div className="settings-card">
        <h3>成本预算</h3>
        <p className="muted small">按已定价的文本和语音调用计算。0 表示不限制；达到提醒比例后，用量页会标出提示；打开“超出预算后停止”后，超出预算会暂停付费调用。</p>
        <div className="form-grid">
          <AutoField type="number" min="0" step="0.01" label="每日预算（元）" value={s.budget_daily}
            onSave={v => put({ budget_daily: v })} placeholder="0 = 不限制" />
          <AutoField type="number" min="0" step="0.01" label="每月预算（元）" value={s.budget_monthly}
            onSave={v => put({ budget_monthly: v })} placeholder="0 = 不限制" />
          <Select label="提醒比例" value={s.budget_alert_pct} onChange={v => put({ budget_alert_pct: v })}
            options={[50, 70, 80, 90, 100].map(n => ({ value: n, label: `${n}%` }))} />
        </div>
        <Switch checked={!!s.budget_hard_stop} onChange={v => put({ budget_hard_stop: v })} label="超出预算后停止"
          description="达到每日或每月预算后，暂停调用付费的模型和语音，到第二天或下个月自动恢复，也可以调高预算。演示模式和已缓存的语音不受影响。" />
      </div>
    </>
  );
}

function AppearanceTab({ s, put }) {
  const toast = useToast();
  const [prompt, setPrompt] = useState('');
  const [busy, setBusy] = useState(false);
  const current = s.theme || 'paper';
  const custom = s.theme_custom || null;
  const generate = async () => {
    if (!prompt.trim()) return;
    setBusy(true);
    try {
      const r = await api('/api/theme/generate', { prompt: prompt.trim() });
      await put({ theme: 'custom', theme_custom: r.theme });
      toast('主题已生成并应用');
    } catch (e) { toast(e.message, { tone: 'warn' }); }
    setBusy(false);
  };
  return (
    <>
      <div className="settings-card">
        <h3><LuPalette aria-hidden="true" /> 外观主题</h3>
        <p className="muted small">整个应用使用同一套主题，对话页不再固定为暗色。切换后立即生效。</p>
        <div className="theme-grid">
          {Object.entries(THEME_PRESETS).map(([key, t]) => (
            <button key={key} type="button" className={cx('theme-card', current === key && 'on')} onClick={() => put({ theme: key })}>
              <span className="theme-swatches">{t.colors.map(c => <i key={c} style={{ background: c }} />)}</span>
              <strong>{t.label}</strong><small>{t.note}</small>
            </button>
          ))}
          <button type="button" className={cx('theme-card', current === 'system' && 'on')} onClick={() => put({ theme: 'system' })}>
            <span className="theme-swatches"><i style={{ background: '#F8F7F4' }} /><i style={{ background: '#121211' }} /></span>
            <strong>跟随系统</strong><small>亮色 / 暗色自动切换</small>
          </button>
        </div>
      </div>
      <div className="settings-card">
        <h3><LuWandSparkles aria-hidden="true" /> 让 AI 设计主题</h3>
        <p className="muted small">描述你想要的氛围，AI 会生成一套受约束的颜色令牌，并自动检查正文对比度。</p>
        <div className="row gap-sm wrap">
          <TextField className="full" value={prompt} onChange={e => setPrompt(e.target.value)} placeholder="例如：暖色复古杂志风，深绿强调色，适合晚上阅读" />
          <Button variant="primary" loading={busy} onClick={generate} disabled={!prompt.trim()}>生成并应用</Button>
          {current === 'custom' && custom?.name_zh && <span className="muted small">当前：{custom.name_zh}</span>}
        </div>
        {custom?.tokens && (
          <div className="theme-preview" style={{ background: custom.tokens.paper, color: custom.tokens.ink, borderColor: custom.tokens.rule }}>
            <strong>{custom.name_zh || '自定义主题'}</strong>
            <p>{custom.description_zh || '这是你生成的主题。'}</p>
            <span className="theme-swatches">
              {['paper', 'sheet', 'ink', 'accent', 'gold', 'right', 'wrong'].map(k => <i key={k} style={{ background: custom.tokens[k] }} />)}
            </span>
            <div className="row gap-sm" style={{ marginTop: 10 }}>
              <Button size="sm" onClick={() => put({ theme: 'custom' })}>使用这套主题</Button>
              <Button size="sm" variant="ghost" onClick={() => put({ theme: 'paper' })}>恢复纸白</Button>
            </div>
          </div>
        )}
      </div>
    </>
  );
}

/* Saves once the slider stops moving instead of on every step. */
function RateSlider({ value, onSave }) {
  const [v, setV] = useState(Number(value) || 1);
  const t = useRef();
  return (
    <label className="field">
      <span className="field-label">语速 {v.toFixed(1)}</span>
      <input type="range" min="0.6" max="1.4" step="0.1" value={v}
        onChange={e => { const n = Number(e.target.value); setV(n); clearTimeout(t.current); t.current = setTimeout(() => onSave(n), 400); }} />
    </label>
  );
}

/* Speech recognition: the browser's own, or a transcription service (works in mainland China,
   keeps the learner's mistakes so the coach can see them). */
// Android brings its own offline English recogniser (see src/local/native.js).
const OFFLINE_ASR = NATIVE && PLATFORM === 'android';

function AsrCard({ s, put }) {
  const [key, setKey] = useState('');
  const p = s.asr_provider || 'browser';
  const presets = s.asr_presets || {};
  const saveKey = () => { if (key.trim()) { put({ asr_api_key: key.trim() }); setKey(''); } };
  return (
    <div className="settings-card">
      <h3>语音识别</h3>
      {OFFLINE_ASR ? (
        <p className="muted small">
          把你说的英文转成文字。手机版内置离线英文识别，不联网也能用，原样保留你说的内容（包括说错的地方），方便批改。
          想要更高的准确率，可以改用识别服务：每句话说完会把录音发给它转写。
        </p>
      ) : (
        <p className="muted small">
          把你说的英文转成文字。浏览器自带的识别在 Chrome 里需要能访问 Google，国内网络下通常用不了；
          它还会把说错的句子“自动修顺”，批改就看不到你的错误。换成识别服务后，每句话说完会把录音发给它转写，原样保留你说的内容。
        </p>
      )}
      {NATIVE && !OFFLINE_ASR && p === 'browser' && (
        <>
          <p className="notice">手机系统识别依赖 Google 语音服务，国内大部分手机会一直返回“没有听清”。建议改用硅基流动 SenseVoice。</p>
          <Button size="sm" onClick={() => put({ asr_provider: 'siliconflow' })}>改用硅基流动</Button>
        </>
      )}
      {p !== 'browser' && !s.asr_ready && <p className="notice">还没有填写 API key，暂时仍使用{OFFLINE_ASR ? '手机内置的离线识别' : '浏览器自带的识别'}。</p>}
      <div className="form-grid">
        <Select className="full" label="识别服务" value={p} onChange={v => put({ asr_provider: v })}
          options={Object.entries(presets).map(([k, v]) => ({
            value: k,
            label: k !== 'browser' ? v.label : OFFLINE_ASR ? '手机内置离线识别（无需网络）' : NATIVE ? '手机系统语音（国内通常不可用）' : v.label,
          }))} />
        {p !== 'browser' && <>
          <AutoField label="API 地址" value={s.asr_base_url} onSave={v => put({ asr_base_url: v })} />
          <AutoField label="模型" value={s.asr_model} onSave={v => put({ asr_model: v })}
            hint={p === 'siliconflow' ? '默认 FunAudioLLM/SenseVoiceSmall' : p === 'openai' ? '默认 whisper-1' : '填写服务商提供的转写模型名'} />
          <TextField label="API key" type="password" autoComplete="off" value={key} onChange={e => setKey(e.target.value)}
            placeholder={s.asr_api_key_set ? `已保存：${s.asr_api_key_hint}` : p === 'siliconflow' ? '在硅基流动控制台创建的 API key' : 'API key'}
            onBlur={saveKey} />
          {p === 'siliconflow' && !s.asr_api_key_set && (
            <LinkButton size="sm" variant="ghost" href="https://cloud.siliconflow.cn/account/ak" target="_blank" rel="noreferrer">
              打开硅基流动控制台创建 key
            </LinkButton>
          )}
        </>}
      </div>
    </div>
  );
}

function VoiceTab({ s, put }) {
  const [key, setKey] = useState('');
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(null);
  const p = s.tts_provider;
  const preview = async gender => {
    setBusy(gender); setMsg(null);
    try {
      if (key.trim()) { await put({ tts_api_key: key.trim() }); setKey(''); }
      const line = gender === 'female'
        ? "Oh, hey! Sorry, I'm running a little late. Did you get a chance to look at the numbers yet?"
        : "Honestly? I think it could work. But, uh, let's not promise anything until we've tested it.";
      if (p === 'browser' || !s.tts_ready) { Voice.speak(line); setBusy(null); return; }
      const r = await fetch('/api/tts/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: line, gender }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || '语音生成失败');
      Voice.stop();
      const a = Voice.audio = new Audio(URL.createObjectURL(await r.blob()));
      a.onended = () => setBusy(null);
      await a.play();
      setMsg({ ok: true, text: '正在播放' });
    } catch (e) { setMsg({ ok: false, text: e.message }); setBusy(null); }
  };
  const loadVoices = async () => {
    setBusy('load'); setMsg(null);
    try {
      if (key.trim()) { await put({ tts_api_key: key.trim() }); setKey(''); }
      const r = await api('/api/tts/voices', {});
      await put({ ...(r.female ? { tts_female: r.female } : {}), ...(r.male ? { tts_male: r.male } : {}), ...(r.female && !s.tts_coach ? { tts_coach: r.female.split(',')[0] } : {}) });
      setMsg({ ok: true, text: `读到 ${r.voices.length} 个音色，已按性别填入。` });
    } catch (e) { setMsg({ ok: false, text: e.message }); }
    setBusy(null);
  };
  return (
    <>
      <AsrCard s={s} put={put} />
      <div className="settings-card">
        <h3>朗读引擎</h3>
        <p className="muted small">对方说话的声音。默认 DeepSeek，和对话共用同一个 key。想要每个角色声音都不同、带情绪，可以换成 ElevenLabs。</p>
        {p !== 'browser' && !s.tts_ready && (
          <p className="notice">还没有可用的语音 key，暂时使用浏览器朗读。{p === 'deepseek' ? '在“模型”里接入 DeepSeek 后会自动共用同一个 key。' : '请在下面填写 API key。'}</p>
        )}
        <div className="form-grid">
          <Select className="full" label="引擎" value={p}
            onChange={v => { const pre = s.tts_presets[v]; put({ tts_provider: v, tts_base_url: pre.base_url, tts_model: pre.model, tts_female: pre.female, tts_male: pre.male, tts_coach: pre.coach }); }}
            options={Object.entries(s.tts_presets).map(([k, v]) => ({ value: k, label: v.label }))} />
          {p !== 'browser' && <>
            <AutoField label="API 地址" value={s.tts_base_url} onSave={v => put({ tts_base_url: v })} />
            {p !== 'deepseek' && <AutoField label="模型" value={s.tts_model} onSave={v => put({ tts_model: v })}
              hint={p === 'elevenlabs' ? 'eleven_v3 表现力最强；想更快可填 eleven_flash_v2_5' : p === 'openai' ? 'gpt-4o-mini-tts 会按角色性格调整语气' : p === 'doubao' ? '默认 doubao-seed-tts-3.0；音色需在火山引擎账号中开通' : ''} />}
            <TextField label="API key" type="password" autoComplete="off" value={key} onChange={e => setKey(e.target.value)}
              placeholder={s.tts_api_key_set ? `已保存：${s.tts_api_key_hint}` : p === 'doubao' ? '火山引擎语音 API Key（X-Api-Key）' : '和对话是同一家时可留空'} onBlur={() => { if (key.trim()) { put({ tts_api_key: key.trim() }); setKey(''); } }} />
            <AutoField label="女声音色" value={s.tts_female} onSave={v => put({ tts_female: v })} hint="多个用逗号分隔，角色会固定分到其中一个" />
            <AutoField label="男声音色" value={s.tts_male} onSave={v => put({ tts_male: v })} />
            <AutoField label="讲解音色" value={s.tts_coach} onSave={v => put({ tts_coach: v })} hint="朗读复盘、提示和复习里的示范句" />
          </>}
          {p === 'browser' && (
            <Select label="浏览器声音" value={s.voice || ''} onChange={v => put({ voice: v })}
              hint="Mac 上可在“系统设置 → 辅助功能 → 朗读内容”下载“优化音质”的声音，会自然一些。"
              options={[{ value: '', label: '自动选择' }, ...Voice.voices.map(v => ({ value: v.name, label: v.name }))]} />
          )}
        </div>
        {p === 'elevenlabs' && <>
          <Switch checked={s.tts_tags} onChange={v => put({ tts_tags: v })} label="让对方带情绪说话" description="仅 v3 模型：对方会在合适的时候叹气、轻笑、迟疑。屏幕上不显示这些标记。" />
          <Button loading={busy === 'load'} onClick={loadVoices} style={{ marginTop: 8 }}>从我的 ElevenLabs 账户加载音色</Button>
        </>}
      </div>
      <div className="settings-card">
        <h3>播放</h3>
        <Switch checked={s.tts_auto} onChange={v => put({ tts_auto: v })} label="自动朗读对方说的话" description="先听再回答，更接近真实对话。回复会一边生成一边逐句朗读。" />
        <Switch checked={s.barge_in !== false} onChange={v => put({ barge_in: v })} label="可以直接打断对方" description="对方说话时，你开口会停止朗读并开始听你说。需要麦克风权限；戴耳机时最稳定。" />
        <RateSlider value={s.rate} onSave={v => put({ rate: v })} />
        <div className="row gap-sm wrap" style={{ marginTop: 14 }}>
          <Button size="sm" icon={<LuPlay />} loading={busy === 'female'} onClick={() => preview('female')}>试听女声</Button>
          <Button size="sm" icon={<LuPlay />} loading={busy === 'male'} onClick={() => preview('male')}>试听男声</Button>
          {msg && <span className={cx('test-result', msg.ok ? 'ok' : 'bad')}>{msg.text}</span>}
        </div>
      </div>
    </>
  );
}

function AccountCard() {
  const { user, logout } = useAuth();
  return (
    <div className="settings-card">
      <h3>账户</h3>
      <div className="account-row">
        <div><strong>{user.display_name}</strong><span className="muted small">@{user.username}</span></div>
        <Button onClick={logout}>退出登录</Button>
      </div>
      <p className="muted small">每个账户的练习记录、笔记本、复习进度和“关于你”“练习”里的设置互不影响。模型和语音的 API 设置所有账户共用。</p>
    </div>
  );
}
