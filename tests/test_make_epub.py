import hashlib
import re
import shutil
import subprocess
import sys
import pytest
from pathlib import Path


class TestEpub:
    @pytest.fixture(autouse=True)
    def _setup(self, epub_test_output: Path):
        self.epub_path = epub_test_output

    def test_epub_file_exists(self):
        assert self.epub_path.exists(), f'EPUB file not found: {self.epub_path}'

    def test_epub_readable(self):
        from ebooklib import epub
        book = epub.read_epub(str(self.epub_path))
        titles = book.get_metadata('DC', 'title')
        assert any('Test Book' in str(t) for t in titles), f'Title not found: {titles}'

    def test_epub_contains_html_classes(self):
        from ebooklib import epub
        book = epub.read_epub(str(self.epub_path))
        found_classes = False
        for item in book.get_items():
            if item.get_type() == 9:
                content = item.get_content().decode('utf-8')
                if 'tri-block' in content or 'bi-block' in content:
                    found_classes = True
                    break
        assert found_classes, 'No HTML block classes (tri-block/bi-block) found in any document'

    def test_epub_has_vi_class(self):
        from ebooklib import epub
        book = epub.read_epub(str(self.epub_path))
        found_vi = False
        for item in book.get_items():
            if item.get_type() == 9:
                content = item.get_content().decode('utf-8')
                if 'class="vi"' in content:
                    found_vi = True
                    break
        assert found_vi, 'No HTML .vi class found in any document'

    def test_epub_has_toc(self):
        from ebooklib import epub
        book = epub.read_epub(str(self.epub_path))
        has_nav = any(item.get_type() == 9 and 'nav' in item.get_name()
                      for item in book.get_items())
        assert has_nav, 'No table of contents (nav) found'


def test_clean_markdown_for_epub_preserves_div_balance():
    from make_epub import clean_markdown_for_epub

    sample = (
        '<div class="tri-block">\n'
        '<p class="src-zh">xml version="1.0"</p>\n'
        '<p class="pinyin">x</p>\n'
        '<p class="vi">x</p>\n'
        '</div>\n\n'
        '## [1] text00001.html\n\n'
        '<div class="tri-block">\n'
        '<p class="src-zh">## Chương 1</p>\n'
        '<p class="pinyin">Dì yī zhāng</p>\n'
        '<p class="vi">\n## Chương 1\n</p>\n'
        '</div>\n\n'
        '<div class="tri-block">\n'
        '<p class="src-zh">你好。</p>\n'
        '<p class="pinyin">Nǐ hǎo.</p>\n'
        '<p class="vi">Xin chào.</p>\n'
        '</div>\n\n'
        '<div class="bi-block">\n'
        '<p class="src-en">Hello world.</p>\n'
        '<p class="vi">Xin chào thế giới.</p>\n'
        '</div>\n'
    )
    cleaned = clean_markdown_for_epub(sample)
    open_divs = len(re.findall(r'<div\b[^>]*>', cleaned, re.IGNORECASE))
    close_divs = len(re.findall(r'</div>', cleaned, re.IGNORECASE))
    assert open_divs == close_divs
    assert open_divs == 2  # tri-block thường + bi-block giữ nguyên cân bằng
    assert '<div class="bi-block">' in cleaned
    assert '<div class="tri-block">' in cleaned
    assert 'xml version=' not in cleaned
    assert 'text00001.html' not in cleaned


def test_make_epub_does_not_modify_input_file(tmp_path):
    if shutil.which('pandoc') is None:
        pytest.skip('pandoc chưa được cài đặt')

    src = Path(__file__).parent / 'test_epub_data' / 'test_input.md'
    dst = tmp_path / 'sample_input.md'
    shutil.copy2(src, dst)
    before_hash = hashlib.sha256(dst.read_bytes()).hexdigest()

    make_epub = Path(__file__).resolve().parent.parent / 'scripts' / 'output' / 'make_epub.py'
    res = subprocess.run(
        [sys.executable, str(make_epub), str(dst), '--title', 'Immutable Test'],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    assert res.returncode == 0, res.stderr
    after_hash = hashlib.sha256(dst.read_bytes()).hexdigest()
    assert after_hash == before_hash
    assert (tmp_path / 'sample_input.epub').exists()
    assert not list(tmp_path.glob('.tmp_make_epub_*'))
