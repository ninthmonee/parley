import { useEffect, useState } from 'react';
import { LuArrowRight, LuCheck, LuKeyRound, LuSparkles, LuUserRound, LuX } from 'react-icons/lu';
import { useSettings } from '../lib/settings.js';
import { Button, useToast } from '../ui.jsx';
import { cx, go } from '../lib/util.jsx';

export const LEVELS = [
  { value: 'A2', label: 'A2 基础', description: '简单句为主' },
  { value: 'B1', label: 'B1 进阶', description: '能应付日常交流' },
  { value: 'B2', label: 'B2 流利', description: '正常语速、常见习语' },
  { value: 'C1', label: 'C1 高阶', description: '和母语者无差别' },
];

const STEPS = [
  { key: 'welcome', route: '#today', target: null, icon: LuSparkles,
    title: '先带你走一遍', body: '接下来会在真实页面里指出要操作的地方，不挡住你。可以随时跳过，之后还能从设置里重新开始。' },
  { key: 'model', route: '#settings/model', target: 'model', icon: LuKeyRound,
    title: '接入一个模型', body: '在“模型”页选择服务商，粘贴 API key，然后点“保存并测试连接”。如果只想先看看，可以先用演示模式。' },
  { key: 'profile', route: '#settings/me', target: 'profile', icon: LuUserRound,
    title: '说说你的情况', body: '在“关于你”里填写称呼、工作和目标。场景会围绕这些信息生成，都可以留空。' },
  { key: 'today', route: '#today', target: 'scenes', icon: LuSparkles,
    title: '开始今天的排练', body: '回到今日页，先做系统挑出的主任务，下面的热身和其他场景可以稍后再选。说错没关系，结束后会逐句复盘。' },
];

export default function Onboarding({ open, onClose }) {
  const { settings, save } = useSettings();
  const toast = useToast();
  const savedStep = Number(settings.onboarding_step) || 0;
  const [step, setStep] = useState(savedStep >= 0 && savedStep < STEPS.length ? savedStep : 0);

  useEffect(() => {
    if (!open) return;
    const s = STEPS[step];
    go(s.route);
    let timer = null;
    let tries = 0;
    const findTarget = () => {
      if (!s.target) return;
      const el = document.querySelector(`[data-tour="${s.target}"]`);
      if (!el && tries++ < 10) { timer = setTimeout(findTarget, 220); return; }
      if (!el) return;
      el.classList.add('tour-target');
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    };
    timer = setTimeout(findTarget, 220);
    return () => {
      clearTimeout(timer);
      document.querySelectorAll('.tour-target').forEach(el => el.classList.remove('tour-target'));
    };
  }, [open, step]);

  if (!open) return null;
  const current = STEPS[step];
  const Icon = current.icon;
  const move = n => {
    const next = Math.max(0, Math.min(STEPS.length - 1, n));
    setStep(next);
    save({ onboarding_step: next }).catch(() => {});
  };
  const finish = async () => {
    await save({ onboarded: true, onboarding_step: 0 });
    onClose();
    toast('设置好了。挑一个场景开始吧');
  };
  const skip = async () => {
    await save({ onboarded: true, onboarding_step: 0 });
    onClose();
  };

  return (
    <aside className="tour-card" role="dialog" aria-label="新手引导" aria-live="polite">
      <div className="tour-top">
        <span className="tour-icon"><Icon aria-hidden="true" /></span>
        <div className="tour-step-label">第 {step + 1} / {STEPS.length} 步</div>
        <button type="button" className="icon-btn" onClick={skip} aria-label="跳过引导"><LuX /></button>
      </div>
      <div className="tour-dots" aria-hidden="true">
        {STEPS.map((s, i) => <i key={s.key} className={cx(i === step && 'now', i < step && 'done')} />)}
      </div>
      <h2>{current.title}</h2>
      <p>{current.body}</p>
      <div className="tour-actions">
        <Button variant="ghost" onClick={skip}>跳过</Button>
        {step > 0 && <Button variant="ghost" onClick={() => move(step - 1)}>上一步</Button>}
        {step < STEPS.length - 1
          ? <Button variant="primary" icon={<LuArrowRight />} onClick={() => move(step + 1)}>下一步</Button>
          : <Button variant="primary" icon={<LuCheck />} onClick={finish}>开始练习</Button>}
      </div>
    </aside>
  );
}
