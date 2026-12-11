import sys
sys.path.insert(0, 'scripts')

from post_extract_qc import kiem_tra_mojibake, MOJIBAKE_PATTERNS, HAS_FTFY


def test_mojibake_empty_text():
    """Text rỗng → không có mojibake."""
    assert kiem_tra_mojibake("") == []


def test_mojibake_clean_text():
    """Text sạch (ASCII + UTF-8 hợp lệ) → không có mojibake."""
    text = "The quick brown fox jumps over the lazy dog.\nHello world!"
    assert kiem_tra_mojibake(text) == []


def test_mojibake_clean_chinese():
    """Text tiếng Trung sạch → không có mojibake."""
    text = "今天天气很好。\n我们去公园散步。"
    assert kiem_tra_mojibake(text) == []


def test_mojibake_latin1_utf8():
    """UTF-8 bytes đọc sai thành Latin-1 → phát hiện mojibake."""
    text = "VoilÃ  lÃ  mÃ©chant"  # "Voilà le méchant" bị mojibake
    results = kiem_tra_mojibake(text)
    assert len(results) >= 1
    line, preview, desc = results[0]
    assert "Mojibake" in desc or "mojibake" in desc or "UTF-8" in desc or "ftfy" in desc


def test_mojibake_smart_quotes():
    """Smart quote bị hỏng → phát hiện mojibake."""
    text = "He said â€œhelloâ€"  # smart quotes broken
    results = kiem_tra_mojibake(text)
    assert len(results) >= 1
    line, preview, desc = results[0]
    assert "Mojibake" in desc or "Smart quote" in desc or "broken" in desc or "ftfy" in desc


def test_mojibake_bom():
    """BOM ở đầu dòng → phát hiện."""
    text = "\ufeffHello world"
    results = kiem_tra_mojibake(text)
    assert len(results) >= 1


def test_mojibake_replacement_char():
    """Ký tự thay thế U+FFFD → phát hiện."""
    text = "Bad \ufffd encoding here"
    results = kiem_tra_mojibake(text)
    assert len(results) >= 1


def test_mojibake_mixed_clean_and_dirty():
    """Text có cả dòng sạch và dòng mojibake → chỉ phát hiện dòng bẩn."""
    text = "Clean line.\nVoilÃ  lÃ  mÃ©chant\nAnother clean."
    results = kiem_tra_mojibake(text)
    assert len(results) == 1
    line, preview, desc = results[0]
    assert line == 2


def test_mojibake_only_blank_lines():
    """Chỉ dòng trống → không có mojibake (bỏ qua dòng trống)."""
    text = "\n\n\n\n"
    assert kiem_tra_mojibake(text) == []


def test_legacy_raw_warning_without_dedup_record(tmp_path):
    """raw.md cũ hơn 07/12/2026 và extract_warnings.json không ghi dedup → cảnh báo."""
    import json
    import os
    from datetime import datetime
    from post_extract_qc import kiem_tra_raw_extractor_cu

    raw = tmp_path / "raw.md"
    raw.write_text("# Chap 1\nHello\n", encoding="utf-8")
    old_ts = datetime(2026, 9, 1, 10, 0, 0).timestamp()
    os.utime(raw, (old_ts, old_ts))

    (tmp_path / "extract_warnings.json").write_text(
        json.dumps({"input": "a.epub"}), encoding="utf-8"
    )
    warn = kiem_tra_raw_extractor_cu(raw)
    assert warn is not None
    assert "raw.md có thể được trích bằng extractor cũ — hãy trích lại" in warn


def test_legacy_raw_no_warning_when_dedup_recorded_or_recent(tmp_path):
    """raw.md cũ nhưng extract_warnings.json có dedup, hoặc mtime mới → không cảnh báo."""
    import json
    import os
    from datetime import datetime
    from post_extract_qc import kiem_tra_raw_extractor_cu

    raw = tmp_path / "raw.md"
    raw.write_text("# Chap 1\nHello\n", encoding="utf-8")
    old_ts = datetime(2026, 9, 1, 10, 0, 0).timestamp()
    os.utime(raw, (old_ts, old_ts))
    (tmp_path / "extract_warnings.json").write_text(
        json.dumps({"dedup_rolled_back": False, "duplicate_blocks_removed": []}),
        encoding="utf-8",
    )
    assert kiem_tra_raw_extractor_cu(raw) is None

    new_ts = datetime(2026, 12, 8, 9, 0, 0).timestamp()
    os.utime(raw, (new_ts, new_ts))
    assert kiem_tra_raw_extractor_cu(raw) is None


def test_kiem_tra_rac_xml_detects_declaration_lines():
    import post_extract_qc as qc
    text = "# T\n\nxml version='1.0' encoding='utf-8'?\n\nNội dung.\n\nXML VERSION = \"1.0\"?\n"
    assert qc.kiem_tra_rac_xml(text) == [3, 7]
    assert qc.kiem_tra_rac_xml("Bình thường.\nXml là một ngôn ngữ.") == []
