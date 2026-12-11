"""Ngắt nghỉ theo loại ranh giới, tiêu đề tách riêng, không gộp qua ranh giới đoạn, loudnorm."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "audiobook"))
import audiobook_long as ab  # noqa: E402

P1 = "Đây là đoạn văn thứ nhất của chương và nó đủ dài để không bị coi là câu ngắn đứng riêng."
P2 = "Còn đây là đoạn văn thứ hai, cũng đủ dài và nói về một chuyện hoàn toàn khác biệt."


def test_heading_is_own_chunk_ending_with_period():
    paras = [("chương một cách làm việc hiệu quả", ab.HEADING_MARK), (P1, True)]
    chunks = ab.smart_chunk(paras, paragraph_aware=True)
    assert chunks[0] == ("chương một cách làm việc hiệu quả.", ab.HEADING_MARK)
    assert chunks[1][0].startswith("Đây là đoạn văn thứ nhất")


def test_legacy_mode_unchanged_heading_glued():
    paras = [("chương một", ab.HEADING_MARK), (P1, True)]
    chunks = ab.smart_chunk(paras)   # paragraph_aware=False: hành vi cũ
    assert len(chunks) == 1
    assert chunks[0][0].startswith("chương một,")


def test_no_merge_across_paragraph_boundary_when_aware():
    paras = [(P1, True), (P2, True)]
    assert len(ab.smart_chunk(paras, paragraph_aware=True)) == 2
    assert len(ab.smart_chunk(paras)) == 1   # cũ: gộp, mất ngắt đoạn


def test_chunk_marks_end_of_every_paragraph():
    paras = [(P1, True), (P2, True)]
    chunks = ab.smart_chunk(paras, paragraph_aware=True)
    assert [c[1] for c in chunks] == [True, True]


def test_paragraph_without_punctuation_ends_with_period_when_aware():
    paras = [("Một dòng không có dấu câu cuối", True)]
    assert ab.smart_chunk(paras, paragraph_aware=True)[0][0].endswith(".")
    assert ab.smart_chunk(paras)[0][0].endswith(",")


def test_gap_after_chunk_by_boundary_type():
    assert ab.gap_after_chunk("tiêu đề.", ab.HEADING_MARK) == ab.SILENCE_HEADING
    assert ab.gap_after_chunk("hết đoạn.", True) == ab.SILENCE_PARA
    assert ab.gap_after_chunk("hết câu mà đoạn còn tiếp.", False) == ab.SILENCE_SENTENCE
    assert ab.gap_after_chunk("câu hỏi?", False) == ab.SILENCE_SENTENCE
    assert ab.gap_after_chunk("anh nói rằng.”", False) == ab.SILENCE_SENTENCE
    assert ab.gap_after_chunk("cắt giữa câu,", False) == ab.SILENCE_BETWEEN
    assert ab.SILENCE_BETWEEN < ab.SILENCE_SENTENCE < ab.SILENCE_PARA < ab.SILENCE_HEADING


def test_extract_chapter_text_flags_headings_and_paragraphs():
    lines = ["# 1. Khởi đầu", "", P1, "", P2, ""]
    paras = ab.extract_chapter_text(lines, 0, len(lines), include_title=True)
    assert paras[0][1] == ab.HEADING_MARK
    assert all(flag is True for _, flag in paras[1:])


def test_loudnorm_filter_and_measure_parse(monkeypatch):
    measured = {"input_i": -23.2, "input_tp": -1.2, "input_lra": 3.2,
                "input_thresh": -33.5, "target_offset": 0.4}
    f = ab._loudnorm_filter(measured)
    assert "I=-19" in f and "measured_I=-23.2" in f and "linear=true" in f

    stderr = ('noise\n{\n\t"input_i" : "-23.20",\n\t"input_tp" : "-1.20",\n\t"input_lra" : "3.20",\n'
              '\t"input_thresh" : "-33.50",\n\t"target_offset" : "0.40"\n}\n')

    class R:  # noqa: D401
        returncode = 0

        def __init__(self, err):
            self.stderr = err

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: R(stderr))
    got = ab._measure_loudnorm("ffmpeg", "x.wav")
    assert got and got["input_i"] == -23.2 and got["target_offset"] == 0.4

    silent = stderr.replace('"-23.20"', '"-inf"')
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: R(silent))
    assert ab._measure_loudnorm("ffmpeg", "x.wav") is None


def test_expand_name_initials():
    import audiobook_long as a
    assert "chấm" not in a.prepare_text_for_tts("Tổng thống F.D.Roosevelt nói.")
    out = a.prepare_text_for_tts("J. P. Morgan và R.W.Emerson.")
    assert "phường" not in out and "giây pê morgan" in out and "rờ vê kép emerson" in out
    assert a.expand_name_initials("ông A. Lincoln") == "ông A. Lincoln"


def test_source_for_metadata_cross_drive(monkeypatch):
    import manage_voice as mv
    def boom(*a, **k):
        raise ValueError("path is on mount 'C:', start on mount 'E:'")
    monkeypatch.setattr(mv.os.path, "relpath", boom)
    assert mv._source_for_metadata("C:/x/a.mp3").replace("\\", "/").endswith("x/a.mp3")


def test_rename_and_delete_voice(tmp_path, monkeypatch):
    import json, os
    import manage_voice as mv
    voices = tmp_path / "core" / "voices"
    cands = tmp_path / "output" / "samples" / "voice_candidates"
    voices.mkdir(parents=True); cands.mkdir(parents=True)
    monkeypatch.setattr(mv, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(mv, "VOICES_DIR", str(voices))
    monkeypatch.setattr(mv, "ACTIVE_JSON", str(voices / "active.json"))
    (voices / "abc.wav").write_bytes(b"x")
    (voices / "abc.json").write_text(json.dumps({"name": "abc"}), encoding="utf-8")
    (voices / "active.json").write_text(json.dumps({"name": "abc"}), encoding="utf-8")
    (cands / "abc_cand_01_t8s.mp3").write_bytes(b"x")
    (cands / "abcd_cand_01_t8s.mp3").write_bytes(b"x")  # giọng khác, không được đụng

    assert mv.rename_voice("abc", "Giong Moi") is True
    assert (voices / "giong_moi.wav").exists() and not (voices / "abc.wav").exists()
    assert json.loads((voices / "giong_moi.json").read_text("utf-8"))["name"] == "giong_moi"
    assert json.loads((voices / "active.json").read_text("utf-8"))["name"] == "giong_moi"
    assert (cands / "giong_moi_cand_01_t8s.mp3").exists() and (cands / "abcd_cand_01_t8s.mp3").exists()
    assert mv.rename_voice("giong_moi", "giong_moi") is True
    (voices / "x.wav").write_bytes(b"x")
    assert mv.rename_voice("giong_moi", "x") is False  # trùng tên

    mv.delete_voice("giong_moi")
    assert not (voices / "giong_moi.wav").exists()
    assert not (cands / "giong_moi_cand_01_t8s.mp3").exists() and (cands / "abcd_cand_01_t8s.mp3").exists()


def test_detect_chapters_deep_headings_and_duplicate_numbers(tmp_path):
    """'#### Chương N' (heading sâu) phải tách được chương; số lặp → đánh số lại."""
    import audiobook_long as al
    md = tmp_path / "vi.md"
    md.write_text(
        "# Tên sách\n\n## [1] Text/a.html\n\n#### Chương 1\n\nNội dung một.\n\n"
        "#### Chương 2\n\nNội dung hai.\n\n#### Chương 2 (tiếp)\n\nNội dung ba.\n",
        encoding="utf-8")
    chapters, _ = al.detect_chapters(str(md))
    assert [c["num"] for c in chapters] == [1, 2, 3]


def test_trim_silence_cuts_tail_but_keeps_speech():
    import numpy as np
    import audiobook_long as al
    sr = al.SAMPLE_RATE
    speech = (0.3 * np.sin(np.linspace(0, 2000, sr))).astype(np.float32)  # 1s
    padded = np.concatenate([np.zeros(sr // 2, np.float32), speech, np.zeros(sr // 2, np.float32)])
    out = al.trim_silence(padded)
    # còn ≈ 1s tiếng + 15ms đầu + 60ms đuôi (sai số vài mẫu)
    expected = sr + int(sr * 0.075)
    assert abs(len(out) - expected) < sr * 0.01
    assert len(al.trim_silence(np.zeros(100, np.float32))) == 100  # toàn lặng → giữ nguyên


def test_speech_rate_suspect():
    import numpy as np
    import audiobook_long as al
    text = "x" * 150
    ok = np.zeros(int(al.SAMPLE_RATE * 10), np.float32)      # 15 ký tự/s
    fast = np.zeros(int(al.SAMPLE_RATE * 3), np.float32)     # 50 ký tự/s (nuốt chữ)
    slow = np.zeros(int(al.SAMPLE_RATE * 30), np.float32)    # 5 ký tự/s (lặp/kéo dài)
    assert not al.speech_rate_suspect(text, ok)
    assert al.speech_rate_suspect(text, fast)
    assert al.speech_rate_suspect(text, slow)
    assert not al.speech_rate_suspect("ngắn", fast)           # đoạn ngắn bỏ qua


def test_split_oversized_chapters():
    import audiobook_long as al
    lines = []
    for p in range(10):
        lines += ["a" * 100, ""]
    chapters = [{"num": 1, "title": "Dài", "line_start": 0, "line_end": len(lines)}]
    out = al.split_oversized_chapters(chapters, lines, max_chars=400)
    assert len(out) >= 3
    assert [c["num"] for c in out] == list(range(1, len(out) + 1))
    assert out[0]["line_start"] == 0 and out[-1]["line_end"] == len(lines)
    assert all(a["line_end"] == b["line_start"] for a, b in zip(out, out[1:]))
    # chương ngắn giữ nguyên
    assert al.split_oversized_chapters(chapters, lines, max_chars=10_000) == chapters


def test_extract_chapter_text_skips_xml_junk():
    lines = ["# Chương 1", "", 'xml version="1.0" encoding="utf-8"', "", "Nội dung thật của chương."]
    paras = ab.extract_chapter_text(lines, 0, len(lines), include_title=True)
    joined = " ".join(p[0] if isinstance(p, tuple) else str(p) for p in paras)
    assert "xml version" not in joined
    assert "nội dung thật" in joined.lower()


def test_cleanup_markdown_keeps_year_and_multiplication():
    assert ab.cleanup_markdown("1945. Chiến tranh kết thúc.") == "1945. Chiến tranh kết thúc."
    assert ab.cleanup_markdown("2. Hãy làm ngay.") == "Hãy làm ngay."          # danh sách số vẫn bỏ
    assert ab.cleanup_markdown("Giá 5 * 3 = 15 và 2 * 4 = 8.") == "Giá 5 * 3 = 15 và 2 * 4 = 8."
    assert ab.cleanup_markdown("Đây là *nhấn mạnh* nhé") == "Đây là nhấn mạnh nhé"


def test_audio_metadata_changed_ignores_voice_label_when_ref_same():
    base = ab.audio_progress_metadata("old_name", 0.3, 10, "128k", "fp", ref_sha256="abc", vieneu_version="3.8.7")
    renamed = ab.audio_progress_metadata("new_name", 0.3, 10, "128k", "fp", ref_sha256="abc", vieneu_version="3.8.7")
    other_ref = ab.audio_progress_metadata("new_name", 0.3, 10, "128k", "fp", ref_sha256="xyz", vieneu_version="3.8.7")
    other_temp = ab.audio_progress_metadata("new_name", 0.5, 10, "128k", "fp", ref_sha256="abc", vieneu_version="3.8.7")
    assert not ab.audio_metadata_changed(base, renamed)
    assert ab.audio_metadata_changed(base, other_ref)
    assert ab.audio_metadata_changed(base, other_temp)


def test_sanitize_voice_name_strips_vietnamese_diacritics():
    import manage_voice as mv
    assert mv._sanitize_name("Văn Tình") == "van_tinh"
    assert mv._sanitize_name("Đắc Nhân Tâm v2") == "dac_nhan_tam_v2"


def test_extract_chapter_text_skips_ocr_page_marker_headings():
    lines = ["# Chương 1", "", "Nội dung thật ở đây.", "", "## Trang 007", "", "Đoạn tiếp theo của sách."]
    paras = ab.extract_chapter_text(lines, 0, len(lines))
    joined = " ".join(p[0] for p in paras).lower()
    assert "trang" not in joined and "007" not in joined
    assert "nội dung thật" in joined and "đoạn tiếp theo" in joined
