"""
make_epub.py - Chuyển file .md đã merge sang .epub dùng pandoc

Yêu cầu: pandoc (https://pandoc.org/installing.html)
"""

import os
import re
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'common'))


_DIV_TOKEN_RE = re.compile(r'<div\b[^>]*>|</div>', re.IGNORECASE)


def clean_markdown_for_epub(content: str) -> str:
    """Làm sạch nội dung Markdown/HTML trong bộ nhớ trước khi đưa cho pandoc.

    - Xoá khối tri-block chỉ chứa ``xml version=...`` và khối tri-block rỗng.
    - Nếu một khối ``<div class="tri-block">...</div>`` chứa heading Markdown
      (``# ...``) gây cản trở TOC của Pandoc thì gỡ đúng cặp ``<div ...>`` và
      ``</div>`` tương ứng (không đụng tới ``bi-block`` hoặc thẻ ``div`` khác).
    - Bỏ dòng rác ``xml version=`` và tiêu đề kỹ thuật ``## [N] text0000X.html``.
    """
    cleaned = re.sub(
        r'<div class="tri-block">\s*<p class="src-zh">xml version=[^<]*</p>\s*<p class="pinyin">[^<]*</p>\s*<p class="vi">[^<]*</p>\s*</div>',
        '',
        content,
        flags=re.DOTALL,
    )
    cleaned = re.sub(r'<div class="tri-block">\s*</div>', '', cleaned)

    # Gỡ đúng cặp <div class="tri-block">...</div> nào chứa Markdown heading (nếu có)
    spans_to_unwrap: list[tuple[tuple[int, int], tuple[int, int]]] = []
    stack: list[tuple[bool, int, int]] = []
    for m in _DIV_TOKEN_RE.finditer(cleaned):
        tok = m.group(0)
        if tok.lower().startswith('<div'):
            is_tri = bool(re.search(r'class\s*=\s*["\'][^"\']*\btri-block\b', tok, re.IGNORECASE))
            stack.append((is_tri, m.start(), m.end()))
        else:
            if not stack:
                continue
            is_tri, open_s, open_e = stack.pop()
            if is_tri:
                inner = cleaned[open_e:m.start()]
                if re.search(r'(?m)^[ \t]*#{1,6}[ \t]+\S', inner) or re.search(
                    r'<p[^>]*>\s*#{1,6}[ \t]+\S', inner, re.IGNORECASE
                ):
                    spans_to_unwrap.append(((open_s, open_e), (m.start(), m.end())))

    if spans_to_unwrap:
        cuts: list[tuple[int, int]] = []
        for open_span, close_span in spans_to_unwrap:
            cuts.append(open_span)
            cuts.append(close_span)
        cuts.sort()
        pieces: list[str] = []
        cursor = 0
        for s0, s1 in cuts:
            pieces.append(cleaned[cursor:s0])
            cursor = s1
        pieces.append(cleaned[cursor:])
        cleaned = ''.join(pieces)

    clean_lines: list[str] = []
    for line in cleaned.splitlines():
        s = line.strip()
        if "xml version=" in s:
            continue
        if re.match(r'^(##|\*\*|\*)\s*\[\d+\]\s*text\d+\.html', s, re.IGNORECASE):
            continue
        clean_lines.append(line)
    return '\n'.join(clean_lines)


DEFAULT_CJK_FONT = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts' / 'NotoSerifSC-VF.ttf'
_HAN_RE = re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf]')


def build_font_css(base_css: Path, font_file: Path, dest: Path) -> Path:
    """Ghi CSS tạm = CSS gốc + @font-face trỏ tới font nhúng (pandoc đặt font ở EPUB/fonts/)."""
    base = base_css.read_text(encoding='utf-8') if base_css.exists() else ''
    extra = (
        f'\n@font-face {{ font-family: "EmbeddedCJK"; src: url("../fonts/{font_file.name}"); }}\n'
        'body, p, h1, h2, h3, h4, h5, h6, li, blockquote {\n'
        '    font-family: "EmbeddedCJK", serif;\n}\n'
    )
    dest.write_text(base + extra, encoding='utf-8')
    return dest


