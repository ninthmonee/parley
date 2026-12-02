import { useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { api } from '../lib/api.js';
import { Button, TextField } from '@parley/ui';

/* Sign in / create an account. Accounts and data stay on this computer. */
export default function Auth({ hasUsers, onDone }) {
  const [mode, setMode] = useState(hasUsers ? 'login' : 'register');
  const [form, setForm] = useState({ username: '', password: '', confirm: '', display_name: '' });
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const register = mode === 'register';
  const set = k => e => { setForm(f => ({ ...f, [k]: e.target.value })); setError(null); };

  const submit = async e => {
    e.preventDefault();
    if (register && form.password !== form.confirm) return setError('两次输入的密码不一样');
    setBusy(true); setError(null);
    try {
      const out = await api(register ? '/api/auth/register' : '/api/auth/login',
        { username: form.username, password: form.password, ...(register ? { display_name: form.display_name } : {}) });
      onDone(out.user);
    } catch (err) { setError(err.message); setBusy(false); }
  };

  return (
    <div className="auth">
      <motion.div className="auth-card" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}>
        <div className="auth-mark">Parley</div>
        <h1>{register ? '创建账户' : '登录'}</h1>
        <p className="deck">
          {register
            ? (hasUsers ? '每个账户有自己的练习记录、笔记本和设置。' : '这是这台电脑上的第一个账户，之前的练习记录会归到这个账户下。')
            : '欢迎回来，继续今天的排练。'}
        </p>
        <form onSubmit={submit} className="auth-form">
          <TextField label="用户名" autoComplete="username" autoFocus value={form.username} onChange={set('username')} placeholder="例如 tianye" />
          <AnimatePresence initial={false}>
            {register && (
              <motion.div key="dn" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }} style={{ overflow: 'hidden' }}>
                <TextField label="怎么称呼你（可选）" value={form.display_name} onChange={set('display_name')} placeholder="显示在左下角" />
              </motion.div>
            )}
          </AnimatePresence>
          <TextField label="密码" type="password" autoComplete={register ? 'new-password' : 'current-password'} value={form.password} onChange={set('password')}
            hint={register ? '至少 6 位' : undefined} />
          <AnimatePresence initial={false}>
            {register && (
              <motion.div key="cf" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }} style={{ overflow: 'hidden' }}>
                <TextField label="再输一次密码" type="password" autoComplete="new-password" value={form.confirm} onChange={set('confirm')} />
              </motion.div>
            )}
          </AnimatePresence>
          {error && <p className="error-text auth-error" role="alert">{error}</p>}
          <Button type="submit" variant="primary" size="lg" loading={busy} disabled={!form.username.trim() || !form.password}>
            {register ? '创建并进入' : '登录'}
          </Button>
        </form>
        <p className="auth-switch">
          {register ? '已经有账户了？' : '还没有账户？'}
          <button type="button" className="linklike" onClick={() => { setMode(register ? 'login' : 'register'); setError(null); }}>
            {register ? '去登录' : '创建一个'}
          </button>
        </p>
        <p className="auth-note">账户和练习数据只保存在这台电脑上。模型和语音的 API 设置所有账户共用。</p>
      </motion.div>
    </div>
  );
}
