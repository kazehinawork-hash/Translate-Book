import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
for _sub in (
    "scripts",
    "scripts/output",
    "scripts/process",
    "scripts/common",
    "scripts/extract",
    "scripts/qa",
    "scripts/audiobook",
):
    _p = str(_ROOT / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)


@pytest.fixture(scope='module')
def epub_test_output(tmp_path_factory):
    """Tạo file .epub từ bản sao tạm của test_input.md bằng make_epub.py.

    Không bao giờ chạy trực tiếp trên file mẫu trong tests/test_epub_data/.
    Skip toàn bộ module test_make_epub nếu pandoc chưa cài.
    """
    if shutil.which('pandoc') is None:
        pytest.skip('pandoc chưa được cài đặt — bỏ qua test EPUB')

    test_data = Path(__file__).parent / 'test_epub_data'
    work_dir = tmp_path_factory.mktemp('epub_test')
    shutil.copytree(test_data, work_dir, dirs_exist_ok=True)
    input_md = work_dir / 'test_input.md'
    output_epub = work_dir / 'test_input.epub'

    if output_epub.exists():
        output_epub.unlink()

    make_epub = _ROOT / 'scripts' / 'output' / 'make_epub.py'
    result = subprocess.run(
        [sys.executable, str(make_epub),
         str(input_md), '--title', 'Test Book', '--author', 'Test Author'],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    if result.returncode != 0:
        stderr = result.stderr.strip()
        pytest.fail(f'make_epub.py thất bại (mã {result.returncode}): {stderr}')

    yield output_epub
