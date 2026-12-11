"""
epub_extract.py - Trích xuất EPUB sang Markdown

Dùng cho file EPUB (MinerU không hỗ trợ EPUB).
ebooklib đọc EPUB, beautifulsoup4 parse HTML, markdownify convert sang Markdown
(giữ heading, list, table, bold/italic - quan trọng cho chunk_text --respect-headings).

Ví dụ:
    python scripts/epub_extract.py ^
        --input "input\ten-sach.epub" ^
        --output "working\extracted\$slug\raw.md"
        --no-include-metadata
"""

import argparse
import difflib
import json
import os
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'common'))
from _common import setup_encoding, resolve_project_path  # noqa: E402

try:
    import ebooklib
    from ebooklib import epub
    from bs4 import BeautifulSoup
    HAS_EPUBLIB = True
except ImportError:
    HAS_EPUBLIB = False

try:
    from markdownify import markdownify as md_convert
    HAS_MARKDOWNIFY = True
except ImportError:
    HAS_MARKDOWNIFY = False

try:
    from rich.console import Console
    console = Console()
except ImportError:
    console = None


# === NEW: kiem_tra_drm() returns tuple[bool, str] ===
def kiem_tra_drm(epub_path: Path) -> tuple[bool, str]:
    """Kiểm tra EPUB có DRM (bản quyền số) không.
    
    Args:
        epub_path: Đường dẫn file EPUB
    
    Returns:
        tuple: (has_drm, reason)
    """
    try:
        import zipfile
        with zipfile.ZipFile(str(epub_path), 'r') as zf:
            namelist = zf.namelist()
            
            # Các file chỉ điểm DRM
            drm_indicators = {
                'META-INF/encryption.xml': 'Có file encryption.xml',
                'META-INF/rights.xml': 'Có file rights.xml',
                'META-INF/l10n.xml': 'Có file l10n.xml (DRM Adobe)',
            }
            
            for indicator, reason in drm_indicators.items():
                if indicator in namelist:
                    return True, reason
            
            # Check thêm trong content.opf
            for name in namelist:
                if name.endswith('.opf'):
                    try:
                        opf_content = zf.read(name).decode('utf-8', errors='ignore')
                        if 'drm' in opf_content.lower() or 'encryption' in opf_content.lower():
                            return True, f"Phát hiện DRM trong {name}"
                    except Exception:
                        pass
            return False, ""
    except zipfile.BadZipFile:
        return False, "File không phải ZIP hợp lệ"
    except Exception as e:
        return False, f"Lỗi khi kiểm tra: {e}"


# Bỏ qua các thẻ không cần nội dung
SKIP_TAGS = {'script', 'style', 'nav', 'header', 'footer', 'aside', 'form'}
BLOCK_CHECK_TAGS = {'p', 'blockquote', 'li', 'div', 'section'}
INNER_BLOCK_TAGS = {'p', 'div', 'blockquote', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'section'}
MIN_DUP_BLOCK_CHARS = 300
MIN_SENTENCE_KEY_CHARS = 20
DUP_SIMILARITY_THRESHOLD = 0.95
PREV_DOC_NORM_WINDOW = 120000

_SENT_END_RE = re.compile(r'(?:[.!?…]+(?:["”’\'\)\]]*)|:)(?=\s+|$)')
_PUNCT_WORD_RE = re.compile(r'[^\w\s]+', re.UNICODE)


def _norm_ws(text: str) -> str:
    """Chuẩn hoá khoảng trắng liên tiếp về 1 dấu cách."""
    return re.sub(r'\s+', ' ', text or '').strip()


def _normalize_sentence_key(text: str) -> str:
    """Chuẩn hoá câu để đối chiếu: hạ chữ thường, bỏ dấu câu/markdown, gộp khoảng trắng."""
    if not text:
        return ""
    cleaned = _PUNCT_WORD_RE.sub(' ', text.lower())
    return re.sub(r'\s+', ' ', cleaned).strip()


def _split_sentence_spans(text: str) -> list[tuple[int, int, str]]:
    """Tách văn bản thành các câu (start, end, raw_slice) theo ranh giới [.!?…]."""
    if not text:
        return []
    spans: list[tuple[int, int, str]] = []
    cur = 0
    n = len(text)
    for m in _SENT_END_RE.finditer(text):
        end = m.end()
        frag = text[cur:end].strip()
        if frag:
            # Tính vị trí chính xác bỏ whitespace đầu mảnh
            lead_ws = len(text[cur:end]) - len(text[cur:end].lstrip())
            spans.append((cur + lead_ws, end, frag))
        cur = end
        while cur < n and text[cur].isspace():
            cur += 1
    if cur < n:
        tail = text[cur:].strip()
        if tail:
            lead_ws = len(text[cur:]) - len(text[cur:].lstrip())
            spans.append((cur + lead_ws, n, tail))
    return spans


