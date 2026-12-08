"""Unit tests cho việc tách thư mục QA khi dùng --out-dir / --audio-dir (tránh ghi đè working/qa_audio)."""
import os
import sys
from pathlib import Path

AUDIOBOOK_DIR = Path(__file__).resolve().parents[2] / "scripts" / "audiobook"
if str(AUDIOBOOK_DIR) not in sys.path:
    sys.path.insert(0, str(AUDIOBOOK_DIR))

import asr_check as ac
import audiobook_long as ab


def test_resolve_qa_dir_uses_default_when_no_override():
    slug = "test-book-qa-default"
    expected = os.path.join(ac.PROJECT_ROOT, "working", "qa_audio", slug)
    assert os.path.normcase(ac.resolve_qa_dir(slug)) == os.path.normcase(expected)

    # Khi --audio-dir trùng với thư mục audiobook mặc định -> giữ working/qa_audio/<slug>
    default_audio = os.path.join(ac.PROJECT_ROOT, "output", "books", "Test Book", "audiobook")
    assert os.path.normcase(
        ac.resolve_qa_dir(slug, audio_dir_override=default_audio, default_audio_dir=default_audio)
    ) == os.path.normcase(expected)


def test_resolve_qa_dir_redirects_to_out_dir_qa_when_custom(tmp_path):
    slug = "test-book-qa-custom"
    custom_out = tmp_path / "exp_audio"
    default_audio = os.path.join(ac.PROJECT_ROOT, "output", "books", "Test Book", "audiobook")

    qa_path = ac.resolve_qa_dir(
        slug,
        audio_dir_override=str(custom_out),
        default_audio_dir=default_audio,
    )
    assert os.path.normcase(qa_path) == os.path.normcase(str(custom_out / "qa"))

    # Phía audiobook_long.resolve_audiobook_qa_dir trả <out_dir>/qa khi custom_out_dir=True và khác mặc định
    book_dir = str(tmp_path / "real_book")
    assert ab.resolve_audiobook_qa_dir(slug, str(custom_out), book_dir, custom_out_dir=True) == str(custom_out / "qa")
    assert ab.resolve_audiobook_qa_dir(slug, os.path.join(book_dir, "audiobook"), book_dir, custom_out_dir=True) is None
    assert ab.resolve_audiobook_qa_dir(slug, str(custom_out), book_dir, custom_out_dir=False) is None


def test_write_qa_report_and_summary_respect_qa_dir_override(tmp_path):
    slug = "unit-test-isolated-slug"
    real_qa_dir = Path(ac.PROJECT_ROOT) / "working" / "qa_audio" / slug
    assert not real_qa_dir.exists()

    custom_qa_dir = tmp_path / "custom_out" / "qa"
    records = [
        {"chunk_id": 0, "text": "Xin chào", "cer": 0.01, "suspect": False, "attempts": 1},
    ]

    rep = ac.write_chapter_qa_report(
        slug, 1, "Chương 1", records, qa_dir_override=str(custom_qa_dir)
    )
    summary = ac.write_summary_md(slug, qa_dir_override=str(custom_qa_dir))

    assert Path(rep).exists()
    assert Path(rep).parent == custom_qa_dir
    assert Path(summary).exists()
    assert Path(summary).parent == custom_qa_dir
    # Thư mục working/qa_audio/<slug> không bị tạo hoặc chạm vào
    assert not real_qa_dir.exists()
