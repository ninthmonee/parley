"""Small environment diagnostic for Parley."""
import os
import shutil
import socket
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
API = REPO / 'apps' / 'api'
WEB = REPO / 'apps' / 'web'
API_SRC = API / 'src'
API_PYTHON = API / '.venv' / 'bin' / 'python'


def port_status(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(('127.0.0.1', port))
            return '可用', True
        except PermissionError:
            return '无法检查（权限不足）', True
        except OSError:
            return '被占用', False


def run():
    ok = True
    checks = []
    checks.append(('Python', sys.version.split()[0], sys.version_info >= (3, 9)))
    checks.append(('Node', shutil.which('node') or '未安装', bool(shutil.which('node'))))
    checks.append(('npm', shutil.which('npm') or '未安装', bool(shutil.which('npm'))))
    api_ok = False
    if API_PYTHON.is_file():
        api_ok = os.system(f'"{API_PYTHON}" -c "import fastapi, uvicorn" >/dev/null 2>&1') == 0
    checks.append(('FastAPI', str(API_PYTHON), api_ok))
    checks.append(('前端依赖', str(WEB / 'node_modules'), (REPO / 'node_modules').is_dir()))
    checks.append(('前端构建', str(WEB / 'dist'), (WEB / 'dist' / 'index.html').is_file()))
    data = Path(os.environ.get('PARLEY_DATA_DIR') or REPO / 'data')
    checks.append(('数据目录', str(data), data.is_dir() or data.parent.is_dir()))
    for port in (8780, 5173):
        status, available = port_status(port)
        checks.append((f'端口 {port}', status, available))

    print('Parley 环境检查\n')
    for name, value, good in checks:
        mark = '✓' if good else '!'
        print(f'  {mark} {name}: {value}')
        ok = ok and good
    print()
    if not (REPO / 'node_modules').is_dir():
        print('提示：首次开发前在仓库根目录运行 npm install。')
    if not api_ok:
        print('提示：运行 ./parley setup 创建 Python 环境并安装 FastAPI。')
    if not (WEB / 'dist' / 'index.html').is_file():
        print('提示：运行 ./parley build 生成前端产物。')
    print('结论：可以开始。' if ok else '结论：还有项目需要处理，见上面的 ! 标记。')
    return 0 if ok else 1