def extract_sentence_keys(text: str, min_len: int = MIN_SENTENCE_KEY_CHARS) -> list[tuple[str, str]]:
    """Trích danh sách (câu_gốc, câu_chuẩn_hoá) có độ dài chuẩn hoá >= min_len."""
    if not text:
        return []
    out: list[tuple[str, str]] = []
    for line in re.split(r'\n+', text):
        line_clean = _norm_ws(line)
        if not line_clean:
            continue
        for _, _, frag in _split_sentence_spans(line_clean):
            key = _normalize_sentence_key(frag)
            if len(key) >= min_len:
                out.append((frag, key))
    return out


def verify_no_missing_sentences(
    before_text: str,
    after_text: str,
    *,
    min_len: int = MIN_SENTENCE_KEY_CHARS,
    extra_seen: set[str] | None = None,
) -> list[str]:
    """Kiểm tra chốt an toàn: trả về các câu >= min_len có trong `before_text` nhưng mất khỏi `after_text` (và `extra_seen`)."""
    orig_items = extract_sentence_keys(before_text, min_len=min_len)
    if not orig_items:
        return []
    after_norm = _normalize_sentence_key(after_text)
    extra = extra_seen or set()
    missing: list[str] = []
    seen_missing: set[str] = set()
    for raw_sent, key in orig_items:
        if key not in after_norm and key not in extra and key not in seen_missing:
            seen_missing.add(key)
            missing.append(raw_sent[:160])
    return missing


def _plain_text_from_soup(soup: BeautifulSoup) -> str:
    """Trích văn bản thô từng khối từ BeautifulSoup để kiểm chốt an toàn."""
    lines: list[str] = []
    for t in soup.find_all(BLOCK_CHECK_TAGS | {'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre', 'td', 'th'}):
        if t.decomposed or t.attrs is None:
            continue
        if t.find(INNER_BLOCK_TAGS) is not None:
            continue
        txt = _norm_ws(t.get_text(" ", strip=True))
        if txt:
            lines.append(txt)
    if not lines:
        return _norm_ws(soup.get_text(" ", strip=True))
    return "\n".join(lines)


