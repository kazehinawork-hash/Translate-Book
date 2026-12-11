import sys
sys.path.insert(0, 'scripts')

from merge_chunks import merge_texts, validate_chunk_coverage


def _make_chunk(cid: int, text: str, chapter: str = '', total: int = 10,
                original_text: str | None = None,
                pinyin_text: str = '') -> tuple[int, dict]:
    return (cid, {
        'chunk_id': cid,
        'chapter': chapter,
        'total_chunks': total,
        'translated_text': text,
        'original_text': original_text if original_text is not None else text,
        'pinyin_text': pinyin_text,
        'word_count_source': len(text.split()),
        'word_count_translated': len(text.split()),
    })


class TestChunkCoverage:
    def test_duplicate_ids_and_inconsistent_totals(self):
        result = validate_chunk_coverage([
            (0, {"chunk_id": 0, "total_chunks": 2, "translated_text": "A"}),
            (0, {"chunk_id": 0, "total_chunks": 3, "translated_text": "B"}),
        ])
        assert result["duplicate_ids"] == [0]
        assert result["inconsistent_totals"] == [2]

    def test_missing_and_empty_ids(self):
        result = validate_chunk_coverage([
            (0, {"chunk_id": 0, "total_chunks": 3, "translated_text": "A"}),
            (2, {"chunk_id": 2, "total_chunks": 3, "translated_text": ""}),
        ])
        assert result["missing_ids"] == [1]
        assert result["empty_ids"] == [2]
        assert result["missing_all"] == [1, 2]


class TestChapterHeadings:
    def test_no_chapter_field(self):
        chunks = dict([
            _make_chunk(0, 'Content 0'),
            _make_chunk(1, 'Content 1'),
        ])
        result = merge_texts(2, chunks, 'bilingual', False, False)
        assert '## ' not in result['merged'], 'No headings expected when chapter field is empty'
        assert result['merged_count'] == 2

    def test_single_chapter(self):
        chunks = dict([
            _make_chunk(0, 'Content 0', chapter='Chuong 1'),
            _make_chunk(1, 'Content 1'),
        ])
        result = merge_texts(2, chunks, 'bilingual', False, False)
        # merge_texts không tự chèn '## <chapter>' để tránh trùng heading đã nằm sẵn trong chunk
        assert '## Chuong 1' not in result['merged']
        assert 'page-break-before' not in result['merged']
        assert 'Content 0' in result['merged'] and 'Content 1' in result['merged']

    def test_two_chapters(self):
        chunks = dict([
            _make_chunk(0, 'Content 0', chapter='Chuong 1'),
            _make_chunk(1, 'Content 1'),
            _make_chunk(2, 'Content 2', chapter='Chuong 2'),
            _make_chunk(3, 'Content 3'),
        ])
        result = merge_texts(4, chunks, 'bilingual', False, False)
        assert result['merged'].count('page-break-before') == 1
        assert 'Content 0' in result['merged'] and 'Content 2' in result['merged']

    def test_consecutive_same_chapter_no_repeat(self):
        chunks = dict([
            _make_chunk(0, 'Content 0', chapter='Chuong 1'),
            _make_chunk(1, 'Content 1', chapter='Chuong 1'),
            _make_chunk(2, 'Content 2', chapter='Chuong 2'),
        ])
        result = merge_texts(3, chunks, 'bilingual', False, False)
        count = result['merged'].count('page-break-before')
        assert count == 1, f'Expected 1 page-break (no repeat for same chapter), got {count}'

    def test_heading_before_first_chunk(self):
        chunks = dict([
            _make_chunk(0, 'Mo dau'),
            _make_chunk(1, 'Chap 1 start', chapter='Chuong 1'),
            _make_chunk(2, 'More content'),
        ])
        result = merge_texts(3, chunks, 'bilingual', False, False)
        # Chunk 0 chưa có chapter nên không kích hoạt page-break trước chapter đầu tiên (Chuong 1)
        assert 'page-break-before' not in result['merged']
        pos0 = result['merged'].find('Mo dau')
        pos1 = result['merged'].find('Chap 1 start')
        assert 0 <= pos0 < pos1

    def test_page_break_before_second_chapter(self):
        chunks = dict([
            _make_chunk(0, 'Intro', chapter='Mo dau'),
            _make_chunk(1, 'Chap 1', chapter='Chuong 1'),
        ])
        result = merge_texts(2, chunks, 'bilingual', False, False)
        assert "page-break-before" in result['merged'], 'Expected page-break before second chapter'
        first_pos = result['merged'].find('Intro')
        page_break_pos = result['merged'].find('page-break-before')
        second_pos = result['merged'].find('Chap 1')
        assert first_pos < page_break_pos < second_pos

    def test_trilingual_with_chapters(self):
        chunks = dict([
            _make_chunk(0, '## Chương 1\nLine 1B', chapter='Chuong 1',
                        original_text='## 第一章\nLine 1B', pinyin_text='## Dì yī zhāng\nL1B'),
            _make_chunk(1, 'Line 2', chapter='Chuong 2',
                        original_text='Line 2', pinyin_text='L2'),
        ])
        result = merge_texts(2, chunks, 'trilingual', False, False)
        assert '## Chương 1' in result['merged']
        assert 'tri-block' in result['merged']
        assert result['merged'].count('page-break-before') == 1


class TestPostMergeDuplicateWarning:
    def test_warns_without_deleting_when_merged_has_duplicate(self, capsys):
        from pathlib import Path
        from merge_chunks import check_post_merge_duplicates, print_post_merge_duplicate_warning

        para = (
            "Đây là một đoạn văn bản mẫu dài vượt quá ngưỡng ba trăm ký tự chuẩn hoá dùng để kiểm tra cảnh báo sau bước merge "
            "nhằm bảo đảm script merge_chunks luôn tự động phát hiện chính xác các khối văn bản lặp lại giữa nhiều chương sách "
            "và chỉ in thông báo cảnh báo rõ ràng cho người sử dụng kiểm tra, tuyệt đối không tự động xoá nội dung dịch đã hợp nhất từ các chunk hoàn chỉnh."
        )
        merged = f"# Chương 1\n\n{para}\n\n# Chương 2\n\n{para}\n"
        dups = check_post_merge_duplicates(merged, "bilingual")
        assert len(dups) == 1
        print_post_merge_duplicate_warning(dups, "test-book", Path("vi.md"))
        out = capsys.readouterr().out
        assert "CẢNH BÁO LẶP VĂN BẢN SAU MERGE" in out
        assert "find_duplicate_passages.py --book test-book" in out
        assert merged.count(para) == 2


def test_merge_texts_drops_xml_junk_lines_keeping_alignment():
    import merge_chunks as mc
    chunk = {
        "chunk_id": 0, "total_chunks": 1, "chapter": "c",
        "original_text": "xml version='1.0' encoding='utf-8'?\n\n你好。\n\n再见。",
        "pinyin_text": "xml version='1.0' encoding='utf-8'?\n\nnǐ hǎo.\n\nzàijiàn.",
        "translated_text": "xml version='1.0' encoding='utf-8'?\n\nXin chào.\n\nTạm biệt.",
    }
    for fmt in ("bilingual", "trilingual"):
        res = mc.merge_texts(1, {0: chunk}, fmt, False, False)
        assert "xml version" not in res["merged"]
        assert "Xin chào." in res["merged"] and "Tạm biệt." in res["merged"]
    tri = mc.merge_texts(1, {0: chunk}, "trilingual", False, False)["merged"]
    assert tri.count('class="tri-block"') == 2
