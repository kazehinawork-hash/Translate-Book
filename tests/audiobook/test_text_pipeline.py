"""Unit tests cho pipeline chuẩn hoá & phát âm văn bản trước TTS (D3 + A3/A4/A5)."""
import json
import os
import re
import sys
from pathlib import Path

import pytest

AUDIOBOOK_DIR = Path(__file__).resolve().parents[2] / "scripts" / "audiobook"
if str(AUDIOBOOK_DIR) not in sys.path:
    sys.path.insert(0, str(AUDIOBOOK_DIR))

from text_normalize import normalize_for_tts
from pronunciation import DEFAULT_PRONOUNCE, apply_pronunciation, apply_lexicon
import audiobook_long as ab


# ── 1. Chuẩn hoá số, thập phân, %, ngày, giờ, tiền, La Mã, viết tắt (A5 + D3) ─

@pytest.mark.parametrize(
    "raw, expected_tokens",
    [
        ("Giá 1.200.000 đồng.", ["một triệu hai trăm nghìn", "đồng"]),
        ("Tỷ lệ tăng 3.5 phần trăm.", ["ba chấm năm", "phần trăm"]),
        ("Số pi xấp xỉ 3,14.", ["ba phẩy một bốn"]),
        ("Giảm giá 25% hôm nay.", ["hai mươi lăm phần trăm"]),
        ("Chiết khấu 12,5% cho khách mới.", ["mười hai phẩy năm phần trăm"]),
        ("Ngày 12/3/2024 là thứ Ba.", ["mười hai tháng ba năm hai nghìn không trăm hai mươi bốn"]),
        ("Hạn cuối 01/01/2025 nhé.", ["một tháng một năm hai nghìn không trăm hai mươi lăm"]),
        ("Cuộc họp bắt đầu lúc 7h30 sáng.", ["bảy giờ ba mươi phút"]),
        ("Tàu chạy lúc 14h05 chiều.", ["mười bốn giờ năm phút"]),
        ("Vé vào cửa giá 50.000đ.", ["năm mươi nghìn đồng"]),
        ("Đơn hàng 1.500.000đ đã thanh toán.", ["một triệu năm trăm nghìn đồng"]),
        ("Thế kỷ XXI có nhiều biến động.", ["thế kỷ hai mươi mốt"]),
        ("Xem lại chương IV của cuốn sách.", ["chương bốn"]),
        ("Các môn Toán, Lý, Hóa, v.v. đều hay.", ["vân vân"]),
        ("TS. Nguyễn Văn A phát biểu.", ["tiến sĩ"]),
        ("PGS. Trần B chủ trì hội thảo.", ["phó giáo sư"]),
        ("Nhiệt độ từ -5°C đến 37.5°C.", ["âm năm", "ba mươi bảy chấm năm"]),
        ("Tỷ lệ 3/4 người đồng ý.", ["ba trên bốn"]),
        ("Khoảng 1/2 thời gian đã trôi qua.", ["một trên hai"]),
        ("Quãng đường dài 100km.", ["một trăm ki lô mét"]),
    ],
)
def test_prepare_text_numbers_dates_abbreviations(raw, expected_tokens):
    out = ab.prepare_text_for_tts(raw)
    low = out.lower()
    for tok in expected_tokens:
        assert tok in low, f"Thiếu '{tok}' trong kết quả: {out!r}"
    # Không để sót chuỗi 'ngày ngày' từ lỗi chuẩn hoá kép
    assert "ngày ngày" not in low


# ── 2. Từ mượn & DEFAULT_PRONOUNCE (A3) ──────────────────────────────────────

def test_default_pronounce_has_no_standalone_latin():
    """Rà soát toàn bộ DEFAULT_PRONOUNCE: không giá trị nào chứa chữ Latin đứng riêng."""
    bad_single_letters = set("bcdfghjklmnpqrstvwxz")
    for k, v in DEFAULT_PRONOUNCE.items():
        tokens = re.findall(r"[a-zA-ZÀ-ỹ]+", v)
        assert tokens, f"Giá trị rỗng cho {k!r}"
        for t in tokens:
            assert t.lower() not in bad_single_letters, (
                f"Giá trị {v!r} của {k!r} còn chữ Latin đứng riêng {t!r}"
            )


@pytest.mark.parametrize(
    "raw, must_contain, must_not_contain",
    [
        ("Tìm kiếm trên Google rất nhanh.", "gu gồ", "gồ gồ"),
        ("Mở file docx và xlsx giúp tôi.", "đóc ích", "đóc x"),
        ("Mở file xlsx để kiểm tra.", "ích eo ét ích", "éc xen x"),
        ("Truy cập https ngay nhé.", "hát tê tê pê ét", "ép x"),
        ("Kết nối wifi và bluetooth ổn định.", "uy phai", "wifi"),
        ("Gửi email qua internet nhé.", "i meo", "email"),
        ("Tải file pdf từ website.", "pi đi ép", "pdf"),
        ("Cắm camera và laptop vào tivi.", "láp tốp", "laptop"),
    ],
)
def test_loanwords_pronunciation(raw, must_contain, must_not_contain):
    out = ab.prepare_text_for_tts(raw)
    low = out.lower()
    assert must_contain in low
    assert must_not_contain not in low


# ── 3. Phân biệt hoa/thường & thứ tự ưu tiên (A4) ───────────────────────────

def test_case_sensitivity_ai_vs_AI():
    out = ab.prepare_text_for_tts("AI giúp ích cho ai muốn học nhanh.")
    assert "ê a i" in out
    assert "ai muốn học nhanh" in out