def _find_matching_window(
    blk_norm: str,
    acc_norm: str,
) -> tuple[int, int, str] | None:
    """Tìm lát cắt trong `acc_norm` tương ứng với `blk_norm` bằng các neo 36 ký tự (ưu tiên khớp gần nhất)."""
    n_blk = len(blk_norm)
    anchor_len = 36
    if n_blk < anchor_len or len(acc_norm) < anchor_len:
        return None
    n_anchors = min(18, max(6, n_blk // 180))
    step = max(1, (n_blk - anchor_len) // max(1, n_anchors))
    matched_pairs: list[tuple[int, int]] = []
    checks = 0
    for idx in range(0, max(1, n_blk - anchor_len + 1), step):
        checks += 1
        anchor = blk_norm[idx:idx + anchor_len]
        pos = acc_norm.rfind(anchor)
        if pos >= 0:
            matched_pairs.append((pos, idx))
    if not matched_pairs or (len(matched_pairs) / max(1, checks)) < 0.25:
        return None

    matched_pairs.sort(key=lambda item: item[0] - item[1])
    mid_pos, mid_idx = matched_pairs[len(matched_pairs) // 2]
    lo = max(0, mid_pos - mid_idx - 400)
    hi = min(len(acc_norm), (mid_pos - mid_idx) + n_blk + 400)
    return lo, hi, acc_norm[lo:hi]


def _seq_contain_ratio(slice_hist: str, blk_norm: str) -> float:
    """Tính tỷ lệ nội dung của `blk_norm` đã xuất hiện trong `slice_hist`."""
    if len(blk_norm) > 3000:
        hw = slice_hist.split()
        bw = blk_norm.split()
        if not bw:
            return 0.0
        sm = difflib.SequenceMatcher(None, hw, bw, autojunk=False)
        matched_words = sum(b.size for b in sm.get_matching_blocks())
        return matched_words / max(1, len(bw))
    sm = difflib.SequenceMatcher(None, slice_hist, blk_norm, autojunk=False)
    matched = sum(b.size for b in sm.get_matching_blocks())
    return matched / max(1, len(blk_norm))


def _dedup_block_by_sentences(
    blk_norm: str,
    seen_sentences: set[str],
    acc_norm: str,
    acc_norm_keys: str,
    *,
    min_chars: int = MIN_DUP_BLOCK_CHARS,
    sim_threshold: float = DUP_SIMILARITY_THRESHOLD,
) -> tuple[str, int, str]:
    """Lọc các dải câu đã xuất hiện trước đó (>= min_chars) bên trong `blk_norm`, giữ mọi câu mới.

    Luôn giữ lần xuất hiện ĐẦU TIÊN (kể cả khi câu mới nằm ở đầu/giữa/cuối khối gộp
    hoặc bị tự lặp lại ở cuối cùng khối đó). Không bao giờ xoá câu chưa từng xuất hiện.
    Trả về `(van_ban_con_lai, so_ky_tu_bi_cat, ly_do)`.
    """
    spans = _split_sentence_spans(blk_norm)
    if not spans:
        return blk_norm, 0, ""

    # Trường hợp đoạn không tách được câu nào hoặc chỉ 1 mảnh dài nguyên khối
    if len(spans) == 1:
        key = _normalize_sentence_key(spans[0][2])
        if (
            len(blk_norm) >= min_chars
            and len(key) >= MIN_SENTENCE_KEY_CHARS
            and (key in seen_sentences or blk_norm in acc_norm)
        ):
            return "", len(blk_norm), "khối 1 câu trùng lặp hoàn toàn"
        return blk_norm, 0, ""

    # Đánh dấu từng câu trong khối: vừa duyệt từ trái sang phải vừa cập nhật `local_seen`
    # để lần đầu giữ nguyên, còn bản sao xuất hiện lần 2 ở cuối chính thẻ đó bị đánh dấu lặp.
    local_seen = set(seen_sentences)
    sent_infos: list[dict] = []
    for s0, s1, raw_s in spans:
        key = _normalize_sentence_key(raw_s)
        is_short = len(key) < MIN_SENTENCE_KEY_CHARS
        if not is_short:
            is_seen = (key in local_seen) or (bool(acc_norm_keys) and key in acc_norm_keys)
            if not is_seen:
                local_seen.add(key)
        else:
            is_seen = False  # Mảnh ngắn <20 ký tự chỉ coi là lặp nếu nằm kẹp trong vùng đã có của acc_norm
        sent_infos.append({
            "start": s0,
            "end": s1,
            "raw": raw_s,
            "key": key,
            "is_short": is_short,
            "is_seen": is_seen,
        })

    # Xác định ngữ cảnh `acc_norm_keys` nếu toàn khối (hoặc phần lớn) khớp một vùng lịch sử trước
    for idx, info in enumerate(sent_infos):
        if info["is_short"]:
            prev_seen = idx > 0 and sent_infos[idx - 1]["is_seen"]
            next_seen = idx + 1 < len(sent_infos) and sent_infos[idx + 1]["is_seen"]
            if (prev_seen or next_seen) and info["key"]:
                # Kiểm tra mẩu ngắn thực sự đã xuất hiện kề câu bên cạnh trong acc_norm_keys
                ctx_key = info["key"]
                if prev_seen:
                    ctx_key = f"{sent_infos[idx - 1]['key']} {ctx_key}".strip()
                elif next_seen:
                    ctx_key = f"{ctx_key} {sent_infos[idx + 1]['key']}".strip()
                if ctx_key in acc_norm_keys:
                    info["is_seen"] = True

    # Gom các dải câu `is_seen=True` liên tiếp
    runs: list[tuple[int, int]] = []
    i = 0
    n_sent = len(sent_infos)
    while i < n_sent:
        if not sent_infos[i]["is_seen"]:
            i += 1
            continue
        j = i
        while j + 1 < n_sent and sent_infos[j + 1]["is_seen"]:
            j += 1
        runs.append((i, j))
        i = j + 1

    if not runs:
        return blk_norm, 0, ""

    # Quyết định dải nào đủ điều kiện cắt:
    # 1) Dải độc lập có tổng ký tự >= min_chars (300) → cắt.
    # 2) Nếu có >= 2 dải cùng khối (bị câu mới chen vào giữa), tổng độ dài các dải >= min_chars
    #    và cả hai đều có độ dài đáng kể (>= 120) nằm trong vùng khớp acc_norm_keys → cắt cả cụm.
    run_chars = [
        len(" ".join(sent_infos[k]["raw"] for k in range(r0, r1 + 1)).strip())
        for r0, r1 in runs
    ]
    total_dup_chars = sum(run_chars)
    drop_indices: set[int] = set()
    for idx_r, (r0, r1) in enumerate(runs):
        rlen = run_chars[idx_r]
        if rlen >= min_chars:
            drop_indices.update(range(r0, r1 + 1))
        elif len(runs) >= 2 and total_dup_chars >= min_chars and rlen >= 120:
            run_text_key = " ".join(sent_infos[k]["key"] for k in range(r0, r1 + 1) if sent_infos[k]["key"]).strip()
            if run_text_key and run_text_key in acc_norm_keys:
                drop_indices.update(range(r0, r1 + 1))

    if not drop_indices:
        return blk_norm, 0, ""

    kept_parts = [sent_infos[k]["raw"] for k in range(n_sent) if k not in drop_indices]
    dropped_parts = [sent_infos[k]["raw"] for k in range(n_sent) if k in drop_indices]
    remaining = " ".join(kept_parts).strip()
    removed_len = len(" ".join(dropped_parts).strip())
    if not remaining:
        reason = "lặp hoàn toàn mức câu"
    else:
        reason = "cắt phần câu lặp (>= 300 ký tự), giữ nguyên câu mới"
    return remaining, removed_len, reason


def strip_duplicate_html_blocks(
    html_content: str,
    doc_name: str = "",
    *,
    prev_docs_norm: str = "",
    prev_long_blocks: list[str] | None = None,
    min_chars: int = MIN_DUP_BLOCK_CHARS,
    sim_threshold: float = DUP_SIMILARITY_THRESHOLD,
    seen_sentences: set[str] | None = None,
    dedup_report_only: bool = False,
    _debug_drop_sentence_hook=None,
) -> tuple[str, list[dict], str, list[str]]:
    """Loại bỏ các đoạn câu lặp (>= min_chars) trong 1 XHTML và qua các XHTML trước đó.

    Nguyên tắc bất biến:
    - Luôn giữ lần xuất hiện ĐẦU TIÊN, chỉ cắt bản sao ở các lần sau.
    - Với khối gộp dài có câu mới (đầu, giữa, cuối), chỉ cắt phần câu đã xuất hiện trước đó.
    - Chốt an toàn bắt buộc: mọi câu >= 20 ký tự ở đầu vào phải còn đủ ở đầu ra; nếu thiếu
      sẽ rollback toàn bộ dedup cho tài liệu này và ghi warning ``dedup_rolled_back: true``.
    """
    orig_soup = BeautifulSoup(html_content, 'html.parser')
    for tag in orig_soup.find_all(SKIP_TAGS):
        tag.decompose()
    orig_plain_text = _plain_text_from_soup(orig_soup)

    soup = BeautifulSoup(html_content, 'html.parser')
    for tag in soup.find_all(SKIP_TAGS):
        tag.decompose()

    if seen_sentences is None:
        seen_sentences = {key for _, key in extract_sentence_keys(prev_docs_norm)}
    prev_seen_snapshot = set(seen_sentences)

    acc_parts = [prev_docs_norm] if prev_docs_norm else []
    acc_norm = prev_docs_norm or ""
    acc_norm_keys = _normalize_sentence_key(acc_norm)
    recent_blocks = list(prev_long_blocks or [])
    warnings: list[dict] = []

    def _register_kept_text(txt: str) -> None:
        nonlocal acc_norm, acc_norm_keys
        if not txt:
            return
        for _, k in extract_sentence_keys(txt):
            seen_sentences.add(k)
        acc_parts.append(txt)
        acc_norm = " ".join(acc_parts)
        if len(acc_norm) > PREV_DOC_NORM_WINDOW:
            acc_norm = acc_norm[-PREV_DOC_NORM_WINDOW:]
        acc_norm_keys = _normalize_sentence_key(acc_norm)

    check_tags = BLOCK_CHECK_TAGS | {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
    for tag in list(soup.find_all(check_tags)):
        if tag.decomposed or tag.attrs is None:
            continue
        if tag.name in {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}:
            ht = _norm_ws(tag.get_text(" ", strip=True))
            if ht:
                _register_kept_text(ht)
            continue
        # Chỉ kiểm tra thẻ khối lá (không chứa thẻ khối con bên trong) để tránh xoá cả div bọc
        if tag.find(INNER_BLOCK_TAGS) is not None:
            continue
        blk_norm = _norm_ws(tag.get_text(" ", strip=True))
        if not blk_norm:
            continue

        if len(blk_norm) >= min_chars:
            remaining, removed_len, reason = _dedup_block_by_sentences(
                blk_norm,
                seen_sentences,
                acc_norm,
                acc_norm_keys,
                min_chars=min_chars,
                sim_threshold=sim_threshold,
            )
            if removed_len >= min_chars:
                action = "trimmed_block" if remaining else "removed_block"
                if dedup_report_only:
                    action = f"report_only_{action}"
                warnings.append({
                    "file": doc_name,
                    "length": removed_len,
                    "similarity": 1.0,
                    "reason": reason,
                    "action": action,
                    "dedup_rolled_back": False,
                    "start": blk_norm[:80],
                    "end": blk_norm[-80:],
                })
                if not dedup_report_only:
                    print(
                        f"  [CẢNH BÁO LẶP] {('Cắt' if remaining else 'Bỏ')} {removed_len:,} ký tự lặp trong '{doc_name}' "
                        f"({reason}): \"{blk_norm[:50]}...\""
                    )
                    if not remaining:
                        tag.decompose()
                        continue
                    tag.clear()
                    tag.append(remaining)
                    blk_norm = remaining
            recent_blocks.append(blk_norm)

        _register_kept_text(blk_norm)

    # Vòng 2: chuỗi >= 2 thẻ ngắn (< min_chars) liên tiếp trùng nguyên văn tổng >= min_chars
    leaf_items: list[tuple[object, str]] = []
    for tag in soup.find_all(check_tags):
        if tag.decomposed or tag.attrs is None:
            continue
        if tag.name in {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}:
            ht = _norm_ws(tag.get_text(" ", strip=True))
            if ht:
                leaf_items.append((None, ht))
            continue
        if tag.find(INNER_BLOCK_TAGS) is not None:
            continue
        bt = _norm_ws(tag.get_text(" ", strip=True))
        if bt:
            leaf_items.append((tag, bt))

    n_leaf = len(leaf_items)
    if n_leaf >= 4:
        hist_str = prev_docs_norm or ""
        i = 0
        while i < n_leaf:
            tag_i, txt_i = leaf_items[i]
            if tag_i is None or len(txt_i) >= min_chars:
                hist_str = (hist_str + " " + txt_i).strip()
                i += 1
                continue
            run_tags = []
            run_texts = []
            j = i
            matched_end = -1
            while j < n_leaf:
                tj, sj = leaf_items[j]
                if tj is None:
                    break
                cand_run = " ".join(run_texts + [sj]).strip()
                if cand_run in hist_str:
                    run_tags.append(tj)
                    run_texts.append(sj)
                    if len(cand_run) >= min_chars:
                        matched_end = j
                    j += 1
                else:
                    break
            if matched_end >= i and len(run_tags) >= 2:
                cut_count = matched_end - i + 1
                dup_str = " ".join(run_texts[:cut_count]).strip()
                # Chỉ cho phép bỏ chuỗi thẻ nếu mọi câu >= 20 ký tự trong đó thực sự đã nằm trong phần trước hist_str
                missing_in_hist = verify_no_missing_sentences(dup_str, hist_str)
                if not missing_in_hist:
                    warnings.append({
                        "file": doc_name,
                        "length": len(dup_str),
                        "similarity": 1.0,
                        "reason": f"chuỗi {cut_count} thẻ ngắn liên tiếp trùng nguyên văn (>= {min_chars} ký tự)",
                        "action": "report_only_removed_multi_block" if dedup_report_only else "removed_multi_block",
                        "dedup_rolled_back": False,
                        "start": dup_str[:80],
                        "end": dup_str[-80:],
                    })
                    if not dedup_report_only:
                        print(
                            f"  [CẢNH BÁO LẶP] Bỏ chuỗi {cut_count} thẻ lặp liên tiếp trong '{doc_name}' "
                            f"({len(dup_str):,} ký tự): \"{dup_str[:50]}...\""
                        )
                        for rt in run_tags[:cut_count]:
                            if not rt.decomposed and rt.attrs is not None:
                                rt.decompose()
                    i = matched_end + 1
                    continue
            hist_str = (hist_str + " " + txt_i).strip()
            i += 1

    # Cho phép test mô phỏng sự cố dedup làm mất câu để kiểm chứng chốt an toàn rollback
    if _debug_drop_sentence_hook is not None and not dedup_report_only:
        _debug_drop_sentence_hook(soup)

    # CHỐT AN TOÀN BẮT BUỘC cấp tài liệu: mọi câu >= 20 ký tự ở đầu vào phải còn đủ ở đầu ra (hoặc đã có trong chương trước)
    if not dedup_report_only:
        new_plain_text = _plain_text_from_soup(soup)
        missing_sents = verify_no_missing_sentences(
            orig_plain_text, new_plain_text, extra_seen=prev_seen_snapshot,
        )
        if missing_sents:
            print(
                f"  [ROLLBACK AN TOÀN] Phát hiện {len(missing_sents)} câu bị thiếu sau dedup trong '{doc_name}' "
                f"— huỷ dedup, giữ nguyên bản gốc!"
            )
            warnings.append({
                "file": doc_name,
                "length": 0,
                "similarity": 1.0,
                "reason": "chốt an toàn: phát hiện mất câu sau dedup → giữ nguyên bản gốc",
                "action": "rollback",
                "dedup_rolled_back": True,
                "missing_sentences": missing_sents,
            })
            # Cập nhật lịch sử từ bản gốc để các chương sau vẫn đối chiếu đủ
            for _, k in extract_sentence_keys(orig_plain_text):
                seen_sentences.add(k)
            orig_flat = _norm_ws(orig_plain_text)
            next_hist = (prev_docs_norm + " " + orig_flat).strip()
            if len(next_hist) > PREV_DOC_NORM_WINDOW:
                next_hist = next_hist[-PREV_DOC_NORM_WINDOW:]
            return html_content, warnings, next_hist, recent_blocks[-40:]

    clean_parts = [
        _norm_ws(t.get_text(" ", strip=True))
        for t in soup.find_all(check_tags)
        if not t.decomposed and t.attrs is not None
        and (t.name in {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'} or t.find(INNER_BLOCK_TAGS) is None)
    ]
    cur_doc_norm = " ".join(p for p in clean_parts if p)
    next_hist = (prev_docs_norm + " " + cur_doc_norm).strip()
    if len(next_hist) > PREV_DOC_NORM_WINDOW:
        next_hist = next_hist[-PREV_DOC_NORM_WINDOW:]
    return str(soup), warnings, next_hist, recent_blocks[-40:]


def _strip_non_content_nodes(soup: BeautifulSoup) -> None:
    """Xoá phần không phải nội dung: khai báo ``<?xml ...?>``, DOCTYPE, comment, <head>/<title>.

    html.parser coi ``<?xml version='1.0' encoding='utf-8'?>`` là processing instruction và
    markdownify in nó ra thành dòng chữ "xml version=..." trong raw.md (rồi lọt vào bản dịch/audio).
    """
    from bs4.element import Comment, Declaration, Doctype, ProcessingInstruction, CData
    for node in soup.find_all(string=lambda t: isinstance(t, (ProcessingInstruction, Doctype, Declaration, Comment, CData))):
        node.extract()
    for tag in soup.find_all(['head', 'title']):
        tag.decompose()


def html_to_markdown(html_content: str) -> str:
    """Convert HTML sang Markdown bằng markdownify (giữ heading, list, table)."""
    if not HAS_MARKDOWNIFY:
        raise ImportError(
            "Cần cài markdownify: pip install markdownify"
        )

    soup = BeautifulSoup(html_content, 'html.parser')

    # Bỏ các thẻ không cần nội dung
    for tag in soup.find_all(SKIP_TAGS):
        tag.decompose()
    _strip_non_content_nodes(soup)

    # markdownify xử lý heading, list, table, bold/italic, blockquote chuẩn xác
    text = md_convert(
        str(soup),
        heading_style='ATX',          # #, ##, ### (giúp chunk_text --respect-headings hoạt động)
        bullets='-',                  # - thay vì *
        strip=['a'],                  # bỏ <a> tag nhưng giữ text
    )

    # Làm sạch: gộp nhiều dòng trống, strip trailing whitespace
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = '\n'.join(line.rstrip() for line in text.splitlines())
    return text.strip()


def lay_text_sach(
    epub_path: Path,
    *,
    keep_duplicates: bool = False,
    dedup_report_only: bool = False,
) -> tuple[list[dict], dict, list[dict]]:
    """Đọc EPUB, loại bỏ đoạn câu lặp (>= 300 ký tự) trừ khi `keep_duplicates=True` hoặc `dedup_report_only=True`."""
    if not HAS_EPUBLIB:
        print("[LỖI] Cần cài ebooklib + beautifulsoup4:", file=sys.stderr)
        print("        pip install ebooklib beautifulsoup4", file=sys.stderr)
        sys.exit(1)

    book = epub.read_epub(str(epub_path))
    metadata = {
        'title': book.get_metadata('DC', 'title')[0][0] if book.get_metadata('DC', 'title') else 'Unknown',
        'author': ', '.join(a[0] for a in book.get_metadata('DC', 'creator')) or 'Unknown',
        'language': book.get_metadata('DC', 'language')[0][0] if book.get_metadata('DC', 'language') else 'Unknown',
    }

    chapters: list[dict] = []
    all_warnings: list[dict] = []
    prev_hist = ""
    recent_blocks: list[str] = []
    seen_sentences: set[str] = set()
    md_seen_sentences: set[str] = set()
    raw_docs: list[dict] = []

    for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT):
        raw_html = item.get_content().decode('utf-8', errors='ignore')
        doc_name = item.get_name()
        try:
            orig_md = html_to_markdown(raw_html)
        except ImportError as e:
            print(f"[LỖI] {e}", file=sys.stderr)
            sys.exit(1)

        final_html = raw_html
        if not keep_duplicates:
            cand_html, doc_warnings, prev_hist, recent_blocks = strip_duplicate_html_blocks(
                raw_html,
                doc_name,
                prev_docs_norm=prev_hist,
                prev_long_blocks=recent_blocks,
                seen_sentences=seen_sentences,
                dedup_report_only=dedup_report_only,
            )
            all_warnings.extend(doc_warnings)
            if not dedup_report_only:
                final_html = cand_html

        md_text = orig_md if (keep_duplicates or dedup_report_only) else html_to_markdown(final_html)

        # Chốt an toàn sau markdownify ở cấp từng chương
        if not keep_duplicates and not dedup_report_only:
            md_missing = verify_no_missing_sentences(orig_md, md_text, extra_seen=md_seen_sentences)
            if md_missing:
                print(
                    f"  [ROLLBACK AN TOÀN] Mất {len(md_missing)} câu sau chuyển Markdown trong '{doc_name}' "
                    f"— khôi phục chương gốc!"
                )
                all_warnings.append({
                    "file": doc_name,
                    "length": 0,
                    "similarity": 1.0,
                    "reason": "chốt an toàn Markdown: mất câu sau dedup → giữ nguyên chương gốc",
                    "action": "rollback",
                    "dedup_rolled_back": True,
                    "missing_sentences": md_missing,
                })
                md_text = orig_md
            for _, mk in extract_sentence_keys(md_text):
                md_seen_sentences.add(mk)

        raw_docs.append({
            'id': item.get_id(),
            'name': doc_name,
            'orig_md': orig_md,
            'final_md': md_text,
        })

    # CHỐT AN TOÀN BẮT BUỘC cấp toàn sách
    if not keep_duplicates and not dedup_report_only and raw_docs:
        full_orig = "\n\n".join(d['orig_md'] for d in raw_docs if d['orig_md'])
        full_final = "\n\n".join(d['final_md'] for d in raw_docs if d['final_md'])
        book_missing = verify_no_missing_sentences(full_orig, full_final)
        if book_missing:
            print(
                f"  [ROLLBACK TOÀN SÁCH] Phát hiện {len(book_missing)} câu bị thiếu ở đầu ra toàn sách "
                f"— khôi phục các chương liên quan về nguyên bản!"
            )
            missing_norm_keys = [_normalize_sentence_key(s) for s in book_missing]
            for d in raw_docs:
                orig_k = _normalize_sentence_key(d['orig_md'])
                if any(mk and mk in orig_k for mk in missing_norm_keys):
                    d['final_md'] = d['orig_md']
            all_warnings.append({
                "file": epub_path.name,
                "scope": "book",
                "length": 0,
                "similarity": 1.0,
                "reason": "chốt an toàn toàn sách: phát hiện câu thiếu → khôi phục chương liên quan",
                "action": "rollback",
                "dedup_rolled_back": True,
                "missing_sentences": book_missing,
            })

    for d in raw_docs:
        if d['final_md']:
            chapters.append({
                'id': d['id'],
                'name': d['name'],
                'content': d['final_md'],
            })

    return chapters, metadata, all_warnings


def main():
    setup_encoding()
    parser = argparse.ArgumentParser(
        description="Trích xuất EPUB sang Markdown",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument('--input', type=Path, required=True, help='File EPUB đầu vào')
    parser.add_argument('--output', type=Path, required=True, help='File Markdown đầu ra')
    # P2 fix: dùng boolean pair để --no-include-metadata có tác dụng thật
    parser.add_argument('--include-metadata', dest='include_metadata', action='store_true',
                        help='Thêm metadata ở đầu file (mặc định: bật)')
    parser.add_argument('--no-include-metadata', dest='include_metadata', action='store_false',
                        help='Không thêm metadata ở đầu file')
    parser.set_defaults(include_metadata=True)
    # === NEW: Bỏ qua check DRM ===
    parser.add_argument('--skip-drm-check', action='store_true',
                        help='Bỏ qua kiểm tra DRM (dùng khi false positive)')
    parser.add_argument('--keep-duplicates', action='store_true',
                        help='Giữ nguyên các khối HTML lặp (>= 300 ký tự) thay vì tự loại bỏ')
    parser.add_argument('--dedup-report-only', action='store_true',
                        help='Chỉ phát hiện và ghi cảnh báo lặp vào extract_warnings.json, không cắt nội dung')

    args = parser.parse_args()

    if not args.input.exists():
        print(f"[LỖI] File không tồn tại: {args.input}", file=sys.stderr)
        sys.exit(1)

    if not args.skip_drm_check:
        has_drm, reason = kiem_tra_drm(args.input)
        if has_drm:
            print(f"[LỖI] EPUB có DRM (bản quyền số): {reason}", file=sys.stderr)
            print("Bạn cần loại bỏ DRM trước khi trích xuất.", file=sys.stderr)
            print("Gợi ý: Dùng DeDRM tools (https://github.com/noDRM/DeDRM_tools)", file=sys.stderr)
            sys.exit(1)

    print(f"Đọc: {args.input}")
    chapters, metadata, dup_warnings = lay_text_sach(
        args.input,
        keep_duplicates=args.keep_duplicates,
        dedup_report_only=args.dedup_report_only,
    )
    print(f"  Tác giả: {metadata['author']}")
    print(f"  Tiêu đề: {metadata['title']}")
    print(f"  Số chương/mục: {len(chapters)}")
    rolled_back = any(bool(w.get("dedup_rolled_back")) for w in dup_warnings)
    if dup_warnings:
        tag_mode = "phát hiện (report-only)" if args.dedup_report_only else "xử lý"
        print(f"  ⚠️ Đã {tag_mode} {len(dup_warnings)} cảnh báo lặp (>= {MIN_DUP_BLOCK_CHARS} ký tự)")

    # Ghép các chương
    parts = []
    if args.include_metadata:
        parts.append(f"# {metadata['title']}\n")
        parts.append(f"**Tác giả**: {metadata['author']}  ")
        parts.append(f"**Ngôn ngữ gốc**: {metadata['language']}  ")
        parts.append(f"**Số chương (EPUB items)**: {len(chapters)}\n")
        parts.append("---\n")

    for i, ch in enumerate(chapters, 1):
        parts.append(f"\n## [{i}] {ch['name']}\n")
        parts.append(ch['content'])
        parts.append("\n---\n")

    noi_dung = '\n'.join(parts)

    args.output = resolve_project_path(args.output)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(noi_dung, encoding='utf-8')
    warnings_path = args.output.parent / 'extract_warnings.json'
    warnings_payload = {
        'input': str(args.input),
        'output': str(args.output),
        'keep_duplicates': bool(args.keep_duplicates),
        'dedup_report_only': bool(args.dedup_report_only),
        'dedup_rolled_back': rolled_back,
        'duplicate_blocks_removed': dup_warnings,
        'count': len(dup_warnings),
    }
    warnings_path.write_text(json.dumps(warnings_payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"✓ Đã ghi: {args.output}")
    print(f"  Kích thước: {len(noi_dung):,} ký tự")
    if dup_warnings:
        print(f"  📋 Ghi cảnh báo lặp: {warnings_path} ({len(dup_warnings)} mục)")


if __name__ == '__main__':
    main()
