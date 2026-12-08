"""Chốt chặn: vi.md có khối lặp lớn thì audiobook_long phải dừng."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "audiobook"))
import audiobook_long as abl  # noqa: E402

NL = chr(10)
_PARA = (
    "Muốn dẫn dụ ai làm một việc gì theo ý ta, chỉ có cách là làm cho người ấy phát khởi cái ý muốn làm việc đó. "
    "Đừng bao giờ quên rằng mọi người đều khao khát được công nhận và được tôn trọng trong mắt người khác. "
    "Khi ta chân thành khen ngợi, người nghe sẽ mở lòng và sẵn sàng hợp tác với ta hơn rất nhiều. "
)


def _write(tmp_path, text):
    p = tmp_path / "vi.md"
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_clean_text_passes(tmp_path):
    rnd = random.Random(7)
    words = [f"từ{n}" for n in range(4000)]
    uniq = (NL * 2).join(" ".join(rnd.sample(words, 60)) + "." for _ in range(40))
    ok, msg = abl.check_vi_duplicates(_write(tmp_path, "## Chương 1" + NL * 2 + uniq))
    assert ok and msg == ""


def test_doubled_block_blocks(tmp_path):
    block = (NL * 2).join(_PARA + f"Ý số {i} khác nhau hoàn toàn {i * 104729}." for i in range(12))
    ok, msg = abl.check_vi_duplicates(_write(tmp_path, "## Chương 1" + NL * 2 + block + NL * 2 + block))
    assert not ok
    assert "khối văn bản lặp" in msg


def test_unreadable_file_does_not_block(tmp_path):
    ok, msg = abl.check_vi_duplicates(str(tmp_path / "khong_ton_tai.md"))
    assert ok