_TECH_HEADING_RE = re.compile(r'^#{1,6}[ \t]*\[\d+\][ \t]+\S+\.x?html?[ \t]*$', re.IGNORECASE)
# Tiêu đề đánh dấu số trang của sách OCR ("## Trang 007") — không phải chương
_PAGE_MARK_HEADING_RE = re.compile(r'^#{1,6}[ \t]*Trang[ \t]+\d{1,4}[ \t]*$', re.IGNORECASE)
_HEADING_RE = re.compile(r'^(#{1,6})([ \t]+)(.*\S.*)$')
_META_LINE_RE = re.compile(r'^\*\*(Tác giả|Ngôn ngữ gốc|Số chương)')


def normalize_headings_for_epub(content: str) -> str:
    """Chuẩn hoá cấu trúc tiêu đề để EPUB có mục lục chương thật, mỗi chương 1 file.

    1. Bỏ tiêu đề đánh dấu trang (``## Trang 007``) và tiêu đề kỹ thuật do extract EPUB sinh ra (``## [3] Text/Rung_Na-uy_001.html``) — mọi
       tên file, không chỉ ``text0000N.html`` — nếu không chúng chiếm hết mục lục.
    2. Bỏ khối đầu file ``# <Tên sách>`` + ``**Tác giả**/**Ngôn ngữ gốc**/**Số chương**`` + ``---``
       (tên sách/tác giả đã truyền qua ``--metadata``, giữ lại sẽ thành "chương" thừa).
    3. Nâng cấp tiêu đề sao cho cấp nhỏ nhất thành ``#`` (pandoc tách chương theo H1; sách chỉ có
       ``####`` hoặc ``##`` trước đây bị gộp thành MỘT file và mục lục không có chương).
    Bỏ qua dòng trong khối code rào ```/~~~.
    """
    lines = content.split('\n')

    # (1) bỏ tiêu đề kỹ thuật
    kept: list[str] = []
    in_fence = False
    for ln in lines:
        if ln.lstrip().startswith(('```', '~~~')):
            in_fence = not in_fence
        if not in_fence and (_TECH_HEADING_RE.match(ln.strip()) or _PAGE_MARK_HEADING_RE.match(ln.strip())):
            continue
        kept.append(ln)
    lines = kept

    # (2) bỏ khối tiêu đề sách + metadata ở đầu file
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first is not None and re.match(r'^#[ \t]+\S', lines[first]):
        window = range(first + 1, min(first + 9, len(lines)))
        meta_idx = [i for i in window if _META_LINE_RE.match(lines[i].strip())]
        if meta_idx:
            end = max(meta_idx) + 1
            while end < len(lines) and (not lines[end].strip() or lines[end].strip() == '---'):
                end += 1
            lines = lines[:first] + lines[end:]

    # (3) nâng cấp tiêu đề cho cấp nhỏ nhất thành H1
    levels: list[int] = []
    in_fence = False
    for ln in lines:
        if ln.lstrip().startswith(('```', '~~~')):
            in_fence = not in_fence
            continue
        if not in_fence:
            m = _HEADING_RE.match(ln)
            if m:
                levels.append(len(m.group(1)))
    shift = (min(levels) - 1) if levels else 0
    if shift > 0:
        out: list[str] = []
        in_fence = False
        for ln in lines:
            if ln.lstrip().startswith(('```', '~~~')):
                in_fence = not in_fence
            elif not in_fence:
                m = _HEADING_RE.match(ln)
                if m:
                    ln = '#' * max(1, len(m.group(1)) - shift) + m.group(2) + m.group(3)
            out.append(ln)
        lines = out
    return '\n'.join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description='Chuyển file .md đã merge sang .epub dùng pandoc'
    )
    parser.add_argument('input', type=Path, help='File .md đầu vào')
    parser.add_argument('--output', type=Path, default=None, help='File .epub đầu ra (mặc định: cùng tên với input)')
    parser.add_argument('--title', type=str, default='', help='Tên sách (metadata)')
    parser.add_argument('--author', type=str, default='', help='Tác giả (metadata)')
    parser.add_argument('--cover', type=Path, default=None, help='File ảnh bìa')
    parser.add_argument('--embed-font', type=str, default='auto',
                        help="Nhúng font vào EPUB: 'auto' (mặc định: nhúng Noto Serif SC nếu nội dung có chữ Hán và font tồn tại), "
                             "'none' (không nhúng) hoặc đường dẫn file .ttf/.otf")
    parser.add_argument('--resource-path', type=str, default='', help='Đường dẫn tìm kiếm ảnh/tài nguyên')
    args = parser.parse_args()

    input_path: Path = args.input
    if not input_path.exists():
        print(f"[LỖI] Không tìm thấy file: {input_path}", file=sys.stderr)
        sys.exit(1)

    pandoc_path = shutil.which('pandoc')
    if pandoc_path is None:
        print(
            "[LỖI] pandoc chưa được cài đặt.\n"
            "  Tải và cài từ: https://pandoc.org/installing.html\n"
            "  Hoặc dùng package manager:\n"
            "    Windows: winget install pandoc\n"
            "    macOS:   brew install pandoc\n"
            "    Linux:   sudo apt install pandoc",
            file=sys.stderr,
        )
        sys.exit(1)

    raw_content = input_path.read_text(encoding='utf-8')
    cleaned_content = normalize_headings_for_epub(clean_markdown_for_epub(raw_content))

    from _common import resolve_project_path
    output_path = resolve_project_path(args.output) if args.output is not None else input_path.with_suffix('.epub')
    output_path.parent.mkdir(parents=True, exist_ok=True)
    title = args.title or input_path.stem
    author = args.author or ''

    css_here = Path(__file__).parent / 'epub_style.css'
    css_common = Path(__file__).parent.parent / 'common' / 'epub_style.css'
    css_path = css_here if css_here.exists() else css_common

    font_file: Path | None = None
    if args.embed_font and args.embed_font.lower() not in ('none', 'off', 'no'):
        if args.embed_font.lower() == 'auto':
            if _HAN_RE.search(cleaned_content) and DEFAULT_CJK_FONT.exists():
                font_file = DEFAULT_CJK_FONT
            elif _HAN_RE.search(cleaned_content):
                print(f"  [CẢNH BÁO] Nội dung có chữ Hán nhưng không thấy font {DEFAULT_CJK_FONT} — EPUB không nhúng font "
                      f"(Calibre có thể hiện '?'). Dùng --embed-font <file.ttf> để chỉ định.")
        else:
            font_file = Path(args.embed_font)
            if not font_file.exists():
                print(f"[LỖI] Không tìm thấy font: {font_file}", file=sys.stderr)
                sys.exit(1)

    print(f"  Pandoc: {pandoc_path}")
    print(f"  Input:  {input_path}")
    print(f"  Output: {output_path}")
    print(f"  Title:  {title}")
    if font_file:
        print(f"  Font:   {font_file.name} (nhúng vào EPUB)")
    if author:
        print(f"  Author: {author}")

    tmp_md_path: Path | None = None
    tmp_css_path: Path | None = None
    try:
        # Ghi bản làm sạch vào file tạm — KHÔNG bao giờ ghi đè file đầu vào
        with tempfile.NamedTemporaryFile(
            mode='w',
            suffix='.md',
            prefix='.tmp_make_epub_',
            dir=str(input_path.parent),
            encoding='utf-8',
            delete=False,
        ) as tf:
            tf.write(cleaned_content)
            tmp_md_path = Path(tf.name)

        if font_file:
            tmp_css_path = tmp_md_path.with_suffix('.css')
            build_font_css(css_path, font_file, tmp_css_path)
            css_path = tmp_css_path

        cmd = [
            pandoc_path,
            str(tmp_md_path),
            '-o', str(output_path),
            '--css', str(css_path),
            '--metadata', f'title={title}',
            '--toc',
            '--split-level=1',
        ]
        if author:
            cmd.extend(['--metadata', f'author={author}'])
        if font_file:
            cmd.extend(['--epub-embed-font', str(font_file)])
        if args.cover and args.cover.exists():
            cmd.extend(['--epub-cover-image', str(args.cover)])
        if args.resource_path:
            cmd.extend(['--resource-path', args.resource_path])

        result = subprocess.run(cmd, capture_output=True, text=True)
    finally:
        for _tmp in (tmp_md_path, tmp_css_path):
            if _tmp is not None and _tmp.exists():
                try:
                    _tmp.unlink()
                except OSError:
                    pass

    if result.returncode != 0:
        print(f"[LỖI] pandoc thất bại (mã {result.returncode})", file=sys.stderr)
        if result.stderr:
            print(f"  stderr: {result.stderr.strip()}", file=sys.stderr)
        sys.exit(1)

    if result.stderr:
        print(f"  pandoc stderr: {result.stderr.strip()}")

    print(f"  Dung lượng: {output_path.stat().st_size / 1024:.0f} KB")
    print(f"  ✅ Đã tạo EPUB: {output_path}")


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    main()
