"""Development mode: restart the server when Python code changes, rebuild the page when front-end code changes.

Run:  python3 server.py --dev        (or: python3 dev.py)

- Watches the *.py files next to this one; on a change the server process is restarted (about a second).
  If the new code fails to start (a syntax error, say), the error is printed and the next save tries again.
- If frontend/node_modules exists, runs the esbuild watcher, so saving a file in frontend/src rebuilds static/.
- The server it starts runs with PARLEY_DEV=1: open pages reload by themselves when static/ changes
  (a CSS-only change is swapped in without reloading).

Only the Python standard library is used.
"""
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / 'frontend'
POLL = 0.4  # seconds between checks for changed files


def python_files():
    return {p: p.stat().st_mtime_ns for p in ROOT.glob('*.py') if p.is_file()}


def changed(before, after):
    names = sorted({p.name for p in before.keys() ^ after.keys()} |
                   {p.name for p in before.keys() & after.keys() if before[p] != after[p]})
    return names


def stop(proc, name):
    if not proc or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        print(f'[dev] {name}没有及时退出，强制结束。', flush=True)
        proc.kill()
        proc.wait()


def start_server(port):
    env = {**os.environ, 'PARLEY_DEV': '1'}
    return subprocess.Popen([sys.executable, str(ROOT / 'server.py'), '--port', str(port)], cwd=ROOT, env=env)


def start_frontend_watch():
    node = shutil.which('node')
    if not (FRONTEND / 'node_modules').is_dir():
        print('[dev] 没有 frontend/node_modules：改界面代码需要先在 frontend 里运行 npm install。', flush=True)
        return None
    if not node:
        print('[dev] 找不到 node：界面代码改动不会自动打包。', flush=True)
        return None
    print('[dev] 界面代码改动会自动打包（esbuild watch）。', flush=True)
    return subprocess.Popen([node, 'build.mjs', '--watch'], cwd=FRONTEND)


def run(port, frontend=True):
    print(f'[dev] 开发模式：改 .py 文件会自动重启服务，改界面会自动刷新页面。地址 http://127.0.0.1:{port}', flush=True)
    watcher = start_frontend_watch() if frontend else None
    files = python_files()
    server = start_server(port)
    reported_exit = False

    def shutdown(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, shutdown)
    try:
        while True:
            time.sleep(POLL)
            now = python_files()
            names = changed(files, now)
            if names:
                time.sleep(0.15)  # let editors finish writing (some save in two steps)
                now = python_files()
                files = now
                print(f'[dev] {", ".join(names)} 有改动，重新启动服务…', flush=True)
                stop(server, '服务')
                server = start_server(port)
                reported_exit = False
                continue
            code = server.poll()
            if code is not None and not reported_exit:
                reported_exit = True
                print(f'[dev] 服务已退出（代码 {code}）。改好代码保存后会自动再启动。', flush=True)
            if watcher and watcher.poll() is not None:
                print('[dev] 界面自动打包已停止。', flush=True)
                watcher = None
    except KeyboardInterrupt:
        print('\n[dev] 正在停止…', flush=True)
    finally:
        stop(server, '服务')
        stop(watcher, '界面打包')
        print('[dev] 已停止。', flush=True)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Parley development mode (auto restart and reload)')
    parser.add_argument('--port', type=int, default=int(os.environ.get('PARLEY_PORT', 8780)))
    parser.add_argument('--no-frontend', action='store_true', help='do not run the front-end watcher')
    a = parser.parse_args()
    run(a.port, frontend=not a.no_frontend)
