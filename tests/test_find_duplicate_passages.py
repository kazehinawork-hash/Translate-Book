import json
import sys
from pathlib import Path

sys.path.insert(0, "scripts/qa")

import find_duplicate_passages as fdp


def _long_para(seed: str) -> str:
    return (
        f"Đây là đoạn văn bản mẫu rất dài dùng để kiểm thử thuật toán phát hiện lặp {seed} "
        "với đầy đủ dấu câu tiếng Việt, nhiều từ ngữ phong phú và độ dài vượt quá ba trăm ký tự "
        "nhằm kích hoạt bộ dò khối trùng khớp trong pipeline kiểm tra chất lượng dịch thuật tự động "
        "sau khi gộp các chương của cuốn sách hoàn chỉnh."
    )


def _make_tri_block(zh: str, py: str, vi: str) -> str:
    return (
        '<div class="tri-block">\n'
        f'<p class="src-zh">{zh}</p>\n'
        f'<p class="pinyin">{py}</p>\n'
        f'<p class="vi">{vi}</p>\n'
        "</div>"
    )


class TestVerifyDedupSafety:
    def test_accepts_exact_duplicate_removal(self):
        p = _long_para("Số Một")
        orig = f"# Chương 1\n\n{p}\n\n{p}\n\nĐoạn kết thúc khác biệt hoàn toàn."
        dups = fdp.find_duplicates_in_text(orig, is_tamngu=False)
        assert len(dups) == 1
        dedup = fdp._clean_remove_second_occurrence(orig, dups, is_tamngu=False)
        safety = fdp.verify_dedup_safety(orig, dedup, is_tamngu=False)
        assert safety["ok"] is True
        assert safety["missing_rejected"] == []
        assert safety["headings_ok"] is True
        assert safety["post_dup_count"] == 0

    def test_allows_heading_glued_first_sentence(self):
        title = "Chương Một Bí Quyết"
        body = "Đây là câu mở đầu đủ dài hơn hai mươi ký tự trong chương sách."
        orig = f"# {title}\n\n{title}: {body}\n\nĐoạn kết.\n"
        dedup = f"# {title}\n\nĐoạn chuyển tiếp.\n\n{body}\n\nĐoạn kết.\n"
        safety = fdp.verify_dedup_safety(orig, dedup, is_tamngu=False)
        assert safety["ok"] is True
        assert len(safety["missing_allowed"]) == 1
        assert safety["missing_rejected"] == []

    def test_rejects_lost_real_sentence(self):
        orig = "# Chương 1\n\nCâu thứ nhất dài hơn hai mươi ký tự sẽ giữ lại.\n\nCâu thứ hai dài hơn hai mươi ký tự bị xoá nhầm mất rồi.\n"
        dedup = "# Chương 1\n\nCâu thứ nhất dài hơn hai mươi ký tự sẽ giữ lại.\n"
        safety = fdp.verify_dedup_safety(orig, dedup, is_tamngu=False)
        assert safety["ok"] is False
        assert len(safety["missing_rejected"]) == 1

    def test_rejects_changed_headings(self):
        orig = "# Chương 1\n\nNội dung chương 1 dài đủ tiêu chuẩn.\n\n# Chương 2\n\nNội dung chương 2.\n"
        dedup = "# Chương 1\n\nNội dung chương 1 dài đủ tiêu chuẩn.\n\nNội dung chương 2.\n"
        safety = fdp.verify_dedup_safety(orig, dedup, is_tamngu=False)
        assert safety["ok"] is False
        assert safety["headings_ok"] is False


