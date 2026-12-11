import sys
from pathlib import Path

import pytest

pytest.importorskip("ebooklib")
pytest.importorskip("bs4")
pytest.importorskip("markdownify")
from ebooklib import epub  # noqa: E402

_ROOT = Path(__file__).resolve().parent.parent
_EXTRACT_DIR = _ROOT / "scripts" / "extract"
_QA_DIR = _ROOT / "scripts" / "qa"
for _p in (_EXTRACT_DIR, _QA_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import epub_extract  # noqa: E402
import find_duplicate_passages  # noqa: E402


def test_strip_duplicate_html_blocks_removes_merged_copy_keeps_valid_and_short():
    """XHTML có các đoạn ngắn/vừa rồi một <p> dài lặp toàn bộ → bị bỏ; giữ đoạn dài khác nội dung và trích dẫn <300 ký tự."""
    p1 = (
        "Buổi sáng hôm ấy trời trong xanh lạ thường, từng tia nắng ấm áp len lỏi qua khe cửa sổ "
        "chiếu xuống mặt bàn gỗ cũ kỹ nơi chúng tôi thường ngồi đọc sách và trò chuyện mỗi dịp cuối tuần."
    )
    p2 = (
        "Ông giáo già mở cuốn sổ tay bọc da nâu, chậm rãi kể lại những kỷ niệm khó quên từ thuở còn "
        "ngồi trên ghế nhà trường với biết bao hoài bão tuổi trẻ và những bài học đường đời sâu sắc."
    )
    assert len(p1) + len(p2) >= 350

    short_quote = "Hãy sống tử tế mỗi ngày."
    merged_dup = f"{p1} {p2}"
    distinct_long = (
        "Chiều buông xuống trên bến sông nhỏ, tiếng còi tàu vang lên từ phía xa báo hiệu một chuyến hải trình mới sắp bắt đầu. "
        "Những người thủy thủ lặng lẽ thu dọn dây thừng, ánh đèn vàng hắt xuống mặt nước gợn sóng lăn tăn phản chiếu bầu trời tím sẫm "
        "cuối ngày khi thành phố vừa lên đèn rực rỡ dọc theo hai bên bờ kè."
    )
    assert len(distinct_long) >= 300

    html = (
        "<html><body>"
        f"<p>{p1}</p>"
        f"<p>{short_quote}</p>"
        f"<p>{p2}</p>"
        f"<p>{short_quote}</p>"
        f"<p class='calibre2'>{merged_dup}</p>"
        f"<p>{distinct_long}</p>"
        "</body></html>"
    )

    cleaned_html, warnings, _, _ = epub_extract.strip_duplicate_html_blocks(html, "SectionTest.xhtml")
    md = epub_extract.html_to_markdown(cleaned_html)

    assert len(warnings) == 1
    assert warnings[0]["file"] == "SectionTest.xhtml"
    assert warnings[0]["length"] >= 300
    assert md.count("Buổi sáng hôm ấy trời trong xanh lạ thường") == 1
    assert md.count(short_quote) == 2  # < 300 ký tự giữ nguyên cả 2 lần
    assert "tiếng còi tàu vang lên từ phía xa" in md


def test_merged_block_keeps_original_short_and_new_sentence_at_end_and_head():
    """Tái hiện đúng lỗi mất câu: đoạn ngắn gốc + các đoạn khác + <p> gộp dài có câu mới ở cuối (và đầu)."""
    short_orig = (
        "Muốn dẫn dụ ai, phải trước hết khêu gợi cho người đó có lòng ham muốn nhiệt liệt đã. "
        "Làm được như vậy thì người trong bốn bể sẽ là bạn của ta."
    )
    filler_a = (
        "Ông lão kể lại câu chuyện từ thời còn đi học ở một thị trấn nhỏ ven sông, "
        "nơi mọi người đều quen biết nhau và thường trao đổi sách báo mỗi buổi chiều tà sau giờ làm việc."
    )
    filler_b = (
        "Những lá thư viết tay được cất giữ cẩn thận suốt nhiều thập kỷ vẫn giữ nguyên nét mực xanh "
        "cùng lời khuyên chân thành về cách đối nhân xử thế mà ông luôn tâm niệm suốt cuộc đời mình."
    )
    new_tail = "Đây là câu quy tắc tổng kết cực kỳ quan trọng chỉ xuất hiện duy nhất ở cuối đoạn gộp."
    new_head = "Lời dặn mở đầu mới tinh này cũng không bao giờ được phép bị xoá nhầm khỏi bản trích."

    merged = f"{new_head} {short_orig} {filler_a} {filler_b} {new_tail}"
    assert len(short_orig) < 250
    assert len(merged) >= 500

    html = (
        "<html><body>"
        f"<p>{short_orig}</p>"
        f"<p>{filler_a}</p>"
        f"<p>{filler_b}</p>"
        f"<p>{merged}</p>"
        "</body></html>"
    )

    cleaned_html, warnings, _, _ = epub_extract.strip_duplicate_html_blocks(html, "MergedEnd.xhtml")
    md = epub_extract.html_to_markdown(cleaned_html)

    assert len(warnings) == 1
    assert md.count("Muốn dẫn dụ ai, phải trước hết khêu gợi") == 1
    assert md.count("Làm được như vậy thì người trong bốn bể sẽ là bạn của ta") == 1
    assert md.count(new_head) == 1
    assert md.count(new_tail) == 1
    assert md.count("Ông lão kể lại câu chuyện từ thời còn đi học") == 1


def test_merged_block_keeps_new_sentence_in_middle():
    """Khối gộp dài chứa phần lặp trước + câu mới ở GIỮA + phần lặp sau → giữ câu mới ở giữa, bỏ phần lặp."""
    part_a = (
        "Ánh nắng sớm mai trải đều trên cánh đồng lúa chín vàng óng ả ở ngoại ô thành phố yên bình. "
        "Từng đàn chim sẻ ríu rít bay lượn qua những hàng cây cổ thụ ven con đường đất đỏ dẫn vào ngôi làng cổ. "
        "Mọi người bắt đầu một ngày lao động mới với nụ cười rạng rỡ, ánh mắt tự tin và tinh thần phấn chấn khác thường."
    )
    part_b = (
        "Đến buổi trưa, gió mát từ dòng sông lớn thổi lên khiến không khí dịu hẳn xuống giữa ngày hè oi ả oi bức. "
        "Mấy bác nông dân ngồi nghỉ dưới bóng đa cổ thụ đầu làng, rót chén nước chè xanh đặc sánh và kể cho nhau nghe "
        "chuyện mùa màng năm nay bội thu hơn hẳn những năm trước nhờ thời tiết vô cùng thuận hòa."
    )
    mid_new = "Chính khoảnh khắc nghỉ ngơi giữa trưa ấy là chi tiết mới quan trọng cần được giữ nguyên vẹn."
    assert len(part_a) >= 300 and len(part_b) >= 300

    html = (
        "<html><body>"
        f"<p>{part_a}</p>"
        f"<p>{part_b}</p>"
        f"<p>{part_a} {mid_new} {part_b}</p>"
        "</body></html>"
    )

    cleaned_html, warnings, _, _ = epub_extract.strip_duplicate_html_blocks(html, "MergedMid.xhtml")
    md = epub_extract.html_to_markdown(cleaned_html)

    assert len(warnings) == 1
    assert md.count("Ánh nắng sớm mai trải đều trên cánh đồng lúa chín") == 1
    assert md.count("Đến buổi trưa, gió mát từ dòng sông lớn thổi lên") == 1
    assert md.count(mid_new) == 1


def test_two_partially_similar_long_paragraphs_kept():
    """Hai đoạn hợp lệ dài giống nhau một phần (similarity < 0.95) đều phải được giữ nguyên cả hai."""
    shared_intro = (
        "Trong cuốn nhật ký hành trình mùa thu năm ấy, tác giả ghi chép tỉ mỉ từng chặng đường vượt đèo cao "
        "và cảm giác choáng ngợp khi đứng trước thung lũng mây mù lúc bình minh vừa ló rạng."
    )
    tail_1 = (
        "Đoạn thứ nhất kể về cuộc gặp gỡ tình cờ với người dẫn đường bản địa dày dạn kinh nghiệm, "
        "người đã chỉ cho cả đoàn lối tắt an toàn băng qua cánh rừng thông rậm rạp trước khi cơn mưa chiều ập tới."
    )
    tail_2 = (
        "Đoạn thứ hai ghi lại đêm cắm trại bên hồ nước phẳng lặng dưới bầu trời đầy sao sáng rực, "
        "nơi mọi thành viên quây quần bên ánh lửa ấm áp để chia sẻ những bài học quý giá sau chuyến đi dài."
    )
    b1 = f"{shared_intro} {tail_1}"
    b2 = f"{shared_intro} {tail_2}"
    assert len(shared_intro) < 300
    assert len(b1) >= 300 and len(b2) >= 300

    html = f"<html><body><p>{b1}</p><p>{b2}</p></body></html>"
    cleaned_html, warnings, _, _ = epub_extract.strip_duplicate_html_blocks(html, "PartialSim.xhtml")
    md = epub_extract.html_to_markdown(cleaned_html)

    assert warnings == []
    assert "cuộc gặp gỡ tình cờ với người dẫn đường bản địa" in md
    assert "đêm cắm trại bên hồ nước phẳng lặng" in md


def test_safety_rollback_when_dedup_drops_sentence():
    """Chốt an toàn bắt buộc: nếu dedup làm mất bất kỳ câu >= 20 ký tự nào → huỷ dedup và giữ nguyên bản gốc."""
    p1 = (
        "Buổi sáng mùa đông sương phủ trắng xóa khắp con đường nhỏ dẫn ra bến đò cũ ven sông. "
        "Tiếng bước chân nhẹ nhàng vang lên giữa không gian tĩnh mịch trước khi mặt trời thức giấc. "
        "Người lái đò già cẩn thận kiểm tra mái chèo gỗ trước chuyến qua sông đầu tiên trong ngày mới."
    )
    unique_important = "Câu quan trọng tuyệt đối này bị sự cố dedup lỡ tay xoá mất và chốt an toàn phải cứu lại."

    html = f"<html><body><p>{p1}</p><p>{unique_important}</p></body></html>"

    def _buggy_drop(soup):
        for tag in list(soup.find_all("p")):
            if "Câu quan trọng tuyệt đối" in tag.get_text():
                tag.decompose()

    cleaned_html, warnings, _, _ = epub_extract.strip_duplicate_html_blocks(
        html,
        "Rollback.xhtml",
        _debug_drop_sentence_hook=_buggy_drop,
    )
    md = epub_extract.html_to_markdown(cleaned_html)

    assert unique_important in md
    assert "Người lái đò già cẩn thận kiểm tra mái chèo gỗ" in md
    rb_warnings = [w for w in warnings if w.get("dedup_rolled_back")]
    assert len(rb_warnings) == 1
    assert rb_warnings[0]["action"] == "rollback"
    assert any("Câu quan trọng tuyệt đối" in s for s in rb_warnings[0]["missing_sentences"])


def test_lay_text_sach_keep_duplicates_and_report_only_flags(tmp_path):
    """Kiểm tra mặc định bỏ đoạn lặp giữa 2 XHTML, keep_duplicates=True và dedup_report_only=True giữ nguyên."""
    para = (
        "Một người biết lắng nghe chân thành luôn tạo được cảm giác an tâm cho người đối diện, "
        "bởi ai trong chúng ta cũng mong muốn câu chuyện của mình được thấu hiểu và tôn trọng. "
        "Khi bạn đặt câu hỏi khéo léo về sở thích, niềm vui hay ước mơ của họ, cuộc trò chuyện tự nhiên "
        "sẽ trở nên cởi mở, gần gũi và đầy thiện cảm hơn rất nhiều."
    )
    assert len(para) >= 300

    book = epub.EpubBook()
    book.set_identifier("test-dup-id")
    book.set_title("Test Dup EPUB")
    book.set_language("vi")
    book.add_author("Test Author")

    c1 = epub.EpubHtml(title="Ch1", file_name="ch1.xhtml", lang="vi")
    c1.content = f"<html><body><h1>Chương 1</h1><p>{para}</p></body></html>"
    c2 = epub.EpubHtml(title="Ch2", file_name="ch2.xhtml", lang="vi")
    c2.content = f"<html><body><h1>Chương 2</h1><p>{para}</p><p>Đoạn mới ở chương hai.</p></body></html>"
    book.add_item(c1)
    book.add_item(c2)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.toc = (epub.Link("ch1.xhtml", "Ch1", "ch1"), epub.Link("ch2.xhtml", "Ch2", "ch2"))
    book.spine = ["nav", c1, c2]

    epub_file = tmp_path / "sample_dup.epub"
    epub.write_epub(str(epub_file), book)

    ch_clean, _, warns_clean = epub_extract.lay_text_sach(epub_file, keep_duplicates=False)
    assert len(warns_clean) == 1
    assert warns_clean[0]["file"] == "ch2.xhtml"
    combined_clean = "\n".join(c["content"] for c in ch_clean)
    assert combined_clean.count("Một người biết lắng nghe chân thành") == 1
    assert "Đoạn mới ở chương hai." in combined_clean

    ch_keep, _, warns_keep = epub_extract.lay_text_sach(epub_file, keep_duplicates=True)
    assert warns_keep == []
    combined_keep = "\n".join(c["content"] for c in ch_keep)
    assert combined_keep.count("Một người biết lắng nghe chân thành") == 2

    ch_rep, _, warns_rep = epub_extract.lay_text_sach(epub_file, dedup_report_only=True)
    assert len(warns_rep) == 1
    assert warns_rep[0]["action"].startswith("report_only_")
    combined_rep = "\n".join(c["content"] for c in ch_rep)
    assert combined_rep.count("Một người biết lắng nghe chân thành") == 2


def test_real_dac_nhan_tam_epub_zero_missing_zero_duplicates(tmp_path):
    """Tích hợp trên EPUB thật Đắc Nhân Tâm: 0 câu mất, 0 khối lặp >= 300, 7 câu tổng kết có đúng 1 lần."""
    candidates = list((_ROOT / "input").rglob("Đắc Nhân Tâm - Dale Carnegie.epub"))
    if not candidates:
        pytest.skip("Không có file Đắc Nhân Tâm - Dale Carnegie.epub trong input/")
    epub_path = candidates[0]

    ch_clean, meta_clean, warns = epub_extract.lay_text_sach(epub_path, keep_duplicates=False)
    clean_md = "\n\n".join(c["content"] for c in ch_clean)
    assert not any(w.get("dedup_rolled_back") for w in warns)

    ch_keep, _, _ = epub_extract.lay_text_sach(epub_path, keep_duplicates=True)
    keep_md = "\n\n".join(c["content"] for c in ch_keep)

    assert epub_extract.verify_no_missing_sentences(keep_md, clean_md) == []

    clean_full = "\n".join(
        [
            f"# {meta_clean['title']}\n",
            f"**Tác giả**: {meta_clean['author']}  ",
            f"**Ngôn ngữ gốc**: {meta_clean['language']}  ",
            f"**Số chương (EPUB items)**: {len(ch_clean)}\n",
            "---\n",
        ]
        + [f"\n## [{i}] {c['name']}\n\n{c['content']}\n\n---\n" for i, c in enumerate(ch_clean, 1)]
    )

    orig_raw = _ROOT / "working" / "extracted" / "dac-nhan-tam" / "raw.md"
    if orig_raw.exists():
        # raw.md cũ có thể còn dòng rác "xml version=..." (lỗi extract đã sửa) → bỏ khỏi bản tham chiếu
        ref_raw = "\n".join(
            ln for ln in orig_raw.read_text(encoding="utf-8").splitlines()
            if not ln.strip().lower().startswith(("xml version", "## [", "**số chương"))
        )  # chương chỉ có rác XML nay bị bỏ → tiêu đề kỹ thuật/số chương cũng khác, không phải mất nội dung
        assert epub_extract.verify_no_missing_sentences(ref_raw, clean_full) == []

    dups_full = find_duplicate_passages.find_duplicates_in_text(clean_full, min_chars=300)
    assert dups_full == [], f"Vẫn còn khối lặp >= 300 ký tự trong clean_full: {dups_full}"
    non_overlap_dups = [
        d for d in find_duplicate_passages.find_duplicates_in_text(clean_md, min_chars=300)
        if d["pos2_start"] >= d["pos1_end"]
    ]
    assert non_overlap_dups == [], f"Vẫn còn khối lặp không gối đầu >= 300 ký tự: {non_overlap_dups}"

    summary_sentences = [
        "Muốn dẫn dụ ai, phải trước hết khêu gợi cho người đó có lòng ham muốn nhiệt liệt đã",
        "Làm được như vậy, thì người trong bốn bể sẽ là bạn của ta",
        "Vậy muốn có hạnh phúc trong gia đình",
        '"Xin nâng niu, săn sóc bạn trăm năm của bạn"',
        "Vậy nếu bạn muốn được thương mến, xin nhớ quy tắc thứ hai này",
        "Vậy muốn cho người mến, bạn theo quy tắc thứ tư sau này",
        "Vậy muốn dẫn dụ người khác cho họ nghĩ như mình, bạn phải theo quy tắc thứ nhất này",
    ]
    for s in summary_sentences:
        assert clean_md.count(s) == 1, f"Câu mẫu '{s}' xuất hiện {clean_md.count(s)} lần"


def test_html_to_markdown_drops_xml_declaration_doctype_and_head_title():
    """`<?xml ...?>` không được lọt thành dòng chữ 'xml version=...' trong raw.md."""
    html = (
        "<?xml version='1.0' encoding='utf-8'?>\n<!DOCTYPE html><html><head><title>Tên sách</title></head>"
        "<body><!-- ghi chú --><h1>Chương 1</h1><p>Xin chào.</p></body></html>"
    )
    out = epub_extract.html_to_markdown(html)
    assert "xml version" not in out
    assert "Tên sách" not in out
    assert out == "# Chương 1\n\nXin chào."
