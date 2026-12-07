"""
tidy_workspace.py - Kiểm kê, lưu trữ an toàn và hoàn tác dọn dẹp workspace.

Nguyên tắc:
- KHÔNG xoá vĩnh viễn dữ liệu làm việc (chỉ xoá cache __pycache__/.pytest_cache và thư mục rỗng).
- Chuyển mọi file/thư mục cần dọn vào `working/_archive/2026-12-07/`, giữ nguyên đường dẫn con tương đối.
- Luôn grep kiểm tra tham chiếu trong mã nguồn/config trước khi đưa vào kế hoạch di chuyển.
- Ghi `working/_archive/2026-12-07/MANIFEST.md` để hỗ trợ `--restore <manifest>` bất cứ lúc nào.

Ví dụ:
    .venv\\Scripts\\python.exe scripts\\tidy_workspace.py --plan
    .venv\\Scripts\\python.exe scripts\\tidy_workspace.py --apply --yes
    .venv\\Scripts\\python.exe scripts\\tidy_workspace.py --restore working\\_archive\\2026-12-07\\MANIFEST.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ARCHIVE_TAG = "2026-12-07"
ARCHIVE_ROOT = PROJECT_ROOT / "working" / "_archive" / ARCHIVE_TAG

# Các thư mục/tệp tuyệt đối không đụng trong working/ cấp gốc
PROTECTED_WORKING_DIRS = {
    "extracted",
    "chunks",
    "progress",
    "progress_audio",
    "qa",
    "qa_audio",
    "profile",
    "voices_cache",
    "lora",
    "preview_cache",
    "tmp",
    "_archive",
    "venv-vieneu",
    "venv-ocr",
}

# Các mục giữ nguyên trong working/tmp/
PROTECTED_TMP_ITEMS = {
    "dac-nhan-tam_vi_dedup.md",
    "dac-nhan-tam_dedup.diff",
    "zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing_vi_dedup.md",
    "zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing_dedup.diff",
    "zuo-yi-ge-you-feng-gu-de-nu-zi-wan-qing_vi_dedup.md",
    "zuo-yi-ge-you-feng-gu-de-nu-zi-wan-qing_dedup.diff",
    "dac-nhan-tam_reextract",
    "reextract_check",
    "venv-vieneu-freeze-before.txt",
    "spot_check_20.md",
    "spot_check_20.json",
    "demucs_cache",
}

# Script nháp hữu ích có thể cân nhắc đưa vào scripts/ (báo riêng cho người dùng duyệt)
USEFUL_SCRIPT_CANDIDATES = {
    "bench_batch.py": "scripts/audiobook/bench_batch.py",
    "check_all_epubs.py": "scripts/qa/check_all_epubs.py",
    "spot_check_confirm.py": "scripts/audiobook/spot_check_confirm.py",
}

# Vùng grep tham chiếu
REF_SEARCH_PATHS = [
    "scripts",
    "tests",
    ".commandcode",
    ".opencode",
    "desktop",
    "AGENTS.md",
]
REF_EXTS = {".py", ".md", ".cs", ".xaml", ".json", ".bat", ".ps1"}
SKIP_WALK_DIRS = {".venv", "venv-vieneu", "venv-ocr", ".git", "node_modules", "bin", "obj", "__pycache__"}

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


@dataclass
class PlanItem:
    group: str
    subgroup: str
    action: str  # MOVE_ARCHIVE | DELETE_EMPTY_DIR | DELETE_CACHE | REPORT_ONLY | KEPT_REFERENCED
    src_rel: str
    dst_rel: str
    file_count: int
    size_bytes: int
    mtime_str: str
    note: str = ""
    refs: list[str] = field(default_factory=list)


def _dir_stats(path: Path) -> tuple[int, int, str]:
    """Trả về (file_count, total_bytes, latest_mtime_str) cho file hoặc thư mục."""
    if not path.exists():
        return 0, 0, ""
    if path.is_file():
        st = path.stat()
        return 1, st.st_size, datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    cnt = 0
    total = 0
    latest = path.stat().st_mtime
    for dp, _, fns in os.walk(path):
        for fn in fns:
            fp = Path(dp) / fn
            try:
                st = fp.stat()
                cnt += 1
                total += st.st_size
                if st.st_mtime > latest:
                    latest = st.st_mtime
            except OSError:
                pass
    return cnt, total, datetime.fromtimestamp(latest).strftime("%Y-%m-%d %H:%M:%S")


def _fmt_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _load_reference_corpus() -> list[tuple[str, str]]:
    """Đọc toàn bộ văn bản trong các thư mục/file cấu hình để grep tham chiếu."""
    corpus: list[tuple[str, str]] = []
    self_rel = "scripts/tidy_workspace.py"
    for entry in REF_SEARCH_PATHS:
        target = PROJECT_ROOT / entry
        if not target.exists():
            continue
        if target.is_file():
            try:
                corpus.append((entry, target.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                pass
            continue
        for dp, dirnames, fns in os.walk(target):
            dirnames[:] = [d for d in dirnames if d not in SKIP_WALK_DIRS]
            for fn in fns:
                fp = Path(dp) / fn
                if fp.suffix.lower() not in REF_EXTS:
                    continue
                rel = fp.relative_to(PROJECT_ROOT).as_posix()
                if rel == self_rel:
                    continue
                try:
                    corpus.append((rel, fp.read_text(encoding="utf-8", errors="ignore")))
                except OSError:
                    pass
    return corpus


def _find_refs(name: str, corpus: list[tuple[str, str]]) -> list[str]:
    """Tìm nơi tham chiếu chính xác tới tên file/thư mục (bỏ qua trùng tên quá chung)."""
    if not name or len(name) < 4:
        return []
    hits: list[str] = []
    # Tìm theo tên chính xác hoặc ranh giới từ/đường dẫn
    pat = re.compile(rf"(?<![A-Za-z0-9_.-]){re.escape(name)}(?![A-Za-z0-9_.-])")
    for rel, txt in corpus:
        if pat.search(txt):
            hits.append(rel)
    return hits


def _classify_working_root_item(name: str, is_dir: bool, is_empty: bool) -> str:
    if is_empty:
        return "Thư mục rỗng"
    if name.startswith("glossary_backup_"):
        return "Sao lưu glossary cũ"
    if name.startswith("glossary_prompt_") and name.endswith(".txt"):
        return "Glossary prompt cũ"
    if name.endswith(".epub"):
        return "EPUB thử"
    if name.endswith(".log") or name.endswith(".pid") or name == "_logs":
        return "Log / PID"
    if name.endswith(".py"):
        return "Script nháp"
    if name.endswith((".txt", ".json", ".md")):
        return "Text / kiểm tra lẻ"
    if is_dir:
        return "Thư mục thử / tạm cũ"
    return "Khác"


def _load_book_metadata_map() -> dict[str, dict]:
    """Đọc output/books/*/metadata.json lập bảng ánh xạ title/folder_name -> info."""
    mapping: dict[str, dict] = {}
    books_dir = PROJECT_ROOT / "output" / "books"
    if not books_dir.is_dir():
        return mapping
    for bdir in sorted(books_dir.iterdir()):
        mpath = bdir / "metadata.json"
        if not mpath.exists():
            continue
        try:
            meta = json.loads(mpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        info = {"dir": bdir, "meta": meta, "slug": str(meta.get("slug") or "")}
        mapping[bdir.name] = info
        if meta.get("title"):
            mapping[str(meta["title"])] = info
        if meta.get("source_file"):
            mapping[Path(str(meta["source_file"])).stem] = info
    return mapping


def _build_plan() -> tuple[list[PlanItem], dict]:
    corpus = _load_reference_corpus()
    book_map = _load_book_metadata_map()
    items: list[PlanItem] = []

    # --- Nhóm A: working/ cấp gốc ---
    working_dir = PROJECT_ROOT / "working"
    if working_dir.is_dir():
        for entry in sorted(working_dir.iterdir(), key=lambda p: p.name.lower()):
            name = entry.name
            if name in PROTECTED_WORKING_DIRS:
                continue
            if name == "__pycache__":
                continue  # xử lý ở Nhóm E
            rel = entry.relative_to(PROJECT_ROOT).as_posix()
            cnt, sz, mt = _dir_stats(entry)
            is_empty = entry.is_dir() and cnt == 0
            subgrp = _classify_working_root_item(name, entry.is_dir(), is_empty)
            refs = _find_refs(name, corpus)
            if refs:
                items.append(PlanItem(
                    group="A (working/)",
                    subgroup=subgrp,
                    action="KEPT_REFERENCED",
                    src_rel=rel,
                    dst_rel="",
                    file_count=cnt,
                    size_bytes=sz,
                    mtime_str=mt,
                    note="Giữ lại vì có tham chiếu trong mã/config",
                    refs=refs,
                ))
                continue
            if is_empty:
                items.append(PlanItem(
                    group="A (working/)",
                    subgroup=subgrp,
                    action="DELETE_EMPTY_DIR",
                    src_rel=rel,
                    dst_rel="",
                    file_count=0,
                    size_bytes=0,
                    mtime_str=mt,
                    note="Thư mục rỗng",
                ))
            else:
                dst = (ARCHIVE_ROOT / rel).relative_to(PROJECT_ROOT).as_posix()
                note = ""
                if subgrp == "Glossary prompt cũ":
                    note = "Tệp prompt sinh tự động cho sách cũ; có thể sinh lại bằng generate_glossary.py"
                items.append(PlanItem(
                    group="A (working/)",
                    subgroup=subgrp,
                    action="MOVE_ARCHIVE",
                    src_rel=rel,
                    dst_rel=dst,
                    file_count=cnt,
                    size_bytes=sz,
                    mtime_str=mt,
                    note=note,
                ))

    # --- Nhóm B: working/tmp/ ---
    tmp_dir = working_dir / "tmp"
    useful_candidates_found: list[dict] = []
    if tmp_dir.is_dir():
        for entry in sorted(tmp_dir.iterdir(), key=lambda p: p.name.lower()):
            name = entry.name
            if name in PROTECTED_TMP_ITEMS:
                continue
            rel = entry.relative_to(PROJECT_ROOT).as_posix()
            cnt, sz, mt = _dir_stats(entry)
            is_empty = entry.is_dir() and cnt == 0
            if is_empty:
                items.append(PlanItem(
                    group="B (working/tmp/)",
                    subgroup="Thư mục rỗng",
                    action="DELETE_EMPTY_DIR",
                    src_rel=rel,
                    dst_rel="",
                    file_count=0,
                    size_bytes=0,
                    mtime_str=mt,
                    note="Thư mục rỗng",
                ))
                continue
            refs = _find_refs(name, corpus)
            if name in USEFUL_SCRIPT_CANDIDATES:
                useful_candidates_found.append({
                    "name": name,
                    "src_rel": rel,
                    "suggested_dst": USEFUL_SCRIPT_CANDIDATES[name],
                    "size_bytes": sz,
                    "mtime": mt,
                })
            if refs:
                items.append(PlanItem(
                    group="B (working/tmp/)",
                    subgroup="Đang tham chiếu",
                    action="KEPT_REFERENCED",
                    src_rel=rel,
                    dst_rel="",
                    file_count=cnt,
                    size_bytes=sz,
                    mtime_str=mt,
                    note="Giữ lại vì có tham chiếu",
                    refs=refs,
                ))
                continue
            else:
                subgrp = "Script thử / tiện ích" if name.endswith(".py") else (
                    "Thư mục tạm cũ" if entry.is_dir() else "File tạm / log cũ"
                )
                dst = (ARCHIVE_ROOT / rel).relative_to(PROJECT_ROOT).as_posix()
                note = f"Ứng viên đưa vào {USEFUL_SCRIPT_CANDIDATES[name]} (hỏi duyệt)" if name in USEFUL_SCRIPT_CANDIDATES else ""
                items.append(PlanItem(
                    group="B (working/tmp/)",
                    subgroup=subgrp,
                    action="MOVE_ARCHIVE",
                    src_rel=rel,
                    dst_rel=dst,
                    file_count=cnt,
                    size_bytes=sz,
                    mtime_str=mt,
                    note=note,
                ))

    # --- Nhóm C: working/progress_audio/ ---
    pa_dir = working_dir / "progress_audio"
    if pa_dir.is_dir():
        for entry in sorted(pa_dir.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_dir():
                continue
            name = entry.name
            rel = entry.relative_to(PROJECT_ROOT).as_posix()
            cnt, sz, mt = _dir_stats(entry)
            if name == "long-test.json" or name.endswith(".bak"):
                dst = (ARCHIVE_ROOT / rel).relative_to(PROJECT_ROOT).as_posix()
                items.append(PlanItem(
                    group="C (progress_audio/)",
                    subgroup="Test / Backup cũ",
                    action="MOVE_ARCHIVE",
                    src_rel=rel,
                    dst_rel=dst,
                    file_count=cnt,
                    size_bytes=sz,
                    mtime_str=mt,
                    note="File test/bak không còn dùng",
                ))
                continue
            if _CJK_RE.search(name) and name.endswith(".json"):
                stem = entry.stem
                binfo = book_map.get(stem)
                slug = binfo["slug"] if binfo else ""
                slug_file = (pa_dir / f"{slug}.json") if slug else None
                try:
                    cn_data = json.loads(entry.read_text(encoding="utf-8"))
                except Exception:
                    cn_data = {}
                cn_chaps = list(cn_data.get("completed_chapters") or [])
                cn_fp = (cn_data.get("audio_metadata") or {}).get("source_fingerprint", "")

                if slug_file and slug_file.exists():
                    try:
                        sl_data = json.loads(slug_file.read_text(encoding="utf-8"))
                    except Exception:
                        sl_data = {}
                    sl_chaps = list(sl_data.get("completed_chapters") or [])
                    sl_fp = (sl_data.get("audio_metadata") or {}).get("source_fingerprint", "")
                    cn_mtime = entry.stat().st_mtime
                    sl_mtime = slug_file.stat().st_mtime

                    is_identical = (cn_chaps == sl_chaps and cn_fp == sl_fp)
                    is_strict_older_subset = (
                        cn_mtime <= sl_mtime
                        and set(cn_chaps).issubset(set(sl_chaps))
                        and len(cn_chaps) <= len(sl_chaps)
                    )
                    if is_identical or is_strict_older_subset:
                        dst = (ARCHIVE_ROOT / rel).relative_to(PROJECT_ROOT).as_posix()
                        items.append(PlanItem(
                            group="C (progress_audio/)",
                            subgroup="File CN trùng/cũ hơn slug",
                            action="MOVE_ARCHIVE",
                            src_rel=rel,
                            dst_rel=dst,
                            file_count=cnt,
                            size_bytes=sz,
                            mtime_str=mt,
                            note=f"Cũ hơn/tập con của {slug}.json ({len(cn_chaps)} vs {len(sl_chaps)} chương)",
                        ))
                    else:
                        items.append(PlanItem(
                            group="C (progress_audio/)",
                            subgroup="File CN khác / mới hơn slug",
                            action="REPORT_ONLY",
                            src_rel=rel,
                            dst_rel="",
                            file_count=cnt,
                            size_bytes=sz,
                            mtime_str=mt,
                            note=(
                                f"KHÁC/MỚI HƠN {slug}.json (mtime CN={mt} vs slug="
                                f"{datetime.fromtimestamp(sl_mtime).strftime('%Y-%m-%d %H:%M:%S')}, "
                                f"chương {len(cn_chaps)} vs {len(sl_chaps)}, fingerprint {'khớp' if cn_fp == sl_fp else 'khác'})"
                            ),
                        ))
                else:
                    items.append(PlanItem(
                        group="C (progress_audio/)",
                        subgroup="File CN chưa có file slug",
                        action="REPORT_ONLY",
                        src_rel=rel,
                        dst_rel="",
                        file_count=cnt,
                        size_bytes=sz,
                        mtime_str=mt,
                        note=f"Chưa có {slug or '?'} .json tương ứng ({len(cn_chaps)} chương) — giữ nguyên chờ duyệt",
                    ))

    # --- Nhóm D: Thư mục đặt nhầm chỗ ---
    # 1) scripts/core/voices/ & scripts/core/
    sc_voices = PROJECT_ROOT / "scripts" / "core" / "voices"
    sc_core = PROJECT_ROOT / "scripts" / "core"
    for p in (sc_voices, sc_core):
        if p.exists():
            cnt, sz, mt = _dir_stats(p)
            rel = p.relative_to(PROJECT_ROOT).as_posix()
            if cnt == 0:
                items.append(PlanItem(
                    group="D (đặt nhầm chỗ)",
                    subgroup="Thư mục rỗng trong scripts/",
                    action="DELETE_EMPTY_DIR",
                    src_rel=rel,
                    dst_rel="",
                    file_count=0,
                    size_bytes=0,
                    mtime_str=mt,
                    note="Sinh do đường dẫn tương đối cũ; thư mục rỗng",
                ))
            else:
                items.append(PlanItem(
                    group="D (đặt nhầm chỗ)",
                    subgroup="Thư mục lạ có dữ liệu",
                    action="REPORT_ONLY",
                    src_rel=rel,
                    dst_rel="",
                    file_count=cnt,
                    size_bytes=sz,
                    mtime_str=mt,
                    note="Không rỗng — báo người dùng kiểm tra",
                ))

    # 2) scripts/output/output/
    sc_out = PROJECT_ROOT / "scripts" / "output" / "output"
    if sc_out.exists():
        cnt, sz, mt = _dir_stats(sc_out)
        rel = sc_out.relative_to(PROJECT_ROOT).as_posix()
        items.append(PlanItem(
            group="D (đặt nhầm chỗ)",
            subgroup="Thư mục rỗng trong scripts/",
            action="DELETE_EMPTY_DIR" if cnt == 0 else "REPORT_ONLY",
            src_rel=rel,
            dst_rel="",
            file_count=cnt,
            size_bytes=sz,
            mtime_str=mt,
            note="Sinh do đường dẫn tương đối cũ; thư mục rỗng" if cnt == 0 else "Không rỗng — kiểm tra",
        ))

    # 3) scripts/process/working/
    sc_proc_w = PROJECT_ROOT / "scripts" / "process" / "working"
    if sc_proc_w.exists():
        for f in sorted(sc_proc_w.iterdir()):
            rel = f.relative_to(PROJECT_ROOT).as_posix()
            cnt, sz, mt = _dir_stats(f)
            dst = (ARCHIVE_ROOT / rel).relative_to(PROJECT_ROOT).as_posix()
            items.append(PlanItem(
                group="D (đặt nhầm chỗ)",
                subgroup="File nháp lạc vào scripts/process/working/",
                action="MOVE_ARCHIVE",
                src_rel=rel,
                dst_rel=dst,
                file_count=cnt,
                size_bytes=sz,
                mtime_str=mt,
                note="Chuyển file vào lưu trữ rồi xoá thư mục rỗng scripts/process/working/",
            ))
        cnt_pw, sz_pw, mt_pw = _dir_stats(sc_proc_w)
        items.append(PlanItem(
            group="D (đặt nhầm chỗ)",
            subgroup="Thư mục rỗng sau khi chuyển",
            action="DELETE_EMPTY_DIR",
            src_rel=sc_proc_w.relative_to(PROJECT_ROOT).as_posix(),
            dst_rel="",
            file_count=0,
            size_bytes=0,
            mtime_str=mt_pw,
            note="Xoá sau khi chuyển file bên trong vào lưu trữ",
        ))

    # 4) output/you-duo-xiang-yao-jiu-you-duo-xing-fu-wan-qing/
    extra_out = PROJECT_ROOT / "output" / "you-duo-xiang-yao-jiu-you-duo-xing-fu-wan-qing"
    if extra_out.exists():
        rel = extra_out.relative_to(PROJECT_ROOT).as_posix()
        cnt, sz, mt = _dir_stats(extra_out)
        # Tìm bản chính theo slug you-duo-xiang-jiu-you-duo-xing-fu
        canonical = None
        for info in book_map.values():
            if info["slug"] == "you-duo-xiang-jiu-you-duo-xing-fu":
                canonical = info["dir"]
                break
        if canonical and canonical.exists():
            can_vi = canonical / "final" / "vi.md"
            ext_vi = extra_out / "you-duo-xiang-yao-jiu-you-duo-xing-fu-wan-qing-vi.md"
            extra_mt = extra_out.stat().st_mtime
            if ext_vi.exists():
                extra_mt = ext_vi.stat().st_mtime
            can_mt = can_vi.stat().st_mtime if can_vi.exists() else canonical.stat().st_mtime
            can_mt_str = datetime.fromtimestamp(can_mt).strftime("%Y-%m-%d %H:%M:%S")
            same_content = (
                can_vi.exists()
                and ext_vi.exists()
                and hashlib.sha256(can_vi.read_bytes()).hexdigest() == hashlib.sha256(ext_vi.read_bytes()).hexdigest()
            )
            if same_content or extra_mt < can_mt:
                dst = (ARCHIVE_ROOT / rel).relative_to(PROJECT_ROOT).as_posix()
                items.append(PlanItem(
                    group="D (đặt nhầm chỗ)",
                    subgroup="Output lạc ngoài output/books/",
                    action="MOVE_ARCHIVE",
                    src_rel=rel,
                    dst_rel=dst,
                    file_count=cnt,
                    size_bytes=sz,
                    mtime_str=mt,
                    note=(
                        f"Bản cũ hơn ({mt}) so với {canonical.relative_to(PROJECT_ROOT).as_posix()} "
                        f"({can_mt_str}, vi.md {ext_vi.stat().st_size:,} B vs {can_vi.stat().st_size:,} B)"
                    ),
                ))
            else:
                items.append(PlanItem(
                    group="D (đặt nhầm chỗ)",
                    subgroup="Output lạc ngoài output/books/",
                    action="REPORT_ONLY",
                    src_rel=rel,
                    dst_rel="",
                    file_count=cnt,
                    size_bytes=sz,
                    mtime_str=mt,
                    note=f"Mới hơn hoặc khác bản chính ({can_mt_str}) — báo người dùng",
                ))
        else:
            items.append(PlanItem(
                group="D (đặt nhầm chỗ)",
                subgroup="Output lạc ngoài output/books/",
                action="REPORT_ONLY",
                src_rel=rel,
                dst_rel="",
                file_count=cnt,
                size_bytes=sz,
                mtime_str=mt,
                note="Không tìm thấy bản đối chiếu trong output/books/",
            ))

    # 5) output/preview/
    out_prev = PROJECT_ROOT / "output" / "preview"
    if out_prev.exists():
        cnt, sz, mt = _dir_stats(out_prev)
        rel = out_prev.relative_to(PROJECT_ROOT).as_posix()
        items.append(PlanItem(
            group="D (đặt nhầm chỗ)",
            subgroup="Thư mục rỗng trong output/",
            action="DELETE_EMPTY_DIR" if cnt == 0 else "REPORT_ONLY",
            src_rel=rel,
            dst_rel="",
            file_count=cnt,
            size_bytes=sz,
            mtime_str=mt,
            note="Thư mục rỗng" if cnt == 0 else "Có nội dung — cần báo người dùng",
        ))

    # --- Nhóm E: Cache __pycache__ & .pytest_cache (trừ venv) ---
    for dp, dirnames, _ in os.walk(PROJECT_ROOT):
        dirnames[:] = [d for d in dirnames if d not in (".venv", "venv-vieneu", "venv-ocr", ".git", "node_modules")]
        for d in sorted(list(dirnames)):
            if d in ("__pycache__", ".pytest_cache"):
                p = Path(dp) / d
                rel = p.relative_to(PROJECT_ROOT).as_posix()
                # Tránh xoá trùng nếu cha trong working/ đã nằm trong plan MOVE_ARCHIVE
                if rel.startswith("working/") and any(
                    rel.startswith(it.src_rel + "/") and it.action == "MOVE_ARCHIVE"
                    for it in items
                ):
                    dirnames.remove(d)
                    continue
                cnt, sz, mt = _dir_stats(p)
                items.append(PlanItem(
                    group="E (cache)",
                    subgroup=d,
                    action="DELETE_CACHE",
                    src_rel=rel,
                    dst_rel="",
                    file_count=cnt,
                    size_bytes=sz,
                    mtime_str=mt,
                    note="Cache tự sinh Python/pytest",
                ))
                dirnames.remove(d)

    meta_info = {"useful_candidates": useful_candidates_found}
    return items, meta_info


def _print_plan(items: list[PlanItem], meta_info: dict) -> None:
    print("=== KẾ HOẠCH DỌN DẸP WORKSPACE (--plan, CHƯA THAY ĐỔI GÌ) ===\n")
    by_group: dict[str, dict] = {}
    for it in items:
        g = by_group.setdefault(it.group, {"move_items": 0, "move_files": 0, "move_bytes": 0, "del_dirs": 0, "cache_dirs": 0, "cache_files": 0, "cache_bytes": 0, "kept_ref": 0, "report": 0})
        if it.action == "MOVE_ARCHIVE":
            g["move_items"] += 1
            g["move_files"] += it.file_count
            g["move_bytes"] += it.size_bytes
        elif it.action == "DELETE_EMPTY_DIR":
            g["del_dirs"] += 1
        elif it.action == "DELETE_CACHE":
            g["cache_dirs"] += 1
            g["cache_files"] += it.file_count
            g["cache_bytes"] += it.size_bytes
        elif it.action == "KEPT_REFERENCED":
            g["kept_ref"] += 1
        elif it.action == "REPORT_ONLY":
            g["report"] += 1

    print("| Nhóm | Mục lưu trữ | Số file lưu trữ | Dung lượng lưu trữ | Thư mục rỗng xoá | Cache xoá | Giữ lại (tham chiếu / cần hỏi) |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    tot_files = 0
    tot_bytes = 0
    for grp, s in by_group.items():
        tot_files += s["move_files"]
        tot_bytes += s["move_bytes"]
        cache_str = f"{s['cache_dirs']} ({_fmt_size(s['cache_bytes'])})" if s["cache_dirs"] else "0"
        print(
            f"| {grp} | {s['move_items']} | {s['move_files']} | {_fmt_size(s['move_bytes'])} | "
            f"{s['del_dirs']} | {cache_str} | {s['kept_ref'] + s['report']} |"
        )
    print(f"\nTổng đề xuất chuyển vào `working/_archive/{ARCHIVE_TAG}/`: **{tot_files} files**, **{_fmt_size(tot_bytes)}**.")

    for action_label, title in [
        ("MOVE_ARCHIVE", "1. Danh sách chuyển vào lưu trữ (MOVE_ARCHIVE)"),
        ("DELETE_EMPTY_DIR", "2. Thư mục rỗng đề xuất xoá (DELETE_EMPTY_DIR)"),
        ("DELETE_CACHE", "3. Thư mục cache tự sinh xoá (DELETE_CACHE)"),
        ("KEPT_REFERENCED", "4. Giữ lại do có tham chiếu (KEPT_REFERENCED)"),
        ("REPORT_ONLY", "5. Mục khác/chưa có bản slug — KHÔNG đụng, báo người dùng (REPORT_ONLY)"),
    ]:
        sub = [i for i in items if i.action == action_label]
        if not sub:
            continue
        print(f"\n### {title} ({len(sub)} mục)")
        for it in sub:
            ref_info = f" | refs={', '.join(it.refs)}" if it.refs else ""
            note_info = f" | {it.note}" if it.note else ""
            print(
                f"  - [{it.group} / {it.subgroup}] `{it.src_rel}` "
                f"({it.file_count} files, {_fmt_size(it.size_bytes)}, {it.mtime_str})"
                f"{(' -> `' + it.dst_rel + '`') if it.dst_rel else ''}{note_info}{ref_info}"
            )

    cands = meta_info.get("useful_candidates") or []
    if cands:
        print("\n### 6. Script trong `working/tmp/` có thể đưa vào `scripts/` (chỉ làm khi được duyệt)")
        for c in cands:
            print(f"  - `{c['src_rel']}` -> gợi ý `{c['suggested_dst']}` ({_fmt_size(c['size_bytes'])}, {c['mtime']})")


def _write_manifest(moved_rows: list[dict], deleted_empty: list[str], deleted_caches: list[str], skipped_reports: list[PlanItem]) -> Path:
    ARCHIVE_ROOT.mkdir(parents=True, exist_ok=True)
    mpath = ARCHIVE_ROOT / "MANIFEST.md"
    total_files = sum(r["file_count"] for r in moved_rows)
    total_bytes = sum(r["size_bytes"] for r in moved_rows)
    lines = [
        f"# MANIFEST Lưu Trữ Dọn Workspace ({ARCHIVE_TAG})\n",
        f"- Thời điểm thực hiện: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- Tổng mục đã chuyển: **{len(moved_rows)}** ({total_files} files, {_fmt_size(total_bytes)})",
        f"- Thư mục rỗng đã xoá: **{len(deleted_empty)}**",
        f"- Cache `__pycache__`/`.pytest_cache` đã xoá: **{len(deleted_caches)}**",
        f"- Lệnh hoàn tác toàn bộ: `.venv\\Scripts\\python.exe scripts\\tidy_workspace.py --restore working\\_archive\\{ARCHIVE_TAG}\\MANIFEST.md`\n",
        "## Danh sách tệp / thư mục đã chuyển vào lưu trữ\n",
        "| STT | Nhóm | Đường dẫn cũ | Đường dẫn mới | Số file | Kích thước (bytes) | Mtime |",
        "|---:|---|---|---|---:|---:|---|",
    ]
    for idx, r in enumerate(moved_rows, 1):
        lines.append(
            f"| {idx} | {r['group']} | `{r['src_rel']}` | `{r['dst_rel']}` | "
            f"{r['file_count']} | {r['size_bytes']} | {r['mtime_str']} |"
        )

    if deleted_empty:
        lines.append("\n## Thư mục rỗng đã xoá\n")
        for d in deleted_empty:
            lines.append(f"- `{d}`")

    if deleted_caches:
        lines.append("\n## Cache tự sinh đã xoá\n")
        for c in deleted_caches:
            lines.append(f"- `{c}`")

    if skipped_reports:
        lines.append("\n## Mục giữ nguyên (cần người dùng quyết định / có tham chiếu)\n")
        for it in skipped_reports:
            lines.append(f"- [{it.action}] `{it.src_rel}` — {it.note}")

    mpath.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return mpath


def _force_rmdir(p: Path) -> tuple[bool, str]:
    try:
        os.chmod(p, 0o777)
    except OSError:
        pass
    try:
        p.rmdir()
        return True, ""
    except OSError as exc:
        return False, str(exc)


def _force_rmtree(p: Path) -> tuple[bool, str]:
    def _onerr(func, path, exc_info):
        try:
            os.chmod(path, 0o777)
            func(path)
        except OSError:
            pass
    try:
        shutil.rmtree(p, onerror=_onerr)
        return (not p.exists()), ("" if not p.exists() else "vẫn còn tệp bị khoá")
    except OSError as exc:
        return False, str(exc)


def _collect_existing_archive_rows() -> list[dict]:
    """Đọc các mục cấp 1/2 đã có sẵn trong ARCHIVE_ROOT (nếu lần trước chạy dở trước khi ghi MANIFEST)."""
    if not ARCHIVE_ROOT.is_dir():
        return []
    existing: list[dict] = []
    # Map các thư mục con có thể chứa: working/*, working/tmp/*, working/progress_audio/*, scripts/process/working/*, output/*
    roots_to_scan = [
        ("A (working/)", ARCHIVE_ROOT / "working"),
        ("B (working/tmp/)", ARCHIVE_ROOT / "working" / "tmp"),
        ("C (progress_audio/)", ARCHIVE_ROOT / "working" / "progress_audio"),
        ("D (đặt nhầm chỗ)", ARCHIVE_ROOT / "scripts" / "process" / "working"),
        ("D (đặt nhầm chỗ)", ARCHIVE_ROOT / "output"),
    ]
    for grp, folder in roots_to_scan:
        if not folder.is_dir():
            continue
        for entry in sorted(folder.iterdir()):
            if grp == "A (working/)" and entry.name in ("tmp", "progress_audio"):
                continue
            dst_rel = entry.relative_to(PROJECT_ROOT).as_posix()
            src_rel = entry.relative_to(ARCHIVE_ROOT).as_posix()
            cnt, sz, mt = _dir_stats(entry)
            existing.append({
                "group": grp,
                "src_rel": src_rel,
                "dst_rel": dst_rel,
                "file_count": cnt,
                "size_bytes": sz,
                "mtime_str": mt,
            })
    return existing


def _apply_plan(items: list[PlanItem]) -> Path:
    ARCHIVE_ROOT.mkdir(parents=True, exist_ok=True)
    moved_rows: list[dict] = []
    deleted_empty: list[str] = []
    deleted_caches: list[str] = []
    skipped_errors: list[str] = []

    try:
        for it in items:
            src = PROJECT_ROOT / it.src_rel
            if it.action == "MOVE_ARCHIVE":
                if not src.exists():
                    continue
                dst = PROJECT_ROOT / it.dst_rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if dst.exists():
                    stamp = datetime.now().strftime("%H%M%S")
                    dst = dst.with_name(f"{dst.stem}_{stamp}{dst.suffix}")
                shutil.move(str(src), str(dst))
                moved_rows.append({
                    "group": it.group,
                    "src_rel": it.src_rel,
                    "dst_rel": dst.relative_to(PROJECT_ROOT).as_posix(),
                    "file_count": it.file_count,
                    "size_bytes": it.size_bytes,
                    "mtime_str": it.mtime_str,
                })
            elif it.action == "DELETE_EMPTY_DIR":
                if src.is_dir() and not any(src.iterdir()):
                    ok, err = _force_rmdir(src)
                    if ok:
                        deleted_empty.append(it.src_rel)
                    else:
                        skipped_errors.append(f"{it.src_rel}: {err}")
                        print(f"  [CẢNH BÁO] Không xoá được thư mục rỗng '{it.src_rel}': {err}")
            elif it.action == "DELETE_CACHE":
                if src.is_dir():
                    ok, err = _force_rmtree(src)
                    if ok:
                        deleted_caches.append(it.src_rel)
                    else:
                        skipped_errors.append(f"{it.src_rel}: {err}")
                        print(f"  [CẢNH BÁO] Không xoá được cache '{it.src_rel}': {err}")
    finally:
        # Gộp cả những mục đã di chuyển ở lượt vừa chạy lẫn các mục đã nằm sẵn trong ARCHIVE_ROOT
        seen_dst = {r["dst_rel"] for r in moved_rows}
        for er in _collect_existing_archive_rows():
            if er["dst_rel"] not in seen_dst:
                moved_rows.append(er)
                seen_dst.add(er["dst_rel"])
        moved_rows.sort(key=lambda r: (r["group"], r["src_rel"]))
        skipped = [i for i in items if i.action in ("KEPT_REFERENCED", "REPORT_ONLY")]
        mpath = _write_manifest(moved_rows, deleted_empty, deleted_caches, skipped)

    print(f"✅ Đã lưu trữ tổng {len(moved_rows)} mục trong working/_archive/{ARCHIVE_TAG}/")
    print(f"🧹 Đã xoá {len(deleted_empty)} thư mục rỗng và {len(deleted_caches)} thư mục cache.")
    if skipped_errors:
        print(f"⚠️ {len(skipped_errors)} mục bị khoá tạm bởi hệ thống/OneDrive (đã bỏ qua an toàn).")
    print(f"📋 Đã ghi manifest: {mpath.relative_to(PROJECT_ROOT)}")
    return mpath


def _restore_from_manifest(manifest_path: Path, only_filter: str = "") -> int:
    if not manifest_path.is_absolute():
        manifest_path = PROJECT_ROOT / manifest_path
    if not manifest_path.exists():
        print(f"[LỖI] Không tìm thấy manifest: {manifest_path}", file=sys.stderr)
        sys.exit(1)

    text = manifest_path.read_text(encoding="utf-8")
    row_re = re.compile(r"^\|\s*\d+\s*\|\s*[^|]+\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|")
    restored = 0
    for line in text.splitlines():
        m = row_re.match(line.strip())
        if not m:
            continue
        src_orig_rel, archived_rel = m.group(1), m.group(2)
        if only_filter and only_filter not in src_orig_rel and only_filter not in archived_rel:
            continue
        archived = PROJECT_ROOT / archived_rel
        orig = PROJECT_ROOT / src_orig_rel
        if not archived.exists():
            print(f"  [BỎ QUA] Không còn trong lưu trữ: {archived_rel}")
            continue
        if orig.exists():
            print(f"  [BỎ QUA] Đường dẫn gốc đã tồn tại: {src_orig_rel}")
            continue
        orig.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(archived), str(orig))
        print(f"  ↩ Khôi phục: {archived_rel} -> {src_orig_rel}")
        restored += 1

    print(f"✅ Đã khôi phục {restored} mục từ {manifest_path.name}")
    return restored


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Kiểm kê và chuyển gọn file làm việc vào working/_archive/")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true", help="Chỉ liệt kê kế hoạch, không thay đổi file nào")
    mode.add_argument("--apply", action="store_true", help="Thực hiện chuyển vào lưu trữ và ghi MANIFEST.md")
    mode.add_argument("--restore", type=Path, default=None, help="Hoàn tác từ file MANIFEST.md")
    parser.add_argument("--yes", action="store_true", help="Bỏ qua bước hỏi xác nhận khi chạy --apply")
    parser.add_argument("--only", type=str, default="", help="Lọc một đường dẫn cụ thể khi --restore")
    args = parser.parse_args()

    if args.restore is not None:
        _restore_from_manifest(args.restore, only_filter=args.only)
        return

    items, meta_info = _build_plan()
    if args.plan:
        _print_plan(items, meta_info)
        return

    if args.apply:
        _print_plan(items, meta_info)
        if not args.yes:
            ans = input("\nXác nhận thực hiện --apply theo kế hoạch trên? (y/N): ").strip().lower()
            if ans != "y":
                print("Đã huỷ, không thay đổi file nào.")
                return
        _apply_plan(items)


if __name__ == "__main__":
    main()
