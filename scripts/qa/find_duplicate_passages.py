"""
find_duplicate_passages.py — Phát hiện các khối văn bản lặp dài (>= 300 ký tự) trong final/vi.md & final/tamngu.md.

Usage:
    python scripts/qa/find_duplicate_passages.py --all
    python scripts/qa/find_duplicate_passages.py --book dac-nhan-tam --draft-dedup
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MIN_DUPLICATE_CHARS = 300
SHINGLE_WORDS = 12


def _extract_book_slug_and_title(book_dir: Path) -> tuple[str, str]:
    meta_path = book_dir / "metadata.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            slug = str(meta.get("slug") or book_dir.name).strip()
            title = str(meta.get("title") or book_dir.name).strip()
            return slug, title
        except Exception:
            pass
    return book_dir.name, book_dir.name


def _index_headings(raw_text: str) -> list[tuple[int, str]]:
    """Trả về danh sách (char_offset, heading_title) để tra chương từ vị trí ký tự."""
    headings: list[tuple[int, str]] = []
    for m in re.finditer(r"^(#{1,3})\s+(.+)$", raw_text, re.MULTILINE):
        headings.append((m.start(), m.group(2).strip()))
    return headings


def _chapter_at(headings: list[tuple[int, str]], pos: int) -> str:
    cur = "(đầu sách)"
    for hpos, title in headings:
        if hpos <= pos:
            cur = title
        else:
            break
    return cur


def _extract_vi_layer_for_tamngu(raw_text: str) -> tuple[str, list[int]]:
    """Với tamngu.md, trích văn bản tiếng Việt nhưng giữ ánh xạ offset về file gốc."""
    lines = raw_text.splitlines(keepends=True)
    kept_parts: list[str] = []
    raw_offsets: list[int] = []
    pos = 0
    for line in lines:
        s = line.strip()
        is_src = s.startswith('<p class="src-zh">') or s.startswith('<p class="pinyin">')
        is_tag_only = s in ('<div class="tri-block">', "</div>", '<div style="page-break-before: always;"></div>')
        if not is_src and not is_tag_only:
            clean = re.sub(r'^<p class="vi">(.*)</p>$', r"\1", s)
            if clean:
                if kept_parts:
                    kept_parts.append(" ")
                    raw_offsets.append(pos)
                # Map all chars in clean back to approximate line pos
                base_pos = pos + line.find(clean[:20]) if clean[:20] in line else pos
                for idx_c, ch in enumerate(clean):
                    kept_parts.append(ch)
                    raw_offsets.append(base_pos + idx_c)
        pos += len(line)
    return "".join(raw_offsets and kept_parts), raw_offsets


def _tokenize_with_positions(text: str, raw_offsets: list[int] | None = None) -> list[tuple[str, int, int]]:
    """Tách token (chữ thường, bỏ dấu câu nhẹ ở mép) kèm (raw_start, raw_end)."""
    tokens: list[tuple[str, int, int]] = []
    for m in re.finditer(r"\S+", text):
        raw_tok = m.group(0)
        norm_tok = re.sub(r"^[^\wÀ-ỹ]+|[^\wÀ-ỹ]+$", "", raw_tok.lower(), flags=re.UNICODE)
        if not norm_tok:
            continue
        s0 = raw_offsets[m.start()] if raw_offsets else m.start()
        s1 = raw_offsets[min(len(raw_offsets) - 1, m.end() - 1)] + 1 if raw_offsets else m.end()
        tokens.append((norm_tok, s0, s1))
    return tokens


def find_duplicates_in_text(
    raw_text: str,
    *,
    min_chars: int = MIN_DUPLICATE_CHARS,
    shingle_words: int = SHINGLE_WORDS,
    is_tamngu: bool = False,
) -> list[dict[str, Any]]:
    """Tìm các khối văn bản dài (>= min_chars chuẩn hoá) xuất hiện >= 2 lần trong raw_text."""
    if not raw_text or len(raw_text) < min_chars * 2:
        return []

    headings = _index_headings(raw_text)
    if is_tamngu:
        scan_text, raw_offsets = _extract_vi_layer_for_tamngu(raw_text)
        tokens = _tokenize_with_positions(scan_text, raw_offsets)
    else:
        tokens = _tokenize_with_positions(raw_text, None)

    n_tok = len(tokens)
    if n_tok < shingle_words * 2:
        return []

    # Map shingle -> danh sách vị trí bắt đầu
    shingle_map: dict[tuple[str, ...], list[int]] = {}
    words_only = [t[0] for t in tokens]
    for i in range(n_tok - shingle_words + 1):
        key = tuple(words_only[i : i + shingle_words])
        shingle_map.setdefault(key, []).append(i)

    # Tìm các cặp (i1, i2) trùng nhau và mở rộng thành vùng liên tục (cho phép cách <= 12 từ sai khác)
    visited_pairs: set[tuple[int, int]] = set()
    raw_spans: list[dict[str, Any]] = []

    for i1 in range(n_tok - shingle_words + 1):
        key = tuple(words_only[i1 : i1 + shingle_words])
        occ = shingle_map.get(key)
        if not occ or len(occ) < 2:
            continue
        for i2 in occ:
            if i2 <= i1 + shingle_words:
                continue
            # Kiểm tra xem cặp (i1, i2) đã nằm trong vùng vừa mở rộng chưa
            bucket = (i1 // 8, i2 // 8)
            if bucket in visited_pairs:
                continue

            # Mở rộng lùi & tiến giữa [i1..] và [i2..]
            a1, a2 = i1, i2
            while a1 > 0 and a2 > 0 and words_only[a1 - 1] == words_only[a2 - 1] and a2 - 1 > a1:
                a1 -= 1
                a2 -= 1

            b1 = i1 + shingle_words
            b2 = i2 + shingle_words
            while b1 < n_tok and b2 < n_tok and b1 < a2:
                if words_only[b1] == words_only[b2]:
                    b1 += 1
                    b2 += 1
                else:
                    # Lookahead tối đa 8 từ để bỏ qua 1-2 từ sai khác OCR / chính tả
                    resync = None
                    for da in range(1, 8):
                        for db in range(1, 8):
                            if (
                                b1 + da + 3 <= n_tok
                                and b2 + db + 3 <= n_tok
                                and b1 + da < a2
                                and words_only[b1 + da : b1 + da + 3] == words_only[b2 + db : b2 + db + 3]
                            ):
                                resync = (da, db)
                                break
                        if resync:
                            break
                    if resync:
                        b1 += resync[0]
                        b2 += resync[1]
                    else:
                        break

            for k in range(a1 // 8, (b1 // 8) + 1):
                for m in range(a2 // 8, (b2 // 8) + 1):
                    visited_pairs.add((k, m))

            norm_str1 = " ".join(words_only[a1:b1])
            norm_str2 = " ".join(words_only[a2:b2])
            if len(norm_str1) < min_chars or len(norm_str2) < min_chars:
                continue

            sim = difflib.SequenceMatcher(None, words_only[a1:b1], words_only[a2:b2], autojunk=False).ratio()
            if sim < 0.70:
                continue

            raw_s1, raw_e1 = tokens[a1][1], tokens[b1 - 1][2]
            raw_s2, raw_e2 = tokens[a2][1], tokens[b2 - 1][2]
            # Hai bản sao của cùng một khối không thể chồng lên nhau: nếu chồng thì chỉ là một đoạn
            # tự lặp nhịp (vd câu trích dẫn tác giả "nhắc lại") bị khớp lệch với chính nó → bỏ.
            if raw_e1 > raw_s2:
                continue
            raw_spans.append({
                "pos1_start": raw_s1,
                "pos1_end": raw_e1,
                "pos2_start": raw_s2,
                "pos2_end": raw_e2,
                "line1_start": raw_text.count("\n", 0, raw_s1) + 1,
                "line2_start": raw_text.count("\n", 0, raw_s2) + 1,
                "chapter1": _chapter_at(headings, raw_s1),
                "chapter2": _chapter_at(headings, raw_s2),
                "norm_chars": len(norm_str1),
                "words_count": b1 - a1,
                "similarity": round(sim, 3),
                "head_excerpt": raw_text[raw_s1 : min(raw_e1, raw_s1 + 100)].replace("\n", " "),
                "tail_excerpt": raw_text[max(raw_s1, raw_e1 - 100) : raw_e1].replace("\n", " "),
            })

    # Gộp/lọc trùng các span chồng lên nhau (ưu tiên khối dài nhất)
    raw_spans.sort(key=lambda r: r["norm_chars"], reverse=True)
    kept: list[dict[str, Any]] = []
    for sp in raw_spans:
        overlap = any(
            (
                not (sp["pos1_end"] <= k["pos1_start"] or sp["pos1_start"] >= k["pos1_end"])
                and not (sp["pos2_end"] <= k["pos2_start"] or sp["pos2_start"] >= k["pos2_end"])
            )
            or (sp["pos1_start"] >= k["pos1_start"] and sp["pos2_end"] <= k["pos1_end"])
            or (sp["pos1_start"] >= k["pos2_start"] and sp["pos2_end"] <= k["pos2_end"])
            for k in kept
        )
        if not overlap:
            kept.append(sp)
    kept.sort(key=lambda r: r["pos1_start"])
    return kept


def _expand_span_for_tamngu(raw_text: str, s: int, e: int) -> tuple[int, int]:
    """Mở rộng span [s, e] trong tamngu.md ra biên <div class="tri-block">...</div> hoặc biên dòng."""
    len_txt = len(raw_text)
    s = max(0, min(s, len_txt))
    e = max(s, min(e, len_txt))

    # Nếu s đang nằm trong một <div class="tri-block">, lùi về đầu thẻ mở
    div_open = raw_text.rfind('<div class="tri-block">', 0, s + 1)
    div_close_before = raw_text.rfind("</div>", 0, s)
    if div_open != -1 and div_open > div_close_before:
        line_start = raw_text.rfind("\n", 0, div_open)
        s_out = line_start + 1 if line_start != -1 else div_open
    else:
        line_start = raw_text.rfind("\n", 0, s)
        s_out = line_start + 1 if line_start != -1 else 0

    # Nếu e đang nằm trong một <div class="tri-block">, tiến tới hết thẻ đóng </div>
    div_open_near_e = raw_text.rfind('<div class="tri-block">', 0, e + 1)
    div_close_before_e = raw_text.rfind("</div>", 0, e)
    if div_open_near_e != -1 and div_open_near_e > div_close_before_e:
        div_close_after = raw_text.find("</div>", e)
        e_out = div_close_after + len("</div>") if div_close_after != -1 else len_txt
    else:
        line_end = raw_text.find("\n", e)
        e_out = line_end if line_end != -1 else len_txt

    return s_out, e_out


def _clean_remove_second_occurrence(
    raw_text: str,
    findings: list[dict[str, Any]],
    *,
    is_tamngu: bool = False,
) -> str:
    """Tạo bản nháp đã loại bỏ bản sao (ưu tiên giữ bản có nhiều ngắt đoạn/xuống dòng hơn)."""
    if not findings:
        return raw_text
    cuts: list[tuple[int, int]] = []
    for f in findings:
        s1, e1 = f["pos1_start"], f["pos1_end"]
        s2, e2 = f["pos2_start"], f["pos2_end"]
        nl1 = raw_text[s1:e1].count("\n")
        nl2 = raw_text[s2:e2].count("\n")
        # Bỏ bản nào ít xuống dòng hơn (vd bản bị dồn thành 1 dòng khổng lồ); hoà thì bỏ bản 2
        if nl2 > nl1:
            cut_s, cut_e = s1, e1
        else:
            cut_s, cut_e = s2, e2
        if is_tamngu:
            cut_s, cut_e = _expand_span_for_tamngu(raw_text, cut_s, cut_e)
        cuts.append((cut_s, cut_e))

    # Gộp các vùng cắt giao nhau nếu mở rộng tri-block chồng mép
    cuts.sort(key=lambda x: x[0])
    merged_cuts: list[tuple[int, int]] = []
    for s0, s1 in cuts:
        if merged_cuts and s0 <= merged_cuts[-1][1]:
            merged_cuts[-1] = (merged_cuts[-1][0], max(merged_cuts[-1][1], s1))
        else:
            merged_cuts.append((s0, s1))

    out = raw_text
    for s0, s1 in reversed(merged_cuts):
        before = out[:s0].rstrip()
        after = out[s1:].lstrip()
        joiner = "\n\n" if before and after else ""
        out = before + joiner + after
    return out


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _extract_vi_check_text(raw_text: str, is_tamngu: bool) -> str:
    """Trích phần văn bản tiếng Việt giữ dòng để kiểm tra bảo toàn câu và heading."""
    if not is_tamngu:
        return "\n".join(
            l for l in raw_text.splitlines()
            if l.strip() != '<div style="page-break-before: always;"></div>'
        )
    kept_lines: list[str] = []
    for line in raw_text.splitlines():
        s = line.strip()
        if s.startswith('<p class="src-zh">') or s.startswith('<p class="pinyin">'):
            continue
        if s in ('<div class="tri-block">', "</div>", '<div style="page-break-before: always;"></div>'):
            continue
        clean = re.sub(r'^<p class="vi">(.*)</p>$', r"\1", s)
        if clean:
            kept_lines.append(clean)
    return "\n".join(kept_lines)


def _extract_sentences_min_len(text: str, min_len: int = 20) -> list[str]:
    out: list[str] = []
    for seg in re.split(r"[.!?\n…。！？]+", text):
        norm = _norm_ws(seg)
        if len(norm) >= min_len:
            out.append(norm)
    return out


def _heading_sequence(raw_text: str) -> list[tuple[int, str]]:
    return [
        (len(m.group(1)), _norm_ws(m.group(2)))
        for m in re.finditer(r"^(#{1,3})\s+(.+)$", raw_text, re.MULTILINE)
    ]


def _count_vi_content_units(raw_text: str, is_tamngu: bool) -> int:
    """Đếm số dòng/khối nội dung tiếng Việt (bỏ dòng trống & page-break div) để đối chiếu vi.md vs tamngu.md."""
    if not is_tamngu:
        return sum(
            1 for l in raw_text.splitlines()
            if l.strip() and l.strip() != '<div style="page-break-before: always;"></div>'
        )
    count = 0
    for line in raw_text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith('<p class="src-zh">') or s.startswith('<p class="pinyin">'):
            continue
        if s in ('<div class="tri-block">', "</div>", '<div style="page-break-before: always;"></div>'):
            continue
        if s.startswith('<p class="vi">') or s.startswith("#") or s.startswith("**") or s.startswith("*"):
            count += 1
        else:
            count += 1
    return count


def _is_heading_glued_sentence(sentence: str, headings: list[tuple[int, str]], dedup_norm: str) -> bool:
    """Cho phép ngoại lệ duy nhất: câu bị mất do tiêu đề dính câu đầu (vd extractor cũ ghép 'Chương 1 Nội dung...')."""
    s_clean = _norm_ws(re.sub(r"^#{1,3}\s+", "", sentence))
    for _, title in headings:
        if not title:
            continue
        for sep in (" ", ": ", " - ", ""):
            prefix = f"{title}{sep}"
            if prefix and s_clean.startswith(prefix):
                tail = _norm_ws(s_clean[len(prefix):])
                if len(tail) >= 15 and tail in dedup_norm:
                    return True
    return False


def verify_dedup_safety(
    orig_text: str,
    dedup_text: str,
    *,
    is_tamngu: bool = False,
    min_sentence_chars: int = 20,
    min_dup_chars: int = MIN_DUPLICATE_CHARS,
) -> dict[str, Any]:
    """Kiểm tra an toàn dedup: bảo toàn câu >=20 ký tự, heading giữ nguyên, và hết lặp."""
    orig_vi = _extract_vi_check_text(orig_text, is_tamngu)
    dedup_vi = _extract_vi_check_text(dedup_text, is_tamngu)
    dedup_norm = _norm_ws(dedup_vi)
    # Bản bỏ dấu '#' ở heading để kiểm tra khi tiêu đề & câu tách dòng
    dedup_no_hash_norm = _norm_ws(re.sub(r"(?m)^#{1,3}\s+", "", dedup_vi))

    orig_headings = _heading_sequence(orig_text)
    dedup_headings = _heading_sequence(dedup_text)
    headings_ok = orig_headings == dedup_headings

    missing_allowed: list[str] = []
    missing_rejected: list[str] = []
    seen_missing: set[str] = set()
    for sent in _extract_sentences_min_len(orig_vi, min_len=min_sentence_chars):
        sent_no_hash = _norm_ws(re.sub(r"^#{1,3}\s+", "", sent))
        if sent in dedup_norm or sent_no_hash in dedup_no_hash_norm:
            continue
        if sent in seen_missing:
            continue
        seen_missing.add(sent)
        if _is_heading_glued_sentence(sent, orig_headings, dedup_no_hash_norm):
            missing_allowed.append(sent)
        else:
            missing_rejected.append(sent)

    post_dups = find_duplicates_in_text(
        dedup_text,
        min_chars=min_dup_chars,
        is_tamngu=is_tamngu,
    )

    ok = (len(missing_rejected) == 0) and headings_ok and (len(post_dups) == 0)
    return {
        "ok": ok,
        "missing_allowed": missing_allowed,
        "missing_rejected": missing_rejected,
        "headings_ok": headings_ok,
        "orig_headings_count": len(orig_headings),
        "dedup_headings_count": len(dedup_headings),
        "post_dup_count": len(post_dups),
        "headings": dedup_headings,
        "content_units": _count_vi_content_units(dedup_text, is_tamngu),
    }


def _backup_before_dedup(src_path: Path, slug: str, date_str: str | None = None) -> Path:
    """Sao lưu file gốc vào working/_archive/<slug>_<filename>_before_dedup_<YYYYMMDD>.md."""
    stamp = date_str or datetime.now().strftime("%Y%m%d")
    archive_dir = PROJECT_ROOT / "working" / "_archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    stem = src_path.stem
    bak_path = archive_dir / f"{slug}_{stem}_before_dedup_{stamp}{src_path.suffix}"
    if bak_path.exists():
        stamp_hms = datetime.now().strftime("%Y%m%d_%H%M%S")
        bak_path = archive_dir / f"{slug}_{stem}_before_dedup_{stamp_hms}{src_path.suffix}"
    shutil.copy2(src_path, bak_path)
    return bak_path


def apply_dedup_to_books(
    *,
    book_slug: str | None = None,
    min_chars: int = MIN_DUPLICATE_CHARS,
    include_tamngu: bool = True,
) -> dict[str, Any]:
    """Tạo nháp, chạy đủ 3 kiểm tra an toàn (câu/heading/đồng bộ vi-tamngu) và ghi đè nếu đạt."""
    books_root = PROJECT_ROOT / "output" / "books"
    if not books_root.is_dir():
        return {"applied": [], "rejected": []}

    applied: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for bdir in sorted(books_root.iterdir()):
        if not bdir.is_dir():
            continue
        slug, title = _extract_book_slug_and_title(bdir)
        if book_slug and slug != book_slug and bdir.name != book_slug:
            continue

        final_dir = bdir / "final"
        targets = [final_dir / "vi.md"]
        if include_tamngu:
            targets.append(final_dir / "tamngu.md")

        candidates: list[dict[str, Any]] = []
        any_dup = False
        for fpath in targets:
            if not fpath.exists():
                continue
            orig_text = fpath.read_text(encoding="utf-8")
            is_tamngu = fpath.name == "tamngu.md"
            dups = find_duplicates_in_text(orig_text, min_chars=min_chars, is_tamngu=is_tamngu)
            if dups:
                any_dup = True
                dedup_text = _clean_remove_second_occurrence(orig_text, dups, is_tamngu=is_tamngu)
            else:
                dedup_text = orig_text
            safety = verify_dedup_safety(
                orig_text,
                dedup_text,
                is_tamngu=is_tamngu,
                min_dup_chars=min_chars,
            )
            candidates.append({
                "path": fpath,
                "is_tamngu": is_tamngu,
                "dups": dups,
                "orig_text": orig_text,
                "dedup_text": dedup_text,
                "safety": safety,
            })

        if not any_dup:
            continue

        reasons: list[str] = []
        for c in candidates:
            sf = c["safety"]
            fname = c["path"].name
            if sf["missing_rejected"]:
                reasons.append(
                    f"{fname}: mất {len(sf['missing_rejected'])} câu >=20 ký tự "
                    f"(vd: {sf['missing_rejected'][0][:80]!r})"
                )
            if not sf["headings_ok"]:
                reasons.append(
                    f"{fname}: thay đổi số/thứ tự heading ({sf['orig_headings_count']} -> {sf['dedup_headings_count']})"
                )
            if sf["post_dup_count"] > 0:
                reasons.append(f"{fname}: vẫn còn {sf['post_dup_count']} khối lặp sau dedup")

        # Kiểm tra 3: vi.md & tamngu.md phải khớp số chương và thứ tự chương
        vi_cand = next((c for c in candidates if not c["is_tamngu"]), None)
        tn_cand = next((c for c in candidates if c["is_tamngu"]), None)
        if vi_cand and tn_cand:
            if vi_cand["safety"]["headings"] != tn_cand["safety"]["headings"]:
                reasons.append(
                    f"Lệch chương giữa vi.md ({len(vi_cand['safety']['headings'])}) "
                    f"và tamngu.md ({len(tn_cand['safety']['headings'])})"
                )

        if reasons:
            print(f"❌ Từ chối --apply cho '{slug}':")
            for r_msg in reasons:
                print(f"   - {r_msg}")
            for c in candidates:
                for ms in c["safety"]["missing_rejected"]:
                    print(f"     [CÂU MẤT - {c['path'].name}] {ms}")
            rejected.append({"slug": slug, "title": title, "reasons": reasons})
            continue

        # Đạt cả 3 kiểm tra -> backup trước rồi mới ghi đè
        for c in candidates:
            if not c["dups"]:
                continue
            bak_path = _backup_before_dedup(c["path"], slug)
            c["path"].write_text(c["dedup_text"], encoding="utf-8")
            applied.append({
                "slug": slug,
                "file": str(c["path"]),
                "backup": str(bak_path),
                "removed_blocks": len(c["dups"]),
                "missing_allowed": c["safety"]["missing_allowed"],
            })
            print(
                f"✅ Đã áp dụng dedup '{c['path'].name}' cho '{slug}' "
                f"(bỏ {len(c['dups'])} khối lặp | backup: {bak_path})"
            )

    return {"applied": applied, "rejected": rejected}


def scan_books(
    *,
    book_slug: str | None = None,
    min_chars: int = MIN_DUPLICATE_CHARS,
    include_tamngu: bool = True,
    draft_dedup: bool = False,
) -> list[dict[str, Any]]:
    books_root = PROJECT_ROOT / "output" / "books"
    if not books_root.is_dir():
        return []

    results: list[dict[str, Any]] = []
    for bdir in sorted(books_root.iterdir()):
        if not bdir.is_dir():
            continue
        slug, title = _extract_book_slug_and_title(bdir)
        if book_slug and slug != book_slug and bdir.name != book_slug:
            continue

        final_dir = bdir / "final"
        targets = [final_dir / "vi.md"]
        if include_tamngu:
            targets.append(final_dir / "tamngu.md")

        for fpath in targets:
            if not fpath.exists():
                continue
            raw = fpath.read_text(encoding="utf-8")
            dups = find_duplicates_in_text(
                raw,
                min_chars=min_chars,
                is_tamngu=(fpath.name == "tamngu.md"),
            )
            results.append({
                "slug": slug,
                "title": title,
                "file": str(fpath.relative_to(PROJECT_ROOT)),
                "file_name": fpath.name,
                "duplicates": dups,
            })
            if dups and draft_dedup:
                is_tn = fpath.name == "tamngu.md"
                dedup_text = _clean_remove_second_occurrence(raw, dups, is_tamngu=is_tn)
                tmp_dir = PROJECT_ROOT / "working" / "tmp"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                stem_tag = "tamngu" if is_tn else "vi"
                draft_path = tmp_dir / f"{slug}_{stem_tag}_dedup.md"
                draft_path.write_text(dedup_text, encoding="utf-8")
                diff_lines = list(
                    difflib.unified_diff(
                        raw.splitlines(keepends=True),
                        dedup_text.splitlines(keepends=True),
                        fromfile=f"{slug}/final/{fpath.name}",
                        tofile=f"{slug}_{stem_tag}_dedup.md",
                        n=2,
                    )
                )
                diff_name = f"{slug}_dedup.diff" if not is_tn else f"{slug}_tamngu_dedup.diff"
                diff_path = tmp_dir / diff_name
                diff_path.write_text("".join(diff_lines), encoding="utf-8")
                print(f"📝 Đã xuất bản nháp dedup + diff: {draft_path} | {diff_path}")

    return results


def write_report(results: list[dict[str, Any]], out_path: Path, min_chars: int) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with_dups = [r for r in results if r["duplicates"]]
    lines = [
        "# Báo cáo phát hiện khối văn bản lặp trong bản dịch (`final/vi.md` & `final/tamngu.md`)",
        "",
        f"- Ngưỡng khối lặp tối thiểu: **{min_chars} ký tự** (chuẩn hoá bỏ xuống dòng/khoảng trắng thừa)",
        f"- Tổng file đã quét: **{len(results)}** | Số file phát hiện lặp: **{len(with_dups)}**",
        "",
    ]
    if not with_dups:
        lines.append("✅ Không phát hiện khối lặp dài nào đạt ngưỡng.")
    else:
        lines.extend([
            "## Tổng quan các file có lặp",
            "",
            "| Slug | File | Số khối lặp | Tổng ký tự lặp |",
            "|---|---|---:|---:|",
        ])
        for r in with_dups:
            tot_c = sum(d["norm_chars"] for d in r["duplicates"])
            lines.append(f"| `{r['slug']}` | `{r['file']}` | {len(r['duplicates'])} | {tot_c} |")
        lines.append("")

        for r in with_dups:
            lines.append(f"## `{r['slug']}` — `{r['file']}`")
            lines.append("")
            for idx, d in enumerate(r["duplicates"], 1):
                lines.extend([
                    f"### Khối lặp #{idx}: {d['norm_chars']} ký tự ({d['words_count']} từ), độ giống {d['similarity']:.3f}",
                    f"- **Lần 1**: chương `{d['chapter1']}` — dòng {d['line1_start']}, char `{d['pos1_start']}..{d['pos1_end']}`",
                    f"- **Lần 2**: chương `{d['chapter2']}` — dòng {d['line2_start']}, char `{d['pos2_start']}..{d['pos2_end']}`",
                    f"- **Đầu khối**: `{d['head_excerpt']}...`",
                    f"- **Cuối khối**: `...{d['tail_excerpt']}`",
                    "",
                ])
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def main():
    parser = argparse.ArgumentParser(description="Tìm khối văn bản lặp dài trong bản dịch")
    parser.add_argument("--book", default=None, help="Slug hoặc tên thư mục sách")
    parser.add_argument("--all", action="store_true", help="Quét toàn bộ sách trong output/books/")
    parser.add_argument("--min-chars", type=int, default=MIN_DUPLICATE_CHARS, help="Ngưỡng độ dài tối thiểu (default: 300)")
    parser.add_argument("--draft-dedup", action="store_true", help="Ghi bản nháp dedup + .diff vào working/tmp/ cho sách có lặp")
    parser.add_argument("--apply", action="store_true", help="Áp dụng dedup lên final/vi.md & tamngu.md sau khi qua 3 kiểm tra an toàn (tự sao lưu vào working/_archive/)")
    parser.add_argument("--out", default=str(PROJECT_ROOT / "working" / "qa" / "duplicate_passages.md"))
    args = parser.parse_args()

    if not args.all and not args.book:
        parser.error("Cần truyền --book <slug> hoặc --all")

    apply_res = None
    if args.apply:
        apply_res = apply_dedup_to_books(
            book_slug=None if args.all else args.book,
            min_chars=args.min_chars,
            include_tamngu=True,
        )

    res = scan_books(
        book_slug=None if args.all else args.book,
        min_chars=args.min_chars,
        include_tamngu=True,
        draft_dedup=args.draft_dedup,
    )
    out = write_report(res, Path(args.out), args.min_chars)
    total_dups = sum(len(r["duplicates"]) for r in res)
    print(f"📊 Đã quét {len(res)} file → phát hiện {total_dups} khối lặp (>= {args.min_chars} chars). Báo cáo: {out}")

    if apply_res and apply_res["rejected"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
