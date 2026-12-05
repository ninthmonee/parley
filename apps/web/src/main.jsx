import './styles.css';
import './styles/native.css';
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Command } from 'cmdk';
import { AnimatePresence, motion, MotionConfig } from 'motion/react';
import {
  LuArrowRight, LuBookOpenCheck, LuChartColumn, LuCommand, LuGauge, LuHistory, LuLogOut, LuNotebookPen, LuRotateCcw, LuSearch, LuSettings, LuSun,
} from 'react-icons/lu';
import { api, useQuery, invalidate, resetQueries } from './lib/api.js';
import { AuthCtx, useAuth } from './lib/auth.js';
import { Voice, setVoiceSettings, unlockAudio } from './lib/voice.js';
import { Avatar, CelebrationHost, Kbd, LoadingPanel, Popover, Spinner, Toaster, toast } from '@parley/ui';
import { cx, go, useMobile } from './lib/util.jsx';
import { SettingsCtx, useSettings } from './lib/settings.js';
import { applyTheme, bootTheme } from './lib/theme.js';
import { LOCAL, NATIVE } from './local/mode.js';

bootTheme();

const Onboarding = lazy(() => import('./pages/Onboarding.jsx'));
const Auth = lazy(() => import('./pages/Auth.jsx'));
const Today = lazy(() => import('./pages/Today.jsx'));
const Scene = lazy(() => import('./pages/Scene.jsx'));
const Debrief = lazy(() => import('./pages/Debrief.jsx'));
const Review = lazy(() => import('./pages/Review.jsx'));
const Notebook = lazy(() => import('./pages/Notebook.jsx'));
const History = lazy(() => import('./pages/History.jsx'));
const Insights = lazy(() => import('./pages/Insights.jsx'));
const Usage = lazy(() => import('./pages/Usage.jsx'));
const Settings = lazy(() => import('./pages/Settings.jsx'));
const Grammar = lazy(() => import('./pages/Grammar.jsx').then(m => ({ default: m.Grammar })));
const Topic = lazy(() => import('./pages/Grammar.jsx').then(m => ({ default: m.Topic })));
const Drill = lazy(() => import('./pages/Grammar.jsx').then(m => ({ default: m.Drill })));
const Series = lazy(() => import('./pages/Series.jsx'));

const PageFallback = () => (
  <div className="page-loading">
    <LoadingPanel label="正在打开页面…" />
  </div>
);

function SettingsProvider({ children }) {
  const { data, error, reload } = useQuery('/api/settings');
  const [local, setLocal] = useState(null);
  const saveQueue = useRef(Promise.resolve());
  useEffect(() => { if (data) { setLocal(data); setVoiceSettings(data); } }, [data]);
  useEffect(() => { if (local) applyTheme(local.theme || 'paper', local.theme_custom || null); }, [local?.theme, local?.theme_custom]);
  useEffect(() => { Voice.onError = msg => toast(msg, { tone: 'warn' }); }, []);
  const save = useCallback(patch => {
    setLocal(s => { const n = { ...s, ...patch }; setVoiceSettings(n); return n; });
    const run = saveQueue.current.then(() => api('/api/settings', patch)).then(out => {
      setLocal(out); setVoiceSettings(out);
      return out;
    });
    saveQueue.current = run.catch(() => {});
    return run;
  }, []);
  if (error) return <div className="boot"><p>{error.message}</p><button className="btn secondary" onClick={reload}>重试</button></div>;
  if (!local) return <div className="boot"><span className="boot-mark">Parley</span><Spinner /></div>;
  return <SettingsCtx.Provider value={{ settings: local, save, reload }}>{children}</SettingsCtx.Provider>;
}

