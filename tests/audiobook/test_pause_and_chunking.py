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
