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


def _clean_remove_second_occurrence(raw_text: str, findings: list[dict[str, Any]]) -> str:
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
            cuts.append((s1, e1))
        else:
            cuts.append((s2, e2))

    cuts.sort(key=lambda x: x[0], reverse=True)
    out = raw_text
    for s0, s1 in cuts:
        before = out[:s0].rstrip()
        after = out[s1:].lstrip()
        joiner = "\n\n" if before and after else ""
        out = before + joiner + after
    return out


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
            if dups and draft_dedup and fpath.name == "vi.md":
                dedup_text = _clean_remove_second_occurrence(raw, dups)
                tmp_dir = PROJECT_ROOT / "working" / "tmp"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                draft_path = tmp_dir / f"{slug}_vi_dedup.md"
                draft_path.write_text(dedup_text, encoding="utf-8")
                diff_lines = list(
                    difflib.unified_diff(
                        raw.splitlines(keepends=True),
                        dedup_text.splitlines(keepends=True),
                        fromfile=f"{slug}/final/vi.md",
                        tofile=f"{slug}_vi_dedup.md",
                        n=2,
                    )
                )
                diff_path = tmp_dir / f"{slug}_dedup.diff"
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
    parser.add_argument("--out", default=str(PROJECT_ROOT / "working" / "qa" / "duplicate_passages.md"))
    args = parser.parse_args()

    if not args.all and not args.book:
        parser.error("Cần truyền --book <slug> hoặc --all")

    res = scan_books(
        book_slug=None if args.all else args.book,
        min_chars=args.min_chars,
        include_tamngu=True,
        draft_dedup=args.draft_dedup,
    )
    out = write_report(res, Path(args.out), args.min_chars)
    total_dups = sum(len(r["duplicates"]) for r in res)
    print(f"📊 Đã quét {len(res)} file → phát hiện {total_dups} khối lặp (>= {args.min_chars} chars). Báo cáo: {out}")


if __name__ == "__main__":
    main()