/* ---------- routing */
function useRoute() {
  const parse = () => { const [name, arg] = (location.hash.slice(1) || 'today').split('/'); return { name, arg }; };
  const [route, setRoute] = useState(parse);
  useEffect(() => {
    let prev = parse().name;
    const on = () => {
      const next = parse();
      setRoute(next); Voice.stop(); Voice.fast = false;
      if (next.name !== prev || !SAME_PAGE.has(next.name)) window.scrollTo(0, 0);
      prev = next.name;
    };
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return route;
}

/* Pages whose hash argument is a tab or overlay, not a different document: switching keeps the page mounted. */
const SAME_PAGE = new Set(['today', 'settings']);

const NAV = [
  { key: 'today', label: '今日', icon: LuSun, also: ['scene', 'debrief', 'series'] },
  { key: 'grammar', label: '语法', icon: LuBookOpenCheck, also: ['topic', 'drill'] },
  { key: 'review', label: '复习', icon: LuRotateCcw },
  { key: 'notebook', label: '笔记本', icon: LuNotebookPen },
  { key: 'history', label: '记录', icon: LuHistory },
  { key: 'insights', label: '进步', icon: LuChartColumn },
  { key: 'usage', label: '用量', icon: LuGauge, phone: false }, // phones reach it from 进步 and ⌘K
];
const isActive = (n, route) => n.key === route.name || n.also?.includes(route.name);

function Rail({ route, onPalette }) {
  const { data: review } = useQuery('/api/review');
  const due = review?.total || 0;
  return (
    <aside className="rail">
      <a className="wordmark" href="#today">
        <span>Parley</span>
        <small>每日沟通排练</small>
      </a>
      <button className="palette-trigger" onClick={onPalette}><LuSearch /><span>搜索或跳转</span><Kbd>⌘K</Kbd></button>
      <nav aria-label="主导航">
        {NAV.map(n => {
          const on = isActive(n, route);
          return (
            <a key={n.key} href={'#' + n.key} className={cx(on && 'active')} aria-current={on ? 'page' : undefined}>
              {on && <motion.span layoutId="rail-ind" className="rail-ind" transition={{ type: 'spring', stiffness: 500, damping: 40 }} />}
              <n.icon aria-hidden="true" />{n.label}
              {n.key === 'review' && due > 0 && <b className="badge">{due}</b>}
            </a>
          );
        })}
      </nav>
      <div className="rail-foot">
        <a href="#settings" className={cx('rail-settings', route.name === 'settings' && 'active')}><LuSettings aria-hidden="true" />设置</a>
        {!LOCAL && <AccountChip />}
      </div>
    </aside>
  );
}

function AccountChip() {
  const { user, logout } = useAuth();
  return (
    <Popover title="账户" className="account-pop" placement="bottom-start"
      trigger={p => (
        <button {...p} type="button" className="account-chip" aria-label="账户">
          <Avatar name={user.display_name} size={26} /><span>{user.display_name}</span>
        </button>
      )}>
      {({ close }) => (
        <div className="account-menu">
          <div className="account-who"><strong>{user.display_name}</strong><small>@{user.username}</small></div>
          <button type="button" onClick={() => { close(); logout(); }}><LuLogOut />退出登录</button>
        </div>
      )}
    </Popover>
  );
}

/* Phone: slim masthead on top, tab bar at the bottom. */
function MobileBars({ route, onPalette }) {
  return (
    <>
      <header className="masthead">
        <a className="wordmark" href="#today"><span>Parley</span></a>
        <div className="row gap-xs">
          <button className="icon-btn" aria-label="搜索" onClick={onPalette}><LuSearch /></button>
          <a className="icon-btn" aria-label="设置" href="#settings"><LuSettings /></a>
        </div>
      </header>
      <nav className="tabbar" aria-label="主导航">
        {NAV.filter(n => n.phone !== false).map(n => {
          const on = isActive(n, route);
          return (
            <a key={n.key} href={'#' + n.key} className={cx(on && 'active')} aria-current={on ? 'page' : undefined}>
              {on && <motion.span layoutId="tab-ind" className="tabbar-ind" transition={{ type: 'spring', stiffness: 500, damping: 40 }} />}
              <n.icon aria-hidden="true" /><span>{n.label}</span>
            </a>
          );
        })}
      </nav>
    </>
  );
}

/* ---------- ⌘K command palette (cmdk) */
function PaletteItem({ value, label, sub, onSelect, run }) {
  return (
    <Command.Item value={value} onSelect={() => run(onSelect)} className="palette-item">
      <span>{label}</span>{sub && <small>{sub}</small>}<LuArrowRight className="palette-go" aria-hidden="true" />
    </Command.Item>
  );
}

function CommandPalette({ open, onClose }) {
  const { logout } = useAuth();
  const [q, setQ] = useState('');
  const { data: today } = useQuery(open ? '/api/today' : null);
  const { data: grammar } = useQuery(open ? '/api/grammar' : null);
  const run = fn => { fn(); onClose(); setQ(''); };
  return (
    <Command.Dialog open={open} onOpenChange={o => { if (!o) { onClose(); setQ(''); } }} label="命令面板"
      overlayClassName="modal-backdrop palette-overlay" contentClassName="palette" loop>
      <div className="palette-input"><LuCommand aria-hidden="true" />
        <Command.Input value={q} onValueChange={setQ} placeholder="跳转页面、开始场景、打开语法专题…" />
        <Kbd>Esc</Kbd>
      </div>
      <Command.List className="palette-list">
        <Command.Empty className="palette-empty">没有匹配的结果</Command.Empty>
        <Command.Group heading="页面">
          {NAV.map(n => <PaletteItem run={run} key={n.key} value={'page ' + n.key + ' ' + n.label} label={n.label} onSelect={() => go('#' + n.key)} />)}
          <PaletteItem run={run} value="page settings 设置" label="设置" onSelect={() => go('#settings')} />
          <PaletteItem run={run} value="page series 连续剧" label="连续剧" onSelect={() => go('#series')} />
        </Command.Group>
        <Command.Group heading="练习">
          <PaletteItem run={run} value="mix 综合练习 grammar drill" label="综合练习（8 题）" sub="Grammar mix" onSelect={() => go('#grammar/mix')} />
          <PaletteItem run={run} value="review 复习 热身" label="开始复习" onSelect={() => go('#review')} />
        </Command.Group>
        {!LOCAL && (
          <Command.Group heading="账户">
            <PaletteItem run={run} value="logout 退出登录 sign out 切换账户" label="退出登录" onSelect={logout} />
          </Command.Group>
        )}
        {today?.scenarios?.length > 0 && (
          <Command.Group heading="今天的场景">
            {today.scenarios.map(s => <PaletteItem run={run} key={s.id} value={'scene ' + s.id + ' ' + s.title_zh + ' ' + s.title} label={s.title_zh} sub={s.title} onSelect={() => go('#today/' + s.id)} />)}
          </Command.Group>
        )}
        {q.trim() && grammar?.topics?.length > 0 && (
          <Command.Group heading="语法专题">
            {grammar.topics.map(t => <PaletteItem run={run} key={t.key} value={'topic ' + t.key + ' ' + t.title_zh + ' ' + t.title_en} label={t.title_zh} sub={t.title_en} onSelect={() => go('#topic/' + t.key)} />)}
          </Command.Group>
        )}
      </Command.List>
    </Command.Dialog>
  );
}

function Router({ route }) {
  const { name, arg } = route;
  let page;
  switch (name) {
    case 'scene': page = <Scene key={arg} id={arg} />; break;
    case 'debrief': page = <Debrief key={arg} id={arg} />; break;
    case 'review': page = <Review />; break;
    case 'notebook': page = <Notebook />; break;
    case 'history': page = <History />; break;
    case 'insights': page = <Insights />; break;
    case 'usage': page = <Usage />; break;
    case 'settings': page = <Settings tab={arg} />; break;
    case 'grammar': page = arg === 'mix' ? <Drill key="mix" start="mix" /> : <Grammar />; break;
    case 'topic': page = <Topic key={arg} topicKey={arg} />; break;
    case 'drill': page = <Drill key={arg} id={arg} />; break;
    case 'series': page = <Series key={arg || 'active'} id={arg} />; break;
    default: page = <Today preview={name === 'today' ? arg : undefined} />;
  }
  return <Suspense fallback={<PageFallback />}>{page}</Suspense>;
}

function Shell() {
  const route = useRoute();
  const mobile = useMobile();
  const { settings } = useSettings();
  const [palette, setPalette] = useState(false);
  const skipTour = NATIVE || mobile;
  const [onboard, setOnboard] = useState(() => !settings.onboarded && !skipTour);
  const immersive = route.name === 'scene';
  useEffect(() => {
    const on = e => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setPalette(p => !p); }
    };
    const unlock = () => unlockAudio();
    window.addEventListener('keydown', on);
    window.addEventListener('pointerdown', unlock, { once: true });
    return () => { window.removeEventListener('keydown', on); window.removeEventListener('pointerdown', unlock); };
  }, []);
  useEffect(() => { invalidate('/api/review'); }, [route.name]);
  useEffect(() => {
    // Back from the background: the day may have changed and reviews come due.
    const resume = () => invalidate('/api/today', '/api/review');
    window.addEventListener('parley:resume', resume);
    return () => window.removeEventListener('parley:resume', resume);
  }, []);
  useEffect(() => { document.documentElement.dataset.mode = immersive ? 'stage' : 'paper'; }, [immersive]);
  useEffect(() => {
    if (skipTour) setOnboard(false);
  }, [skipTour]);
  // Today's scene preview is an overlay on the Today page, so it shouldn't re-animate the page.
  const pageKey = SAME_PAGE.has(route.name) ? route.name : route.name + (route.arg || '');
  return (
    <>
      {!immersive && (mobile ? <MobileBars route={route} onPalette={() => setPalette(true)} /> : <Rail route={route} onPalette={() => setPalette(true)} />)}
      <main id="app" className={cx(immersive && 'immersive')}>
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={pageKey} className="page-frame"
            initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            transition={{ duration: 0.16, ease: 'easeOut' }}>
            <Router route={route} />
          </motion.div>
        </AnimatePresence>
      </main>
      <CommandPalette open={palette} onClose={() => setPalette(false)} />
      {onboard && <Suspense fallback={null}><Onboarding open onClose={() => setOnboard(false)} /></Suspense>}
    </>
  );
}

