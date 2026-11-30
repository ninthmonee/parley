import { useState } from 'react';
import { LuArrowRight, LuCheck, LuKeyRound, LuSparkles, LuUserRound } from 'react-icons/lu';
import { api, invalidate } from '../lib/api.js';
import { useSettings } from '../lib/settings.js';
import { Button, Modal, Segmented, Select, TextField, useToast } from '../ui.jsx';
import { cx, go } from '../lib/util.jsx';

export const LEVELS = [
  { value: 'A2', label: 'A2 基础', description: '简单句为主' },
  { value: 'B1', label: 'B1 进阶', description: '能应付日常交流' },
  { value: 'B2', label: 'B2 流利', description: '正常语速、常见习语' },
  { value: 'C1', label: 'C1 高阶', description: '和母语者无差别' },
];

const STEPS = [['接入模型', LuKeyRound], ['关于你', LuUserRound], ['开始', LuSparkles]];

export default function Onboarding({ open, onClose }) {
  const { settings, save } = useSettings();
  const toast = useToast();
  const [step, setStep] = useState(0);
  const [provider, setProvider] = useState(settings.provider === 'demo' ? 'deepseek' : settings.provider);
  const [key, setKey] = useState('');
  const [test, setTest] = useState(null); // {ok, text}
  const [testing, setTesting] = useState(false);
  const [profile, setProfile] = useState(settings.profile || {});
  const [level, setLevel] = useState(settings.level || 'B1');
  const presets = settings.presets;

  const connect = async () => {
    setTesting(true); setTest(null);
    try {
      const p = presets[provider];
      await save({ provider, base_url: p.base_url, model: p.model, ...(key.trim() ? { api_key: key.trim() } : {}) });
      const r = await api('/api/settings/test', {});
      setTest({ ok: true, text: `连接成功，模型回复：${r.reply}` });
    } catch (err) { setTest({ ok: false, text: err.message }); }
    setTesting(false);
  };
  const finish = async () => {
    await save({ profile, level, onboarded: true });
    invalidate('/api/today');
    onClose();
    go('#today');
    toast('设置好了。挑一个场景开始吧');
  };
  const skip = async () => { await save({ onboarded: true }); onClose(); };

  return (
    <Modal open={open} onClose={skip} size="lg" className="onboarding">
      <div className="ob-steps" aria-hidden="true">
        {STEPS.map(([label, Icon], i) => (
          <span key={label} className={cx(i === step && 'now', i < step && 'done')}>{i < step ? <LuCheck /> : <Icon />}{label}</span>
        ))}
      </div>
      {step === 0 && (
        <section className="ob-body">
          <h2>先接入一个模型</h2>
          <p className="muted">对话、批改和语音都靠它。推荐 DeepSeek：价格低，对话和朗读共用同一个 key。</p>
          <div className="form-grid">
            <Select label="服务商" value={provider} onChange={v => { setProvider(v); setTest(null); }}
              options={Object.entries(presets).filter(([k]) => k !== 'demo').map(([k, v]) => ({ value: k, label: v.label }))} />
            <TextField label="API key" type="password" autoComplete="off" value={key} onChange={e => setKey(e.target.value)}
              placeholder={settings.api_key_set ? '已保存，留空不修改' : '粘贴 API key'}
              hint={provider === 'deepseek' ? '在 platform.deepseek.com 的 API keys 页面创建。只保存在你的电脑上。' : '只保存在你的电脑上。'} />
          </div>
          <div className="row gap-sm" style={{ marginTop: 16 }}>
            <Button variant="primary" loading={testing} onClick={connect} disabled={!key.trim() && !settings.api_key_set}>保存并测试</Button>
            {test && <span className={cx('test-result', test.ok ? 'ok' : 'bad')}>{test.text}</span>}
          </div>
        </section>
      )}
      {step === 1 && (
        <section className="ob-body">
          <h2>说说你的情况</h2>
          <p className="muted">每天的场景会围绕你的工作和生活生成。都可以留空。</p>
          <div className="form-grid">
            <TextField label="称呼" value={profile.name || ''} onChange={e => setProfile({ ...profile, name: e.target.value })} placeholder="例如 Tian" />
            <TextField label="职业" value={profile.job || ''} onChange={e => setProfile({ ...profile, job: e.target.value })} placeholder="例如 软件工程师、内容创作者" />
            <TextField label="所在城市" value={profile.city || ''} onChange={e => setProfile({ ...profile, city: e.target.value })} placeholder="例如 New York" />
            <TextField label="兴趣" value={profile.interests || ''} onChange={e => setProfile({ ...profile, interests: e.target.value })} placeholder="例如 AI、心理学" />
            <TextField className="full" label="想达成的目标" multiline rows={2} value={profile.goals || ''} onChange={e => setProfile({ ...profile, goals: e.target.value })} placeholder="例如 在会议上自然地发表意见；和邻居、客服打交道不紧张" />
          </div>
          <p className="field-label" style={{ marginTop: 18 }}>英语水平</p>
          <Segmented value={level} onChange={setLevel} options={LEVELS} label="英语水平" />
        </section>
      )}
      {step === 2 && (
        <section className="ob-body">
          <h2>每天这样练</h2>
          <ol className="ob-plan">
            <li><strong>今日语法</strong>一组 8 题，串成一个小故事，约 10 分钟。</li>
            <li><strong>连续剧</strong>一集。固定人物、一条主线，角色会记得之前发生的事。</li>
            <li><strong>今天的场景</strong>有时间再打一场，或者挑战一个关卡。</li>
          </ol>
          <p className="muted">对话里点任意单词可以查意思；按 <kbd className="kbd">⌘K</kbd> 可以快速跳转。</p>
        </section>
      )}
      <footer className="ob-foot">
        <Button variant="ghost" onClick={step === 0 ? skip : () => setStep(step - 1)}>{step === 0 ? '先用演示模式看看' : '上一步'}</Button>
        {step < 2
          ? <Button variant="primary" icon={<LuArrowRight />} onClick={() => setStep(step + 1)} disabled={step === 0 && !test?.ok && !settings.api_key_set}>下一步</Button>
          : <Button variant="primary" onClick={finish}>开始练习</Button>}
      </footer>
    </Modal>
  );
}
