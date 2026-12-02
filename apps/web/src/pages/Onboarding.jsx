import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  LuArrowRight, LuCheck, LuKeyRound, LuNotebookPen, LuRotateCcw, LuSparkles, LuUserRound, LuX,
} from 'react-icons/lu';
import { useSettings } from '../lib/settings.js';
import { Button, useToast } from '@parley/ui';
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
  { key: 'review', route: '#review', target: 'review', optional: true, icon: LuRotateCcw,
    title: '到期内容会在这里回来', body: '复习页把生词、句子和全部到期内容分开。答完后按记忆程度评分，间隔会按你的选择自动安排。' },
  { key: 'notebook', route: '#notebook', target: 'notebook', optional: true, icon: LuNotebookPen,
    title: '生词和生句都收进笔记本', body: '查词时可以加入生词本；对话里的好句子和带纠正的错句也能一键收藏。搜索和分页都在服务端完成。' },
];

const GAP = 22;
const MARGIN = 12;
const SAFE = 20;

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function placeCard(target, card) {
  const r = target.getBoundingClientRect();
  const width = card.offsetWidth;
  const height = card.offsetHeight;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const maxX = Math.max(MARGIN, vw - width - MARGIN);
  const maxY = Math.max(MARGIN, vh - height - MARGIN);
  const candidates = [
    { side: 'right', x: r.right + GAP, y: r.top + r.height / 2 - height / 2 },
    { side: 'left', x: r.left - GAP - width, y: r.top + r.height / 2 - height / 2 },
    { side: 'bottom', x: r.left + r.width / 2 - width / 2, y: r.bottom + GAP },
    { side: 'top', x: r.left + r.width / 2 - width / 2, y: r.top - GAP - height },
  ];
  const clear = (x, y) => !(
    x < r.right + SAFE && x + width > r.left - SAFE
    && y < r.bottom + SAFE && y + height > r.top - SAFE
  );
  const inside = (x, y) => x >= MARGIN && y >= MARGIN && x <= maxX && y <= maxY;
  const best = candidates.find(c => inside(c.x, c.y) && clear(c.x, c.y));
  if (best) return { side: best.side, left: best.x, top: best.y };

  const clamped = candidates
    .map(c => ({ ...c, x: clamp(c.x, MARGIN, maxX), y: clamp(c.y, MARGIN, maxY) }))
    .filter(c => clear(c.x, c.y));
  if (clamped.length) {
    const pick = clamped.reduce((a, b) => (a.x + a.y <= b.x + b.y ? a : b));
    return { side: pick.side, left: pick.x, top: pick.y };
  }

  const room = {
    right: vw - r.right - MARGIN,
    left: r.left - MARGIN,
    bottom: vh - r.bottom - MARGIN,
    top: r.top - MARGIN,
  };
  const side = Object.entries(room).sort((a, b) => b[1] - a[1])[0][0];
  const fallback = candidates.find(c => c.side === side);
  return { side, left: clamp(fallback.x, MARGIN, maxX), top: clamp(fallback.y, MARGIN, maxY) };
}

export default function Onboarding({ open, onClose }) {
  const { settings, save } = useSettings();
  const toast = useToast();
  const savedStep = Number(settings.onboarding_step) || 0;
  const [step, setStep] = useState(savedStep >= 0 && savedStep < STEPS.length ? savedStep : 0);
  const [targetEl, setTargetEl] = useState(null);
  const [pos, setPos] = useState(null);
  const cardRef = useRef(null);

  useEffect(() => {
    if (!open) return;
    const s = STEPS[step];
    setTargetEl(null);
    setPos(null);
    go(s.route);
    let timer = null;
    let tries = 0;
    let live = true;
    const findTarget = () => {
      if (!live) return;
      if (!s.target) return;
      document.querySelectorAll('.tour-target').forEach(el => el.classList.remove('tour-target'));
      const el = document.querySelector(`[data-tour="${s.target}"]`);
      if (!el && tries++ < 30) { timer = setTimeout(findTarget, 180); return; }
      if (!el) {
        if (s.optional) {
          if (step + 1 < STEPS.length) {
            setStep(step + 1);
            save({ onboarding_step: step + 1 }).catch(() => {});
          } else {
            save({ onboarded: true, onboarding_step: 0 }).catch(() => {});
            onClose();
          }
        }
        return;
      }
      el.classList.add('tour-target');
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      setTargetEl(el);
    };
    timer = setTimeout(findTarget, 180);
    return () => {
      live = false;
      clearTimeout(timer);
      document.querySelectorAll('.tour-target').forEach(el => el.classList.remove('tour-target'));
    };
  }, [open, step]); // eslint-disable-line react-hooks/exhaustive-deps

  useLayoutEffect(() => {
    if (!open || !targetEl) return;
    const card = cardRef.current;
    if (!card) return;
    let frame = 0;
    const place = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (!cardRef.current) return;
        setPos(placeCard(targetEl, cardRef.current));
      });
    };
    place();
    const ro = new ResizeObserver(place);
    ro.observe(card);
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => {
      cancelAnimationFrame(frame);
      ro.disconnect();
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
    };
  }, [open, step, targetEl]);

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
  const cardStyle = pos
    ? { left: pos.left, top: pos.top, right: 'auto', bottom: 'auto' }
    : targetEl ? { visibility: 'hidden' } : undefined;

  return (
    <aside ref={cardRef} className="tour-card" role="dialog" aria-label="新手引导" aria-live="polite"
      data-side={pos?.side} style={cardStyle}>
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