def test_case_sensitivity_An_vs_an():
    lex = {"An": "an bình", "google": "gu gồ"}
    out = apply_pronunciation("An sống rất an nhiên cùng Google.", extra_lexicon=lex)
    assert "an bình sống rất an nhiên cùng gu gồ." == out


def test_inline_override_wins_and_no_double_apply():
    lex = {"google": "gu gồ", "AI": "ê a i"}
    out = apply_pronunciation(
        "Dùng [[google|gú gồ]] và [[AI|google]] hôm nay.",
        extra_lexicon=lex,
    )
    # Inline phải thắng tuyệt đối và KHÔNG bị lexicon quét lại lần 2
    assert "gú gồ" in out
    assert "và google hôm nay" in out
    assert "gu gồ" not in out


def test_priority_order_inline_over_perbook_over_extra_over_default(tmp_path, monkeypatch):
    # Tạo file per-book tạm để test thứ tự ưu tiên
    fake_root = tmp_path
    prof_dir = fake_root / "working" / "profile"
    prof_dir.mkdir(parents=True)
    (prof_dir / "test-book-pronunciation.json").write_text(
        json.dumps({"google": "gu gồ sách", "An": "an sách"}, ensure_ascii=False),
        encoding="utf-8",
    )
    import pronunciation as pron_mod
    monkeypatch.setattr(pron_mod, "PROJECT_ROOT", str(fake_root))

    extra = {"google": "gu gồ extra", "laptop": "láp extra"}
    out = pron_mod.apply_pronunciation(
        "[[google|gu gồ inline]] | An | an | laptop | wifi",
        slug="test-book",
        extra_lexicon=extra,
    )
    # 1. inline thắng per-book trên cụm [[google|...]]
    assert out.startswith("gu gồ inline |")
    # 2. per-book thắng extra trên 'An' (và chỉ khớp 'An' hoa, không đụng 'an' thường)
    assert "| an sách | an |" in out
    # 3. extra thắng DEFAULT trên 'laptop'
    assert "| láp extra |" in out
    # 4. DEFAULT vẫn hoạt động trên 'wifi'
    assert out.endswith("| uy phai")


def test_single_pass_no_recursive_expansion():
    """Áp dụng 1 lần, không bị thay thế chồng chéo nếu replacement chứa key khác."""
    lex = {"A": "B C", "B": "X"}
    out = apply_lexicon("A và B", lex)
    assert out == "B C và X"


def test_longest_key_first():
    lex = {"e-mail": "i meo gạch", "mail": "meo"}
    out = apply_lexicon("Gửi e-mail và mail", lex)
    assert out == "Gửi i meo gạch và meo"


# ── 4. Normalize safety & idempotency ────────────────────────────────────────

def test_normalize_for_tts_safety_and_idempotent():
    dirty = "Xin\u200b chào\ufeff &amp; bạn!!!!!   Thế\t\tnào?"
    once = normalize_for_tts(dirty)
    twice = normalize_for_tts(once)
    assert once == "Xin chào & bạn!!! Thế nào?"
    assert twice == once


def test_emotion_tags_preserved_across_pipeline():
    out = ab.prepare_text_for_tts("[cười] Hôm nay giá 50.000đ thôi.")
    assert "[cười]" in out
    assert "năm mươi nghìn đồng" in out


# ── 5. smart_chunk: không cắt giữa 3.5 / v.v., không vượt TTS_MAX_CHARS ──────

def test_smart_chunk_does_not_split_decimal_or_vv():
    # Kể cả khi truyền text thô chưa qua sea_g2p, smart_chunk không được cắt giữa 3.5 hoặc v.v.
    raw = "Tỷ lệ đạt 3.5 lần so với kỳ vọng. Các môn Toán, Lý, v.v. rất quan trọng."
    chunks = ab.smart_chunk([(raw, True)], max_chars=280)
    joined = " ".join(c for c, _ in chunks)
    assert "3.5" in joined
    assert "v.v." in joined
    # Không có chunk nào kết thúc bằng "3." hay "v."
    for c, _ in chunks:
        assert not c.rstrip().endswith("3.")
        assert not re.search(r"\bv\.$", c.rstrip())


def test_smart_chunk_never_exceeds_tts_max_chars():
    long_para = " ".join(
        [f"Đây là câu thử nghiệm số {i} để kiểm tra giới hạn độ dài chunk không vượt ngưỡng."
         for i in range(1, 30)]
    )
    chunks = ab.smart_chunk([(long_para, True)], max_chars=ab.MAX_CHARS)
    assert len(chunks) >= 2
    for c, _ in chunks:
        assert len(c) <= ab.TTS_MAX_CHARS, f"Chunk vượt TTS_MAX_CHARS ({len(c)}): {c!r}"


def test_smart_chunk_very_long_sentence_no_punct_stays_within_limit():
    no_punct = " ".join(["tiếng"] * 200)
    chunks = ab.smart_chunk([(no_punct, True)], max_chars=ab.MAX_CHARS)
    assert len(chunks) >= 3
    for c, _ in chunks:
        assert len(c) <= ab.TTS_MAX_CHARS


def test_ban_co_nam_cho_ngoi_pronunciation_has_no_identity():
    p = Path(__file__).resolve().parents[2] / "working" / "profile" / "ban-co-nam-cho-ngoi-pronunciation.json"
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        for k, v in data.items():
            assert k != v, f"Mục identity vô tác dụng còn sót: {k!r} -> {v!r}"


# ── 6. Chặn chữ Hán / Kana / Pinyin sót (D2) ─────────────────────────────────

