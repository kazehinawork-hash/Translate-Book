import sys

sys.path.insert(0, 'scripts')
import manage_input as mi  # noqa: E402


def test_latin_key_strips_vietnamese_diacritics():
    assert mi._latin_key("Rừng Na-uy - Haruki") == mi._latin_key("Rung Na-uy - Haruki") == "rungnauyharuki"
    assert mi._latin_key("Đắc Nhân Tâm") == "dacnhantam"


def test_slug_from_file_prefers_exact_source_file_and_handles_accents():
    known = {"rung-na-uy": "audio", "zuo-yi-ge-gang-gang-hao-de-nu-zi-2": "audio"}
    by_source = {"做一个刚刚好的女子 2.pdf": "zuo-yi-ge-gang-gang-hao-de-nu-zi-2"}
    # file có số tập: trước đây luôn bị coi là chưa làm, nay khớp chính xác theo source_file
    assert mi.slug_from_file("做一个刚刚好的女子 2.pdf", known, by_source) == "zuo-yi-ge-gang-gang-hao-de-nu-zi-2"
    # tên file có dấu / không dấu đều khớp slug không dấu
    assert mi.slug_from_file("Rừng Na-uy.epub", known, by_source) == "rung-na-uy"
    assert mi.slug_from_file("Rung Na-uy.pdf", known, by_source) == "rung-na-uy"
    assert mi.slug_from_file("Sách lạ.epub", known, by_source) is None