class TestTamnguCleanAndApply:
    def test_tamngu_cut_preserves_balanced_tri_blocks(self):
        p = _long_para("Tam Ngữ")
        b1 = _make_tri_block("原文一", "yuan wen yi", p)
        b2 = _make_tri_block("原文二", "yuan wen er", p)
        orig = f"# Chương 1\n\n{b1}\n\n{b2}\n"
        dups = fdp.find_duplicates_in_text(orig, is_tamngu=True)
        assert len(dups) == 1
        dedup = fdp._clean_remove_second_occurrence(orig, dups, is_tamngu=True)
        assert dedup.count('<div class="tri-block">') == dedup.count("</div>") == 1
        assert fdp.find_duplicates_in_text(dedup, is_tamngu=True) == []

    def test_apply_creates_backup_and_cleans_safe_book(self, tmp_path, monkeypatch):
        monkeypatch.setattr(fdp, "PROJECT_ROOT", tmp_path)
        book_dir = tmp_path / "output" / "books" / "Sach Test"
        fin = book_dir / "final"
        fin.mkdir(parents=True)
        (book_dir / "metadata.json").write_text(
            json.dumps({"slug": "sach-test", "title": "Sach Test"}), encoding="utf-8"
        )
        p = _long_para("An Toàn")
        vi_orig = f"# Chương 1\n\n{p}\n\n{p}\n"
        tn_orig = f"# Chương 1\n\n{_make_tri_block('甲', 'jia', p)}\n\n{_make_tri_block('乙', 'yi', p)}\n"
        (fin / "vi.md").write_text(vi_orig, encoding="utf-8")
        (fin / "tamngu.md").write_text(tn_orig, encoding="utf-8")

        res = fdp.apply_dedup_to_books(book_slug="sach-test")
        assert len(res["rejected"]) == 0
        assert len(res["applied"]) == 2
        archive_files = list((tmp_path / "working" / "_archive").glob("sach-test_*_before_dedup_*.md"))
        assert len(archive_files) == 2
        assert fdp.find_duplicates_in_text((fin / "vi.md").read_text(encoding="utf-8")) == []
        assert fdp.find_duplicates_in_text((fin / "tamngu.md").read_text(encoding="utf-8"), is_tamngu=True) == []

    def test_apply_rejects_when_sentence_diff_exists_in_duplicate(self, tmp_path, monkeypatch):
        monkeypatch.setattr(fdp, "PROJECT_ROOT", tmp_path)
        book_dir = tmp_path / "output" / "books" / "Sach Loi"
        fin = book_dir / "final"
        fin.mkdir(parents=True)
        (book_dir / "metadata.json").write_text(
            json.dumps({"slug": "sach-loi", "title": "Sach Loi"}), encoding="utf-8"
        )
        p = _long_para("Khác Biệt")
        # Chèn 4 từ (>= 20 ký tự) ở khoảng sau shingle đầu -> resync lookahead (<=7) nối thành 1 khối và cắt mất câu chêm
        extra_sentence = "Câu chêm khác biệt hoàn toàn. "
        p_extra = p.replace("với đầy đủ", f"{extra_sentence}với đầy đủ", 1)
        vi_orig = f"# Chương 1\n\n{p}\n\n{p_extra}\n"
        (fin / "vi.md").write_text(vi_orig, encoding="utf-8")

        res = fdp.apply_dedup_to_books(book_slug="sach-loi", include_tamngu=False)
        assert len(res["rejected"]) == 1
        assert len(res["applied"]) == 0
        assert (fin / "vi.md").read_text(encoding="utf-8") == vi_orig

    def test_apply_rejects_when_vi_and_tamngu_headings_mismatch(self, tmp_path, monkeypatch):
        monkeypatch.setattr(fdp, "PROJECT_ROOT", tmp_path)
        book_dir = tmp_path / "output" / "books" / "Sach Lech"
        fin = book_dir / "final"
        fin.mkdir(parents=True)
        (book_dir / "metadata.json").write_text(
            json.dumps({"slug": "sach-lech", "title": "Sach Lech"}), encoding="utf-8"
        )
        p = _long_para("Lệch Chương")
        vi_orig = f"# Chương 1\n\n{p}\n\n{p}\n"
        tn_orig = f"# Chương Khác\n\n{_make_tri_block('甲', 'jia', p)}\n\n{_make_tri_block('乙', 'yi', p)}\n"
        (fin / "vi.md").write_text(vi_orig, encoding="utf-8")
        (fin / "tamngu.md").write_text(tn_orig, encoding="utf-8")

        res = fdp.apply_dedup_to_books(book_slug="sach-lech")
        assert len(res["rejected"]) == 1
        assert len(res["applied"]) == 0
        assert (fin / "vi.md").read_text(encoding="utf-8") == vi_orig