def test_filter_foreign_text_strips_han_kana_pinyin():
    txt = "Cô ấy nói 谢谢 bạn nhiều lắm (あ리가とう) và zhōngguó nhé."
    cleaned, hits = ab.filter_foreign_text(txt, location="chương 01, đoạn 2", quiet=True)
    assert hits >= 3
    assert "谢谢" not in cleaned
    assert "あ" not in cleaned
    assert "zhōngguó" not in cleaned
    assert "Cô ấy nói" in cleaned


def test_filter_foreign_text_preserves_vietnamese_diacritics():
    vi = "Ánh nắng ban mai chiếu xuống ngôi nhà cũ kỹ ở Hà Nội, đường phố ồn ào."
    cleaned, hits = ab.filter_foreign_text(vi, quiet=True)
    assert hits == 0
    assert cleaned == vi


# ── 7. ASR CER/WER normalization (B1) ────────────────────────────────────────

def test_asr_cer_preserves_vietnamese_tones():
    from asr_check import normalize_for_cer, compute_cer, evaluate_transcript

    # Khác thanh điệu (ma vs má) → CER > 0
    assert normalize_for_cer("Xin chào, bạn khỏe không?!") == "xin chào bạn khỏe không"
    assert compute_cer("má", "ma") > 0.0
    assert compute_cer("Xin chào bạn!", "xin chào bạn") == 0.0

    res = evaluate_transcript("Hôm nay trời đẹp quá bạn ơi.", "hôm nay trời đẹp quá bạn ơi", 2.0)
    assert res["cer"] == 0.0
    assert res["suspect"] is False


# ── 8. phoneme_dict (VieNeu 3.8.6) & cache signature ─────────────────────────

