"""The `./parley` command."""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
API = REPO / 'apps' / 'api'
WEB = REPO / 'apps' / 'web'
DIST = WEB / 'dist'
API_SRC = API / 'src'
API_VENV = API / '.venv'
API_PYTHON = API_VENV / 'bin' / 'python'


def call(cmd, cwd=REPO, env=None):
    print('$ ' + ' '.join(str(x) for x in cmd), flush=True)
    return subprocess.call([str(x) for x in cmd], cwd=cwd, env=env)


def require_node():
    if not shutil.which('node') or not shutil.which('npm'):
        raise SystemExit('找不到 Node.js / npm。开发界面需要 Node 18 或更新版本。')
    if not (REPO / 'node_modules').is_dir():
        raise SystemExit('还没有安装前端依赖。请先在仓库根目录运行：npm install')


def require_api():
    if not API_PYTHON.is_file():
        raise SystemExit('还没有安装后端依赖。请先运行：./parley setup')
    code = subprocess.call([str(API_PYTHON), '-c', 'import fastapi, uvicorn'], cwd=REPO)
    if code:
        raise SystemExit('Python 环境里缺少 FastAPI 或 Uvicorn。请运行：./parley setup')


def api_env(extra=None):
    env = {**os.environ, 'PYTHONPATH': str(API_SRC)}
    if extra:
        env.update(extra)
    return env


def command_setup(args):
    if not API_VENV.is_dir():
        print('$ 创建 apps/api/.venv')
        code = call([sys.executable, '-m', 'venv', str(API_VENV)])
        if code:
            return code
    return call([str(API_PYTHON), '-m', 'pip', 'install', '-e', f'{API}[dev]'])


def command_dev(args):
    if args.target in ('both', 'web') or args.with_api:
        require_node()
    if args.target in ('both', 'api') or args.with_api:
        require_api()
    from dev import run
    return run(args.api_port, args.web_port, args.target, args.with_api)


def command_start(args):
    if not (DIST / 'index.html').is_file():
        raise SystemExit('还没有前端构建产物。请先运行：./parley build')
    require_api()
    return call([str(API_PYTHON), '-m', 'uvicorn', 'parley.main:app', '--host', '127.0.0.1',
                 '--port', str(args.port), '--app-dir', str(API_SRC)], env=api_env())


def command_reset_password(args):
    require_api()
    return call([str(API_PYTHON), '-m', 'parley', 'reset-password', args.username], env=api_env())


def command_build(args):
    require_node()
    return call(['npm', 'run', 'build', '--workspace', '@parley/web'])


def command_test(args):
    if args.target in ('all', 'web'):
        code = command_build(args)
        if code:
            return code
        if args.target == 'web':
            print('前端没有单元测试；构建已通过。')
            return 0
    require_api()
    return call([str(API_PYTHON), '-m', 'pytest', str(API / 'tests'), '-q'], cwd=API, env=api_env())


def command_package(args):
    code = command_build(args)
    if code:
        return code
    require_api()
    code = call([str(API_PYTHON), '-m', 'pytest', str(API / 'tests'), '-q'], cwd=API, env=api_env())
    if code:
        return code
    from package import make_zip
    make_zip(args.output)
    return 0


def command_doctor(args):
    from doctor import run
    return run()


def command_clean(args):
    targets = [DIST, REPO / 'dist']
    for path in targets:
        if path.exists():
            shutil.rmtree(path)
            print(f'已删除 {path}')
    for path in list(REPO.rglob('__pycache__')):
        shutil.rmtree(path, ignore_errors=True)
    for path in list(REPO.rglob('*.pyc')):
        path.unlink(missing_ok=True)
    for path in list(REPO.rglob('*.egg-info')):
        shutil.rmtree(path, ignore_errors=True)
    if args.deps and (REPO / 'node_modules').exists():
        shutil.rmtree(REPO / 'node_modules')
        print('已删除 node_modules')
    if args.api_deps and API_VENV.exists():
        shutil.rmtree(API_VENV)
        print('已删除 apps/api/.venv')
    if not args.keep_data:
        print('data/ 未改动。')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog='parley', description='Parley 本地开发工具')
    parser.add_argument('--version', action='version', version='Parley 1.0')
    subs = parser.add_subparsers(dest='command', required=True)

    setup = subs.add_parser('setup', help='安装后端 Python 依赖')
    setup.set_defaults(func=command_setup)

    dev = subs.add_parser('dev', help='启动开发模式')
    dev.add_argument('target', nargs='?', choices=('both', 'api', 'web'), default='both')
    dev.add_argument('--api-port', type=int, default=8780)
    dev.add_argument('--web-port', type=int, default=5173)
    dev.add_argument('--with-api', action='store_true', help='只开发前端时也启动后端')
    dev.set_defaults(func=command_dev)

    start = subs.add_parser('start', help='生产模式启动')
    start.add_argument('--port', type=int, default=8780)
    start.set_defaults(func=command_start)

    reset = subs.add_parser('reset-password', help='重置账户密码')
    reset.add_argument('username')
    reset.set_defaults(func=command_reset_password)

    build = subs.add_parser('build', help='构建前端')
    build.set_defaults(func=command_build)

    test = subs.add_parser('test', help='运行测试')
    test.add_argument('target', nargs='?', choices=('all', 'api', 'web'), default='all')
    test.set_defaults(func=command_test)

    package = subs.add_parser('package', help='构建并生成 zip')
    package.add_argument('--output')
    package.set_defaults(func=command_package)

    doctor = subs.add_parser('doctor', help='检查开发环境')
    doctor.set_defaults(func=command_doctor)

    clean = subs.add_parser('clean', help='清理构建产物')
    clean.add_argument('--deps', action='store_true', help='同时删除 node_modules')
    clean.add_argument('--api-deps', action='store_true', help='同时删除 apps/api/.venv')
    clean.add_argument('--keep-data', action='store_true', help=argparse.SUPPRESS)
    clean.set_defaults(func=command_clean)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print('\n已停止。')
        return 130