/* Nothing but the sign-in page until someone is signed in; each account gets a fresh app state. */
function AuthGate() {
  const [state, setState] = useState(null); // { user, has_users }
  const load = useCallback(() => api('/api/auth/me').then(setState).catch(err => setState({ error: err })), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const out = () => { resetQueries(); Voice.stop(); setState(s => ({ ...(s || {}), user: null, has_users: true })); };
    window.addEventListener('parley:signed-out', out);
    return () => window.removeEventListener('parley:signed-out', out);
  }, []);
  const logout = useCallback(async () => {
    try { await api('/api/auth/logout', {}); } catch { /* signed out locally anyway */ }
    resetQueries(); Voice.stop();
    setState({ user: null, has_users: true });
    if (location.hash) history.replaceState(null, '', location.pathname);
  }, []);
  if (!state) return <div className="boot"><span className="boot-mark">Parley</span><Spinner /></div>;
  if (state.error) return <div className="boot"><p>{state.error.message}</p><button className="btn secondary" onClick={load}>重试</button></div>;
  if (!state.user) {
    return (
      <Suspense fallback={<div className="boot"><span className="boot-mark">Parley</span><Spinner /></div>}>
        <Auth hasUsers={state.has_users} onDone={user => {
          resetQueries();
          setState({ user, has_users: true });
          if (user.migrated) toast('之前的练习记录已经归到这个账户下了');
        }} />
      </Suspense>
    );
  }
  return (
    <AuthCtx.Provider value={{ user: state.user, logout }}>
      <SettingsProvider key={state.user.id}><Shell /></SettingsProvider>
    </AuthCtx.Provider>
  );
}

function App() {
  return (
    <MotionConfig reducedMotion="user">
      <AuthGate />
      <Toaster />
      <CelebrationHost />
    </MotionConfig>
  );
}

/* The phone app (and `npm run dev:mobile`) runs the whole back end in the page first. */
async function boot() {
  if (LOCAL) {
    try {
      const { startLocal } = await import('./local/host.js');
      await startLocal();
    } catch (err) {
      document.getElementById('root').innerHTML = `<div class="boot"><p>本地数据打不开：${String(err?.message || err)}</p></div>`;
      if (NATIVE) import('./local/native.js').then(m => m.hideSplash());
      return;
    }
  }
  if (NATIVE) {
    const native = await import('./local/native.js');
    await native.setupNative(Voice);
    requestAnimationFrame(() => requestAnimationFrame(native.hideSplash));
  }
  Voice.load();
  createRoot(document.getElementById('root')).render(<App />);
}
boot();
