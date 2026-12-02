"""Development process orchestration for the Parley monorepo."""
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
API = REPO / 'apps' / 'api'
API_SRC = API / 'src'
API_PYTHON = API / '.venv' / 'bin' / 'python'
POSIX = os.name == 'posix'


def _spawn(cmd, env):
    """Start a child in its own process group so the whole tree can be stopped."""
    return subprocess.Popen(cmd, cwd=REPO, env=env, start_new_session=POSIX)


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def start_api(port):
    env = {**os.environ, 'PYTHONPATH': str(API_SRC), 'PARLEY_API_PORT': str(port), 'PARLEY_DEV': '1'}
    return _spawn(
        [str(API_PYTHON), '-m', 'uvicorn', 'parley.main:app', '--host', '127.0.0.1', '--port', str(port),
         '--app-dir', str(API_SRC), '--reload', '--reload-dir', str(API_SRC / 'parley')],
        env,
    )


def start_web(port, api_port):
    env = {**os.environ, 'PARLEY_WEB_PORT': str(port), 'PARLEY_API_PORT': str(api_port)}
    return _spawn(
        ['npm', 'run', 'dev', '--workspace', '@parley/web'],
        env,
    )


def wait_health(port, timeout=20):
    deadline = time.time() + timeout
    url = f'http://127.0.0.1:{port}/api/health'
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return True
        except (OSError, urllib.error.URLError):
            time.sleep(0.25)
    return False


def stop(proc, name):
    if not proc or proc.poll() is not None:
        return
    print(f'[dev] 正在停止{name}…', flush=True)
    try:
        if POSIX:
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
        try:
            proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            if POSIX:
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.wait()
    except KeyboardInterrupt:
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=2)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            pass


def run(api_port=8780, web_port=5173, mode='both', with_api=False):
    if POSIX:
        # Editing tools often stop the parent with SIGTERM; route it through the
        # normal cleanup path instead of leaving uvicorn/Vite children behind.
        signal.signal(signal.SIGTERM, _interrupt)
    api = web = None
    try:
        if mode in ('both', 'api') or with_api:
            api = start_api(api_port)
            if not wait_health(api_port):
                print(f'[dev] 后端没有在 {api_port} 启动，请检查上面的错误。', flush=True)
                return 1
            print(f'[dev] API: http://127.0.0.1:{api_port}', flush=True)
        if mode in ('both', 'web'):
            web = start_web(web_port, api_port)
            print(f'[dev] Web: http://127.0.0.1:{web_port}', flush=True)
            if mode == 'web' and not with_api:
                print(f'[dev] 前端代理目标: http://127.0.0.1:{api_port}（需要后端已启动）', flush=True)
        while True:
            time.sleep(0.5)
            if api and api.poll() is not None:
                print(f'[dev] API 已退出（代码 {api.returncode}）。', flush=True)
                return api.returncode or 1
            if web and web.poll() is not None:
                print(f'[dev] Web 已退出（代码 {web.returncode}）。', flush=True)
                return web.returncode or 1
    except KeyboardInterrupt:
        print('\n[dev] 正在停止…', flush=True)
        return 0
    finally:
        stop(web, '前端')
        stop(api, '后端')
