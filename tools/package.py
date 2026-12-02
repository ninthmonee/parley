"""Create a clean, UTF-8 zip for local distribution."""
import os
import zipfile
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKIP_DIRS = {
    'data', 'node_modules', '__pycache__', '.git', '.venv', 'venv',
    '.pytest_cache', '.mypy_cache', '.ruff_cache', '.tox', '.nox', 'htmlcov',
}
SKIP_FILES = {'.DS_Store'}


def make_zip(output=None):
    if not (REPO / 'apps' / 'web' / 'dist' / 'index.html').is_file():
        raise SystemExit('前端还没有构建，请先运行 ./parley build')
    output = Path(output) if output else REPO / 'dist' / f'parley-{date.today().isoformat()}.zip'
    output.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for dirpath, dirnames, filenames in os.walk(REPO):
            rel_dir = Path(dirpath).relative_to(REPO)
            if rel_dir.parts and rel_dir.parts[0] == 'dist':
                dirnames[:] = []
                continue
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in SKIP_DIRS and not d.endswith('.egg-info')
            )
            if rel_dir != Path('.'):
                info = zipfile.ZipInfo('parley/' + rel_dir.as_posix() + '/')
                info.external_attr = (0o755 & 0xFFFF) << 16
                archive.writestr(info, b'')
            for name in sorted(filenames):
                if name in SKIP_FILES or name.endswith('.pyc'):
                    continue
                src = Path(dirpath) / name
                info = zipfile.ZipInfo.from_file(src, 'parley/' + src.relative_to(REPO).as_posix())
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(src, 'rb') as handle:
                    archive.writestr(info, handle.read())
                count += 1
    print(f'已生成 {output}（{count} 个文件，{output.stat().st_size / 1024:.0f} KB）')
    return output
