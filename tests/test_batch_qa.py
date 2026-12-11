import sys

sys.path.insert(0, "scripts")

from qa.batch_qa import check_chunk


def test_trilingual_alignment():
    errors = check_chunk({
        "mode": "trilingual",
        "original_text": "原文一\n原文二",
        "pinyin_text": "yuan wen yi\nyuan wen er",
        "translated_text": "Bản một\nBản hai",
    })
    assert errors == []


def test_trilingual_mismatch_and_marker():
    errors = check_chunk({
        "mode": "trilingual",
        "original_text": "原文一\n原文二",
        "pinyin_text": "yuan wen yi",
        "translated_text": "---SKIP---",
    })
    assert len(errors) == 2


def test_kiem_tra_ghi_chu_dich_lot_detects_leaked_translator_notes():
    sys.path.insert(0, 'scripts/qa')
    import glossary_qa as g
    text = 'Bình thường.\n"其实。" Dịch: "Thực ra." Chọn: "Kỳ thực."\nCâu khác: Dịch vụ tốt.\n'
    hits = g.kiem_tra_ghi_chu_dich_lot(text)
    assert [h[0] for h in hits] == [2]


def test_check_chunk_flags_leftover_han_and_leaked_notes():
    ok = {"translated_text": "Xin chào (宸宸) bạn.", "mode": "bilingual"}
    assert check_chunk(ok) == []
    han = {"translated_text": "我十分生气，电话里激烈地谴责。Tôi giận."}
    assert any("chữ Hán" in e for e in check_chunk(han))
    note = {"translated_text": 'Câu. Dịch: "Thực ra." Chọn: "Kỳ thực."'}
    assert any("ghi chú" in e for e in check_chunk(note))