def test_mixed_pronunciation_and_phoneme_json(tmp_path, monkeypatch):
    import pronunciation as pron_mod

    fake_root = tmp_path
    prof_dir = fake_root / "working" / "profile"
    prof_dir.mkdir(parents=True)
    extra_file = tmp_path / "extra.json"
    extra_file.write_text(
        json.dumps(
            {
                "google": "gu gồ extra",
                "chánh": {"phoneme": "cʰaɲ˧˥"},
                "bác sĩ": {"phoneme": "ɓaːk˧˥ si˧ˀ˥"},
                "bo": {"phoneme": "TODO: tự điền"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (prof_dir / "book-x-pronunciation.json").write_text(
        json.dumps(
            {
                "An": "an bình",
                "chánh": {"phoneme": "tʂaɲ˧˥"},
                "ignore_me": "TODO: pending",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(pron_mod, "PROJECT_ROOT", str(fake_root))

    str_extra = pron_mod.load_pronunciation_json(str(extra_file))
    assert str_extra == {"google": "gu gồ extra"}

    str_book = pron_mod.load_pronunciation_json(str(prof_dir / "book-x-pronunciation.json"))
    assert str_book == {"An": "an bình"}

    ph_merged = pron_mod.load_phoneme_overrides(slug="book-x", extra_path=str(extra_file))
    # Per-book thắng extra trên 'chánh'; 'bác sĩ' giữ từ extra; 'TODO:' bị bỏ
    assert ph_merged == {
        "chánh": "tʂaɲ˧˥",
        "bác sĩ": "ɓaːk˧˥ si˧ˀ˥",
    }


def test_phoneme_dict_whole_word_and_case_insensitive():
    import pronunciation as pron_mod

    base = pron_mod.get_phonemes("Chánh án gặp bạn Lan.")
    ov = pron_mod.get_phonemes(
        "Chánh án gặp bạn Lan.",
        phoneme_dict={"chánh": "CUSTOMPH", "an": "SHOULDNOT"},
    )
    # "Chánh" (viết hoa) khớp "chánh" case-insensitive -> ra CUSTOMPH
    assert "CUSTOMPH" in ov
    assert "CUSTOMPH" not in base
    # "an" KHÔNG được cắn vào bên trong từ "bạn" hoặc "Lan"
    assert "SHOULDNOT" not in ov


def test_show_phonemes_cli():
    import subprocess

    res = subprocess.run(
        [sys.executable, str(AUDIOBOOK_DIR / "pronunciation.py"), "--show-phonemes", "Chào bạn hôm nay"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert res.stdout.strip()


def test_audio_cache_signature_tracks_vieneu_version_and_phoneme_dict():
    s_base = ab._audio_cache_signature(
        "Xin chào.", "active_voice", 0.3, 10,
        vieneu_version="3.8.6", phoneme_dict=None,
    )
    s_old_ver = ab._audio_cache_signature(
        "Xin chào.", "active_voice", 0.3, 10,
        vieneu_version="3.4.0", phoneme_dict=None,
    )
    s_with_ph = ab._audio_cache_signature(
        "Xin chào.", "active_voice", 0.3, 10,
        vieneu_version="3.8.6", phoneme_dict={"chào": "XYZ"},
    )
    assert s_base != s_old_ver
    assert s_base != s_with_ph


# ── 9. Reference duration validation 3–8s & logging (Section 5) ──────────────

def test_validate_reference_duration_thresholds_with_silence_trim(tmp_path):
    import numpy as np
    import soundfile as sf
    import manage_voice as mv

    sr = 24000
    t5 = np.linspace(0, 5.0, 5 * sr, endpoint=False, dtype=np.float32)
    t2 = np.linspace(0, 2.0, 2 * sr, endpoint=False, dtype=np.float32)
    # Tín hiệu giọng tổng hợp đa tần để không dính SILENCE
    wave_5s = 0.4 * np.sin(2 * np.pi * 220 * t5)
    wave_2s = 0.4 * np.sin(2 * np.pi * 220 * t2)

    p_2s = tmp_path / "ref_2s.wav"
    p_5s = tmp_path / "ref_5s.wav"
    p_10s = tmp_path / "ref_10s.wav"
    p_padded_short = tmp_path / "ref_padded_short.wav"

    sf.write(p_2s, wave_2s, sr)
    sf.write(p_5s, wave_5s, sr)
    sf.write(p_10s, np.concatenate([wave_5s, wave_5s]), sr)
    # 4s im lặng + 2s tín hiệu + 4s im lặng = 10s file nhưng effective ~2s (< 3s)
    silence_4s = np.zeros(4 * sr, dtype=np.float32)
    sf.write(p_padded_short, np.concatenate([silence_4s, wave_2s, silence_4s]), sr)

    w_2s = mv.validate_reference(str(p_2s))
    assert any("< 3.0s" in w for w in w_2s), w_2s

    w_5s = mv.validate_reference(str(p_5s))
    assert not any("3.0s" in w or "8.0s" in w for w in w_5s), w_5s

    w_10s = mv.validate_reference(str(p_10s))
    assert any("> 8.0s" in w for w in w_10s), w_10s

    m_pad = mv.analyze_reference(str(p_padded_short))
    assert m_pad["duration"] == pytest.approx(10.0, abs=0.05)
    assert m_pad["effective_duration"] < 3.0
    w_pad = mv.validate_reference(str(p_padded_short))
    assert any("< 3.0s" in w for w in w_pad), w_pad


def test_configure_vieneu_logging_idempotent():
    import logging
    import manage_voice as mv

    v_logger = mv.configure_vieneu_logging()
    count_before = sum(1 for h in v_logger.handlers if getattr(h, "_tb_vieneu_handler", False))
    mv.configure_vieneu_logging()
    count_after = sum(1 for h in v_logger.handlers if getattr(h, "_tb_vieneu_handler", False))
    assert count_before == 1
    assert count_after == 1
    assert logging.getLogger("Vieneu.V3Turbo").getEffectiveLevel() <= logging.WARNING


# ── 10. ASR scan: phát hiện lặp cụm từ, ghép cửa sổ & asr_gap (Mục 1) ───────

def test_detect_phrase_repetition_and_evaluate_transcript():
    from asr_check import detect_phrase_repetition, evaluate_transcript

    exp = "nỗ lực vì nhân cách độc lập và kinh tế độc lập. Ông còn sợ ly hôn nữa?"
    hyp_rep = (
        "nỗ lực vì nhân cách độc lập, và kinh tế độc lập, "
        "và kinh tế độc lập, và kinh tế độc lập. Ông còn sợ ly hôn nữa."
    )
    reps = detect_phrase_repetition(hyp_rep, exp)
    assert reps, f"Phải bắt được cụm lặp, nhận được: {reps}"
    assert any(r["phrase"] == "và kinh tế độc lập" and r["count"] == 3 for r in reps)

    qa = evaluate_transcript(exp, hyp_rep, duration_s=10.0)
    assert qa["suspect"] is True
    assert "lặp cụm từ" in qa["reason"]

    # Nếu văn bản kỳ vọng bản thân đã lặp cụm đó -> không báo lỗi giả
    exp_intentional = "bạn hãy cố gắng lên, bạn hãy cố gắng lên rồi sẽ ổn."
    hyp_intentional = "bạn hãy cố gắng lên bạn hãy cố gắng lên rồi sẽ ổn"
    assert detect_phrase_repetition(hyp_intentional, exp_intentional) == []


def test_merge_window_words_dedup_and_rescue():
    from asr_check import merge_window_words

    # Hai cửa sổ 0..30 và 26..56 (overlap 4s -> midpoint cắt tại 28.0)
    w1 = [
        ("một", 25.0, 25.4),
        ("hai", 27.5, 27.9),   # mid 27.7 < 28.0 (thuộc w1)
        ("ba", 28.1, 28.5),    # mid 28.3 >= 28.0 (nằm ở biên phải w1)
        ("bốn", 28.6, 29.0),
    ]
    w2 = [
        ("hai", 27.52, 27.92), # bản trùng ở biên trái w2 (sát timestamp với w1)
        ("ba", 28.12, 28.52),  # thuộc w2 (>= 28.0)
        ("bốn", 28.62, 29.02),
        ("năm", 31.0, 31.4),
    ]
    merged = merge_window_words([w1, w2], [(0.0, 30.0), (26.0, 56.0)], total_s=56.0, overlap_s=4.0)
    assert [w[0] for w in merged] == ["một", "hai", "ba", "bốn", "năm"]

    # Trường hợp w2 bỏ sót đoạn 28..29.5 -> phải cứu từ biên phải của w1
    w2_dropped = [("năm", 31.0, 31.4)]
    rescued = merge_window_words([w1, w2_dropped], [(0.0, 30.0), (26.0, 56.0)], total_s=56.0, overlap_s=4.0)
    assert [w[0] for w in rescued] == ["một", "hai", "ba", "bốn", "năm"]


def test_write_chapter_qa_report_excludes_asr_gap_from_cer(tmp_path, monkeypatch):
    import asr_check as ac

    monkeypatch.setattr(ac, "PROJECT_ROOT", str(tmp_path))
    records = [
        {
            "chunk_id": 0, "cer": 0.0, "wer": 0.0, "expected_norm": "a b c d e",
            "suspect": False, "error_type": "ok", "reason": "",
        },
        {
            "chunk_id": 1, "cer": 1.0, "wer": 1.0, "expected_norm": "f g h i j",
            "suspect": True, "error_type": "asr_gap", "reason": "asr_gap",
        },
    ]
    out_json = ac.write_chapter_qa_report("demo-slug", 1, "Ch 1", records)
    data = json.loads(Path(out_json).read_text(encoding="utf-8"))
    assert data["asr_gap_chunks"] == 1
    assert data["real_error_chunks"] == 0
    assert data["avg_cer"] == 0.0
    assert data["weighted_cer"] == 0.0


def test_discover_and_write_all_books_summary(tmp_path, monkeypatch):
    import asr_check as ac

    monkeypatch.setattr(ac, "PROJECT_ROOT", str(tmp_path))
    b1 = tmp_path / "output" / "books" / "Book A"
    (b1 / "audiobook").mkdir(parents=True)
    (b1 / "audiobook" / "ch01.mp3").write_bytes(b"fake")
    (b1 / "metadata.json").write_text(
        json.dumps({"slug": "book-a", "title": "Book A", "has_audio": True}),
        encoding="utf-8",
    )
    b2 = tmp_path / "output" / "books" / "Book B"
    b2.mkdir(parents=True)
    (b2 / "metadata.json").write_text(
        json.dumps({"slug": "book-b", "title": "Book B", "has_audio": False}),
        encoding="utf-8",
    )

    books_all = ac.discover_audiobook_books(has_audio_only=False)
    assert [b["slug"] for b in books_all] == ["book-a"]

    ac.write_chapter_qa_report(
        "book-a",
        1,
        "Chương 1",
        [
            {
                "chunk_id": 0, "cer": 0.25, "wer": 0.4, "expected_norm": "a b c d",
                "text": "a b c d", "start_s": 12.0, "repetitions": [{"phrase": "a b c", "n": 3, "count": 2, "index": 0}],
                "suspect": True, "error_type": "real_error", "reason": "lặp cụm từ; CER=0.250 > 0.15",
            },
            {
                "chunk_id": 1, "cer": 1.0, "wer": 1.0, "expected_norm": "e f g h",
                "text": "e f g h", "start_s": 30.0, "repetitions": [],
                "suspect": True, "error_type": "asr_gap", "reason": "asr_gap",
            },
        ],
    )
    out_md = Path(ac.write_all_books_summary_md(books_all))
    md_txt = out_md.read_text(encoding="utf-8")
    assert "`book-a`" in md_txt
    assert "25.00%" in md_txt
    assert "`00:12`" in md_txt


# ── 11. Sidecar, text_mismatch, alignment_collapse, merge dedup (Mục A–D) ────

def test_sidecar_write_load_and_alignment(tmp_path):
    import asr_check as ac

    sc_chunks = [
        {"chunk_id": 0, "text_after_prepare": "xin chào các bạn.", "start_s": 0.0, "end_s": 2.0},
        {"chunk_id": 1, "text_after_prepare": "hôm nay trời đẹp quá.", "start_s": 2.5, "end_s": 5.0},
    ]
    sc_path = Path(ab.write_chapter_sidecar(
        str(tmp_path), 1,
        vi_md_sha256="abc123",
        chapter_title="Chương 1",
        chunks=sc_chunks,
        voice="van_tinh",
        ref_sha256="deadbeef",
        vieneu_version="3.8.6",
    ))
    assert sc_path.name == "ch01.chunks.json"
    loaded = ac.load_chapter_sidecar(str(sc_path))
    assert loaded is not None
    assert loaded["vi_md_sha256"] == "abc123"
    assert loaded["chapter_title"] == "Chương 1"
    assert len(loaded["chunks"]) == 2

    words = [
        ("xin", 0.1, 0.4), ("chào", 0.5, 0.9), ("các", 1.0, 1.3), ("bạn", 1.4, 1.8),
        ("hôm", 2.6, 2.9), ("nay", 3.0, 3.3), ("trời", 3.4, 3.8), ("đẹp", 3.9, 4.3), ("quá", 4.4, 4.8),
    ]
    recs = ac._align_words_by_sidecar(words, loaded["chunks"], 5.5)
    assert len(recs) == 2
    assert recs[0]["cer"] == 0.0 and recs[0]["start_s"] == 0.0 and recs[0]["end_s"] == 2.0
    assert recs[1]["cer"] == 0.0 and recs[1]["start_s"] == 2.5 and recs[1]["end_s"] == 5.0


def test_detect_chapter_text_mismatch_and_alignment_collapse():
    import asr_check as ac

    # 1. Chương khớp bình thường
    chunks_ok = [("xin chào bạn tôi là minh hôm nay rất vui", True)]
    words_ok = [(w, i * 0.3, (i + 1) * 0.3) for i, w in enumerate("xin chào bạn tôi là minh hôm nay rất vui".split())]
    recs_ok = ac._align_words_to_chunks(words_ok, chunks_ok, 3.0)
    mm_ok = ac.detect_chapter_text_mismatch(chunks_ok, words_ok, recs_ok)
    assert mm_ok["status"] == "ok"

    # 2. Chương lệch độ dài / nội dung -> text_mismatch
    chunks_short = [("rừng na uy tác giả haruki murakami", True)]
    words_long = [(f"từ{i}", i * 0.2, (i + 1) * 0.2) for i in range(120)]
    recs_mm = ac._align_words_to_chunks(words_long, chunks_short, 24.0)
    mm_bad = ac.detect_chapter_text_mismatch(chunks_short, words_long, recs_mm, vi_mtime=200.0, mp3_mtime=100.0)
    assert mm_bad["status"] == "text_mismatch"
    assert mm_bad["vi_md_newer_than_mp3"] is True

    # 3. Một đoạn chiếm > 120s -> alignment_collapse, không gán CER nghìn % hay lặp cụm từ
    words_col = [(f"chữ{i % 4}", float(i) * 0.5, float(i) * 0.5 + 0.4) for i in range(320)]  # 160 giây
    recs_col = ac._align_words_to_chunks(words_col, chunks_ok, 165.0)
    assert recs_col[0]["error_type"] == "alignment_collapse"
    assert recs_col[0]["alignment_collapse"] is True
    assert recs_col[0]["cer"] == 0.0
    assert "lặp cụm từ" not in recs_col[0]["reason"]
    assert "alignment_collapse" in recs_col[0]["reason"]


def test_regen_threshold_and_severity(tmp_path, monkeypatch):
    import asr_check as ac

    monkeypatch.setattr(ac, "PROJECT_ROOT", str(tmp_path))
    # 1 đoạn lỗi nhẹ (CER 0.20, tổng chương < 5%) -> KHÔNG gợi ý tạo lại, mức 'chỉ nghe kiểm'
    recs_mild = [
        {"chunk_id": 0, "cer": 0.20, "wer": 0.25, "dur_ratio": 0.9, "expected_norm": "a b c d e", "repetitions": [], "suspect": True, "error_type": "real_error", "reason": "CER=0.200 > 0.15"},
        *[{"chunk_id": k, "cer": 0.0, "wer": 0.0, "dur_ratio": 1.0, "expected_norm": "a b c d e", "repetitions": [], "suspect": False, "error_type": "ok", "reason": ""} for k in range(1, 10)],
    ]
    p_mild = Path(ac.write_chapter_qa_report("s", 1, "C1", recs_mild))
    d_mild = json.loads(p_mild.read_text(encoding="utf-8"))
    assert d_mild["regen_recommended"] is False
    assert d_mild["regen_severity"] == "chỉ nghe kiểm"

    # text_mismatch -> không gợi ý tạo lại
    p_mm = Path(ac.write_chapter_qa_report("s", 2, "C2", recs_mild, status="text_mismatch"))
    d_mm = json.loads(p_mm.read_text(encoding="utf-8"))
    assert d_mm["regen_recommended"] is False
    assert d_mm["avg_cer"] == 0.0


def test_merge_chunks_prevents_duplicate_and_overlap():
    out_dir = Path(__file__).resolve().parents[2] / "scripts" / "output"
    if str(out_dir) not in sys.path:
        sys.path.insert(0, str(out_dir))
    import merge_chunks as mc

    overlap_tail = (
        "Dòng thứ nhất rất dài để kiểm tra phát hiện gối đầu giữa hai chunk liên tiếp trong cùng một chương.\n"
        "Dòng thứ hai cũng dài đủ để vượt ngưỡng một trăm hai mươi ký tự khi ghép chuỗi với nhau."
    )
    chunk_map = {
        0: {
            "chunk_id": 0, "total_chunks": 3, "chapter": "Ch1",
            "source_text": "Source 0 " * 20,
            "translated_text": "Mở đầu chương một.\n\n" + overlap_tail,
        },
        1: {
            "chunk_id": 1, "total_chunks": 3, "chapter": "Ch1",
            "source_text": "Source 0 " * 20,  # Trùng hoàn toàn source_text với chunk 0!
            "translated_text": "Mở đầu chương một bản trùng hoàn toàn.",
        },
        2: {
            "chunk_id": 2, "total_chunks": 3, "chapter": "Ch1",
            "source_text": "Source 2 " * 20,
            "translated_text": overlap_tail + "\n\nPhần kết chương một mới hoàn toàn.",
        },
    }
    cov = mc.validate_chunk_coverage([(k, v) for k, v in chunk_map.items()])
    assert cov["duplicate_source_pairs"] == [(0, 1)]

    res = mc.merge_texts(3, chunk_map, "bilingual", False, False)
    assert 1 in res["skipped_duplicate_chunks"]
    assert 2 in res["trimmed_overlap_chunks"]
    assert res["merged"].count("Dòng thứ nhất rất dài") == 1
    assert "Phần kết chương một mới hoàn toàn." in res["merged"]


def test_find_duplicate_passages_detects_long_block_ignores_short():
    qa_dir = Path(__file__).resolve().parents[2] / "scripts" / "qa"
    if str(qa_dir) not in sys.path:
        sys.path.insert(0, str(qa_dir))
    import find_duplicate_passages as fdp

    long_block = (
        "Buổi sáng mùa thu năm ấy, chúng tôi ngồi bên cửa sổ ngắm những hàng cây thay lá dọc con đường nhỏ yên tĩnh.\n"
        "Anh kể lại câu chuyện từ thuở thiếu thời khi lần đầu rời quê hương lên thành phố lập nghiệp với hai bàn tay trắng.\n"
        "Những năm tháng gian khó ấy đã rèn cho anh sự kiên nhẫn, lòng bao dung và niềm tin vững chắc vào tương lai phía trước.\n"
        "Chúng tôi trò chuyện say sưa suốt nhiều giờ liền mà không hề hay biết nắng chiều đã buông xuống trên mái nhà."
    )
    assert len(long_block) > 400
    short_refrain = "Hãy giữ tâm an nhiên mỗi ngày."
    text = (
        f"# Chương 1\n\n{short_refrain}\n\n{long_block}\n\n"
        f"{long_block.replace(chr(10), ' ')}\n\n{short_refrain}\n"
    )
    dups = fdp.find_duplicates_in_text(text, min_chars=300)
    assert len(dups) == 1
    assert dups[0]["similarity"] >= 0.95


# ── 12. Sửa rơi chữ, lượt xác nhận, text_changed & scan_artifact (Mục A–C) ──

def _make_fake_seg(text: str, words: list[tuple[str, float, float]], nsp: float = 0.05, lp: float = -0.1):
    from types import SimpleNamespace
    return SimpleNamespace(
        text=text,
        start=words[0][1] if words else 0.0,
        end=words[-1][2] if words else 0.0,
        no_speech_prob=nsp,
        avg_logprob=lp,
        words=[SimpleNamespace(word=w, start=s, end=e) for w, s, e in words],
    )


def test_transcribe_windowed_rescue_preserves_all_words_and_dedups_by_time():
    """Tái hiện bug rơi chữ mỗi 0.25s khi giải cứu cửa sổ rỗng + khử trùng ±0.30s theo thời gian."""
    import asr_check as ac
    import numpy as np

    sr = 16000
    # Gán biên độ nhẹ khác nhau theo từng đoạn thời gian để FakeASR biết đang nghe đoạn audio nào
    wav16 = np.full(int(36.0 * sr), 0.05, dtype=np.float32)
    wav16[int(13.5 * sr):int(30.0 * sr)] = 0.06
    wav16[int(26.0 * sr):] = 0.07

    sub1_words = [
        ("Còn", 2.24, 2.68), ("tôi", 2.68, 2.82), ("cũng", 2.82, 3.06), ("đã", 3.06, 3.28),
        ("tốt", 3.28, 3.50), ("nghiệp", 3.50, 3.68), ("đại", 3.68, 3.88), ("học,", 3.88, 4.14),
        ("chúng", 4.14, 4.58), ("tôi", 4.58, 4.86), ("ít", 4.86, 5.18), ("chơi", 5.18, 5.32),
        ("game", 5.32, 5.50), ("hẳn.", 5.50, 5.84),
    ]
    gap_words = [
        ("Vì", 0.65, 1.0), ("cách", 1.0, 1.4), ("một", 1.4, 1.8), ("màn", 1.8, 2.2), ("hình.", 2.2, 2.6),
    ]

    class FakeASR:
        def transcribe(self, sl, **kw):
            dur = len(sl) / sr
            head_val = float(sl[0]) if len(sl) else 0.0
            if dur >= 29.0 and kw.get("vad_filter", True):
                return iter([]), None
            if kw.get("vad_filter", True) and 15.0 <= dur <= 18.0:
                if abs(head_val - 0.05) < 0.005:  # chỉ nửa đầu [0..16.5]
                    return iter([_make_fake_seg("Còn tôi cũng đã tốt nghiệp đại học...", sub1_words)]), None
                return iter([]), None
            if not kw.get("vad_filter", True) and abs(head_val - 0.05) < 0.005:
                return iter([_make_fake_seg("Vì cách một màn hình.", gap_words)]), None
            if kw.get("vad_filter", True) and abs(head_val - 0.07) < 0.005:
                win2 = [("hẳn.", 0.0, 0.30), ("tiếp", 0.6, 1.0), ("theo", 1.1, 1.5)]
                return iter([_make_fake_seg("hẳn tiếp theo", win2)]), None
            return iter([]), None

    merged = ac._transcribe_windowed(wav16, FakeASR(), window_s=30.0, overlap_s=4.0, language="vi")
    norms = [ac.normalize_for_cer(w[0]) for w in merged]
    for expected_tok in ("còn", "tôi", "cũng", "đã", "tốt", "nghiệp", "đại", "học", "chúng", "ít", "chơi", "game", "hẳn", "vì", "cách", "một", "màn", "hình", "tiếp", "theo"):
        assert expected_tok in norms, f"Thiếu từ '{expected_tok}' trong {norms}"
    assert norms.count("tôi") == 2  # xuất hiện ở 2.68s và 4.58s -> phải giữ cả 2 vì cách > 0.3s

    # Kiểm tra trực tiếp khử trùng ±0.30s theo thời gian (cùng từ cách <=0.30s bỏ 1; cách 0.50s giữ cả 2)
    dup_by_time = ac._dedup_adjacent_words_by_time([
        ("tôi", 10.00, 10.20),
        ("tôi", 10.20, 10.40),
        ("tôi", 10.70, 10.90),
    ])
    assert len(dup_by_time) == 2
    assert [w[1] for w in dup_by_time] == [10.00, 10.70]


def test_confirm_chunk_window_scan_artifact_vs_confirmed_and_text_changed(tmp_path, monkeypatch):
    """Kiểm tra lượt xác nhận Mục B (`scan_artifact` vs `confirmed=True` & lặp cụm từ) và Mục C (`text_changed`)."""
    import asr_check as ac
    import numpy as np

    monkeypatch.setattr(ac, "PROJECT_ROOT", str(tmp_path))
    sr = 16000
    wav16 = np.full(int(30.0 * sr), 0.05, dtype=np.float32)

    records = [
        {"chunk_id": 0, "text": "đoạn mở đầu bình thường.", "transcript": "đoạn mở đầu bình thường",
         "transcript_norm": "đoạn mở đầu bình thường", "expected_norm": "đoạn mở đầu bình thường",
         "start_s": 0.0, "end_s": 4.0, "cer": 0.0, "wer": 0.0, "dur_ratio": 1.0,
         "repetitions": [], "suspect": False, "error_type": "ok", "reason": ""},
        {"chunk_id": 1, "text": "bố mẹ chồng cô ấy lần lượt qua đời.", "transcript": "không",
         "transcript_norm": "không", "expected_norm": "bố mẹ chồng cô ấy lần lượt qua đời",
         "start_s": 4.2, "end_s": 4.4, "cer": 0.97, "wer": 1.0, "dur_ratio": 0.08,
         "repetitions": [], "suspect": True, "error_type": "real_error",
         "reason": "CER=0.970 > 0.15; quá ngắn (dur_ratio=0.08, nghi nuốt chữ)"},
        {"chunk_id": 2, "text": "cô ta vẫn bình thản bước tiếp.", "transcript": "cô ta vẫn bình thản bước tiếp",
         "transcript_norm": "cô ta vẫn bình thản bước tiếp", "expected_norm": "cô ta vẫn bình thản bước tiếp",
         "start_s": 7.5, "end_s": 11.0, "cer": 0.0, "wer": 0.0, "dur_ratio": 1.0,
         "repetitions": [], "suspect": False, "error_type": "ok", "reason": ""},
        {"chunk_id": 3, "text": "cô ta có việc riêng cần xử lý.", "transcript": "cô ta có việc cô ta có việc cần xử lý",
         "transcript_norm": "cô ta có việc cô ta có việc cần xử lý", "expected_norm": "cô ta có việc riêng cần xử lý",
         "start_s": 12.0, "end_s": 17.0, "cer": 0.35, "wer": 0.5, "dur_ratio": 1.4,
         "repetitions": [{"phrase": "cô ta có việc", "n": 4, "count": 2, "index": 0}],
         "suspect": True, "error_type": "real_error", "reason": "lặp cụm từ; CER=0.350 > 0.15"},
    ]

    class FakeConfirmASR:
        def transcribe(self, sl, **kw):
            # Phân biệt bằng độ dài cửa sổ: idx=1 là [0.0..13.0] = 13.0s; idx=3 là [5.5..19.0] = 13.5s
            if kw.get("vad_filter") is False and abs(len(sl) / sr - 13.0) < 0.2:
                # Lần nghe lại cho đoạn 1: thực ra đọc ĐẦY ĐỦ và ĐÚNG!
                w = [
                    ("đoạn", 0.2, 0.6), ("mở", 0.6, 1.0), ("đầu", 1.0, 1.4), ("bình", 1.4, 1.8), ("thường.", 1.8, 2.3),
                    ("bố", 4.1, 4.4), ("mẹ", 4.4, 4.7), ("chồng", 4.7, 5.0), ("cô", 5.0, 5.3), ("ấy", 5.3, 5.6),
                    ("lần", 5.6, 5.9), ("lượt", 5.9, 6.2), ("qua", 6.2, 6.5), ("đời.", 6.5, 7.0),
                    ("cô", 7.6, 8.0), ("ta", 8.0, 8.4), ("vẫn", 8.4, 8.8), ("bình", 8.8, 9.2), ("thản", 9.2, 9.6), ("bước", 9.6, 10.0), ("tiếp.", 10.0, 10.6),
                ]
                return iter([_make_fake_seg("đoạn mở đầu bình thường bố mẹ chồng cô ấy lần lượt qua đời cô ta vẫn bình thản bước tiếp", w)]), None
            # Lần nghe lại cho đoạn 3: VẪN bị lặp "cô ta có việc cô ta có việc"
            w3 = [
                ("cô", 2.1, 2.4), ("ta", 2.4, 2.7), ("vẫn", 2.7, 3.0), ("bình", 3.0, 3.3), ("thản", 3.3, 3.6), ("bước", 3.6, 3.9), ("tiếp.", 3.9, 4.4),
                ("cô", 6.6, 6.9), ("ta", 6.9, 7.2), ("có", 7.2, 7.5), ("việc", 7.5, 7.8),
                ("cô", 7.9, 8.2), ("ta", 8.2, 8.5), ("có", 8.5, 8.8), ("việc", 8.8, 9.1),
                ("cần", 9.2, 9.5), ("xử", 9.5, 9.8), ("lý.", 9.8, 10.2),
            ]
            return iter([_make_fake_seg("cô ta vẫn bình thản bước tiếp cô ta có việc cô ta có việc cần xử lý", w3)]), None

    fake_asr = FakeConfirmASR()
    r1 = ac.confirm_chunk_window(wav16, records, 1, asr_model=fake_asr, total_dur=30.0)
    assert r1["error_type"] == "scan_artifact"
    assert r1["confirmed"] is False
    assert r1["suspect"] is False
    assert r1["raw_cer"] == 0.97

    r3 = ac.confirm_chunk_window(wav16, records, 3, asr_model=fake_asr, total_dur=30.0)
    assert r3["confirmed"] is True
    assert r3["error_type"] == "real_error"
    assert "lặp cụm từ" in r3["reason"]

    # Báo cáo trên chương ok: scan_artifact không tính vào avg_cer hay gợi ý tạo lại; chỉ r3 confirmed=True giữ gợi ý
    qa_path = Path(ac.write_chapter_qa_report("demo-confirm", 1, "Ch 1", [records[0], r1, records[2], r3], confirm_applied=True))
    rep = json.loads(qa_path.read_text(encoding="utf-8"))
    assert rep["scan_artifact_chunks"] == 1
    assert rep["confirmed_heavy_chunks"] == 1
    assert rep["regen_recommended"] is True

    # Kiểm tra Mục C: chương text_changed (vi_md_newer_than_mp3=True và sim in [0.55, 0.80))
    fake_changed = {
        "slug": "demo-changed", "chapter": 1, "title": "Ch 1", "status": "ok",
        "mismatch_info": {"len_ratio": 1.05, "similarity": 0.65, "empty_ratio": 0.0, "vi_md_newer_than_mp3": True},
        "chunks": [records[0], r3],
    }
    ns, mi, changed = ac.reclassify_chapter_report_from_json(fake_changed)
    assert ns == "text_changed"
    assert changed is True

    # text_changed bỏ qua CER nhưng VẪN giữ báo lặp cụm từ đã xác nhận
    tc_path = Path(ac.write_chapter_qa_report("demo-changed", 1, "Ch 1", [records[0], r3], status=ns, mismatch_info=mi, confirm_applied=True))
    tc_rep = json.loads(tc_path.read_text(encoding="utf-8"))
    assert tc_rep["avg_cer"] == 0.0
    assert tc_rep["confirmed_heavy_chunks"] == 1
    assert tc_rep["regen_recommended"] is True






