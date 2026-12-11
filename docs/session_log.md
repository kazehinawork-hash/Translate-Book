# 📔 SESSION LOG — Nhật ký phiên làm việc

> Append-only: mỗi phiên thêm **1 entry ở CUỐI file**. Entry mới nhất nằm dưới cùng.
> **ĐẦU PHIÊN**: agent đọc 2 entry CUỐI để biết việc gần nhất.
> Mỗi entry: `## YYYY-MM-DD` + **Đã làm** / **File đổi** / **Còn dở** / **Git**.

---

## 2026-12-06 — Nâng cấp clone giọng & độ chính xác đọc của audiobook (A1-D3)

### Đã làm
- **A1–A5 (Sửa lỗi nền tảng)**:
  - `manage_voice.py` & `audiobook_long.py`: thêm `--ref-denoise {auto,on,off}` (mặc định `auto`, bật denoise nếu metadata voice chưa `"clean": true`), thêm `--separate` dùng Demucs `htdemucs` tách stem `vocals` trước khi cắt, tạo 2 mẫu so sánh `output/samples/ref_denoise_on.mp3` (CER 0.36%) và `output/samples/ref_denoise_off.mp3` (CER 0.71%). Bổ sung shim fallback `torchaudio.load` → `soundfile` khi `torchcodec` thiếu FFmpeg DLL trên Windows.
  - Gỡ tham số chết `style="doc_truyen"` (v3 Turbo đã deprecated `style`) và sửa bug vòng lặp `to_gen` trong `generate_chapter_audio` khiến batch giữa bị fallback sang chạy tuần tự.
  - Cập nhật `DEFAULT_PRONOUNCE` (chuyển vào `pronunciation.py` làm nguồn duy nhất): `"google": "gu gồ"`, `"docx": "đóc ích"`, `"xlsx": "ích eo ét ích"`, `"https": "hát tê tê pê ét"`, 0 chữ Latin trần. Xoá 3 mục identity vô tác dụng trong `working/profile/ban-co-nam-cho-ngoi-pronunciation.json`.
  - Hợp nhất pipeline chuẩn hoá/phát âm chạy đúng 1 lần trước chunking (`normalize_for_tts` → `apply_pronunciation` [giữ nguyên hoa/thường, ưu tiên `inline > per-book > --pronounce-json > DEFAULT`] → `normalize_by_sea_g2p` [bộ chuẩn hoá duy nhất, bỏ `vietnormalizer`]).
- **B1–B3 (ASR QA với `faster-whisper`)**:
  - Tạo `scripts/audiobook/asr_check.py`: load singleton `large-v3` CUDA (fallback CPU `small`), `check_chunk()` tính CER/WER (giữ dấu thanh, tự chuẩn hoá chữ số ở transcript qua `sea_g2p`) và `dur_ratio` (~0.27 s/âm tiết); chế độ `--scan` căn chỉnh timestamp từng chunk với auto-offset chương, xuất `working/qa_audio/<slug>/chXX.json` và `summary.md` (kèm `--fix`).
  - Tích hợp `--asr-check`, `--asr-cer-max 0.15`, `--asr-retries 2`, `--spk-sim-min 0.70` vào `audiobook_long.py` (giữ batching, retry riêng chunk lỗi và chọn bản CER thấp nhất).
- **C1–C4 (Clone giọng & cache enrollment)**:
  - Nâng cấp `validate_reference` thêm ước lượng SNR, clipping, tỷ lệ khoảng lặng, nghi nhạc nền.
  - Thêm `extract --auto-best N` (mặc định 6) chấm `speaker_emb` cosine + `(1 - CER)` trên câu test chuẩn, xuất mẫu nghe vào `output/samples/voice_candidates/` và lưu giọng tốt nhất `van_tinh_v2` (từ `core/Ke_chuyen.mp3`, giữ nguyên `active.wav`).
  - Thêm `enroll_or_load_voice` dùng `save_voices` cache vào `working/voices_cache/`, đưa `ref_sha256` + `ref_denoise` vào `_audio_cache_signature`.
- **D1–D3 (Văn bản & test)**:
  - Tạo `scripts/audiobook/build_pronunciation.py` đọc `glossary/master.csv` sinh nháp `working/profile/<slug>-pronunciation.json` (merge an toàn).
  - Thêm `filter_foreign_text` chặn/cảnh báo Hán/Kana/Pinyin sót kèm vị trí và tổng số cuối lần chạy.
  - Tạo `tests/audiobook/test_text_pipeline.py` (44 test cases pass), cập nhật `AGENTS.md` (BƯỚC 11) và `docs/STATE.md`.
- **Cài gói vào `working/venv-vieneu`**: `pip install pytest faster-whisper demucs`.

### File đổi
- `AGENTS.md`
- `docs/STATE.md`
- `docs/session_log.md`
- `scripts/audiobook/pronunciation.py`
- `scripts/audiobook/manage_voice.py`
- `scripts/audiobook/audiobook_long.py`
- `scripts/audiobook/asr_check.py` (mới)
- `scripts/audiobook/build_pronunciation.py` (mới)
- `tests/audiobook/test_text_pipeline.py` (mới)
- `working/profile/ban-co-nam-cho-ngoi-pronunciation.json` (không commit)

### Còn dở
- Chờ người dùng nghe mẫu `ref_denoise_on/off.mp3` & `output/samples/voice_candidates/` để quyết định có `set-active van_tinh_v2` hay không.
- Chờ người dùng duyệt đề xuất commit message.

### Git
- Chưa commit — chờ người dùng duyệt.

## 2026-12-06 — Nâng cấp VieNeu-TTS 3.4.0 → 3.8.6, `phoneme_dict`, A/B phát âm & chuẩn hoá giọng mẫu

### Đã làm
- **Nâng cấp `vieneu==3.8.6`** trong `working/venv-vieneu/` (backup freeze tại `working/tmp/venv-vieneu-freeze-before.txt`; cài không kèm extra `[cuda]` để giữ nguyên `torch 2.13.0+cu126` & `transformers 5.15.0`, tuân thủ `VIENEU_TRUST_REMOTE_CODE` — GHSA-v89x-433c-4w5r; clone repo tham chiếu vào `working/lora/VieNeu-TTS/`).
- **Cache theo phiên bản (`#198`)**: `manage_voice.py` thêm `get_vieneu_version()` gắn `_v<ver>` vào file cache `working/voices_cache/cached_<sha16>_dn<0|1>_v<ver>.json`; `audiobook_long.py` đưa `vieneu_version` vào `_audio_cache_signature()` để tự vô hiệu hoá cache 3.4.0 cũ (lỗi đệm frame codec).
- **`phoneme_dict` (PR #231)**: `pronunciation.py` hỗ trợ `{"phoneme": "..."}` trong `<slug>-pronunciation.json` và `--pronounce-json` (`load_phoneme_dict_json`, `load_phoneme_overrides`, `get_phonemes`), thêm CLI `--show-phonemes`; `audiobook_long.py` truyền `phoneme_dict` vào `infer`/`infer_batch` và `_audio_cache_signature`.
- **Ngưỡng giọng mẫu 3–8s (PR #232) & Logger**: `manage_voice.py` thêm `_trim_silence_for_validation` (`effective_duration` trong `analyze_reference`), đổi ngưỡng cảnh báo `validate_reference` thành `< 3.0s` và `> 8.0s`, cảnh báo `--duration` ngoài 3–8s trong `extract`; cấu hình `configure_vieneu_logging()` trong cả `manage_voice.py` và `audiobook_long.py`.
- **Sửa `asr_check.py --scan` lần 1**: Chuyển từ transcribe nguyên file + chia theo thời lượng ước tính sang `_transcribe_windowed()` (30s) + `_align_words_to_chunks()` (`SequenceMatcher`) + lọc ảo giác `_is_hallucination_segment()`. CER `--scan` trên `zuo-yi-ge-you-jing-jie-de-nu-zi` ch01–ch02 giảm từ 7.24% xuống 4.13% (hết báo sai chunk 7–8 ch01 từ 85.88%/92.45% → 0.00%).
- **A/B test `DEFAULT_PRONOUNCE` vs En–Vi tự động 3.8.6**: Tạo `scripts/audiobook/ab_pronounce.py` (20 câu / 40 mẫu MP3 vào `output/samples/ab_pronounce/` + `report.md`): B (`auto`) đạt CER TB **2.63%** vs A (`dict`) **6.73%** (5.85% vs respelled); chỉ nhóm `docx/xlsx` (B 23.64% vs A 0.00%) và `api` (B 8.47% vs A 1.69%) cần giữ dict/chuyển `phoneme_dict` — chưa tự ý xoá `DEFAULT_PRONOUNCE`.
- **Unit test**: `pytest tests/audiobook -q` đạt **50 passed**.
- **Gói đã cài vào `working/venv-vieneu/`**: `pip install -U "vieneu==3.8.6"`.

### File đổi
- `scripts/audiobook/manage_voice.py`
- `scripts/audiobook/audiobook_long.py`
- `scripts/audiobook/pronunciation.py`
- `scripts/audiobook/asr_check.py`
- `scripts/audiobook/ab_pronounce.py` (mới)
- `tests/audiobook/test_text_pipeline.py`

### Còn dở
- Chờ người dùng nghe `output/samples/ab_pronounce/` quyết định có rút gọn `DEFAULT_PRONOUNCE` không.
- Chờ người dùng xác nhận nguồn audio trước khi thực hiện LoRA fine-tune.

### Git
- Chưa commit — chờ người dùng duyệt.

## 2026-12-06 — Sửa nốt `asr_check.py --scan`, benchmark batch GPU 3.8.6 & chuẩn bị quét toàn bộ audiobook

### Đã làm
- **Sửa triệt để `--scan` mất đoạn & phát hiện lặp (`scripts/audiobook/asr_check.py`)**:
  - Chẩn đoán chi tiết `ch01.mp3` (`zuo-yi-ge-you-jing-jie-de-nu-zi`): ở cửa sổ `392..422s`, một segment ảo giác 0.18s ở biên `421.80..421.98s` kích hoạt chia đôi cửa sổ, khiến nửa sau `406..422s` bị Whisper bịa toàn bộ (`Hãy subscribe cho kênh Ghiền Mì Gõ...`) và xoá mất lời thật 409–421s đã giải mã đúng ở lượt đầu.
  - Tăng chồng lấn cửa sổ `overlap_s=4s` + tách hàm thuần `merge_window_words()` (ưu tiên tâm cửa sổ, cứu vùng biên bị bỏ sót, khử trùng lặp), sửa `_transcribe_windowed()` không bao giờ xoá lời hợp lệ khi giải cứu, siết `_is_hallucination_segment()` chỉ lọc câu bịa khi kèm xác suất kém / meme YouTube / biên ngắn.
  - Thêm `detect_phrase_repetition()` phát hiện lặp n-gram 3–6 từ (`>= 2` lần liên tiếp không có trong văn bản kỳ vọng → `reason="lặp cụm từ"`), phân biệt `asr_gap` (ASR bỏ sót vùng có năng lượng giọng nói — loại khỏi CER đọc thật) với lỗi đọc thật (`lặp` / `nuốt chữ` / `sai chữ`).
  - Test hồi quy `zuo-yi-ge-you-jing-jie-de-nu-zi` ch01–ch02: `ch01` CER TB đọc thật **2.26%** (đoạn 31 hết CER 100%, còn **6.31%**; đoạn 32 bắt đủ cả đầu câu lẫn vòng lặp 3× `lặp cụm từ; CER=0.155 > 0.15`), `ch02` CER TB **1.98%** (`0/39` lỗi), `asr_gap=0`.
- **Quét toàn bộ audiobook (`--scan-all`)**: Thêm `discover_audiobook_books()`, checkpoint skip chương đã quét (`_is_chapter_report_fresh`), và `write_all_books_summary_md()` xuất `working/qa_audio/_all_books.md` (KHÔNG `--fix`). Đã khởi chạy `--scan-all --gpu` chạy nền cho 11 sách phát hiện có MP3 (`has_audio=true` ưu tiên trước).
- **Benchmark batch GPU 3.8.6 (`zuo-yi-ge-you-jing-jie-de-nu-zi` ch02, 39 chunks, `--temperature 0.3 --top-k 10`, voice active `van_tinh`, lưu mẫu & JSON/MD tại `output/samples/bench/`)**:
  | Batch size | Thời lượng audio | TTS wall | Gen time | RTF | VRAM đỉnh | CER TB (ASR) | Nghi vấn | Lặp |
  |---:|---:|---:|---:|---:|---:|---:|---:|---:|
  | 8 | 526.95s | 21.97s | 20.10s | 0.0417 | 0.94 GB | 1.65% | 0/39 | 0 |
  | 16 | 538.26s | 18.05s | 16.12s | 0.0335 | 1.21 GB | 2.70% | 2/39 | 0 |
  | **32** | **534.77s** | **15.07s** | **13.23s** | **0.0282** | **1.43 GB** | **2.26%** | **1/39** | **0** |
  | 48 | 528.82s | 11.93s | 10.15s | 0.0226 | 2.03 GB | 1.56% | 0/39 | 0 |
  - Chọn **`--batch-size 32`** làm chuẩn mới (~4.3× nhanh hơn RTF 0.12 cũ, khớp giới hạn CUDA graph VieNeu 3.8.6, an toàn VRAM khi chạy kèm ASR). Cập nhật khớp giữa mặc định argparse `audiobook_long.py` và `AGENTS.md`.
- **Cập nhật tài liệu & kiểm thử**:
  - `docs/STATE.md`: bỏ ghi chú patch `_load_mono` cũ (đã xác minh `inference_v3_turbo.py` bản `3.8.6` dùng `soundfile` trước rồi mới fallback `torchaudio`), chỉnh lại dòng so sánh `7.10% → 1.90%` vì khác điều kiện đo, bổ sung trạng thái `3.8.6` / batch / A/B / `--scan` / LoRA.
  - `AGENTS.md`: cập nhật BƯỚC 11 lên `3.8.6`, `--batch-size 32`, `phoneme_dict`, `ab_pronounce.py`, `asr_check.py --scan-all`, `asr_gap`.
  - `tests/audiobook/test_text_pipeline.py`: thêm test cho `detect_phrase_repetition`, `merge_window_words`, `asr_gap` và `_all_books.md` (**54 passed**).

### File đổi
- `AGENTS.md`
- `docs/STATE.md`
- `docs/session_log.md`
- `scripts/audiobook/asr_check.py`
- `scripts/audiobook/audiobook_long.py`
- `tests/audiobook/test_text_pipeline.py`

### Còn dở
- **Mục 4 (LoRA fine-tune)**: Chờ người dùng xác nhận nguồn audio (`core/Ke_chuyen.mp3` hoặc file khác) trước khi tạo `working/venv-lora`, dựng dataset và train.
- **Mục 2 (`--scan-all`)**: Tiến trình quét nền toàn bộ 11 sách (533 MP3) ghi checkpoint vào `working/qa_audio/_all_books.md` (có thể chạy tiếp bất kỳ lúc nào bằng `--scan-all --gpu`).
- Chờ người dùng duyệt có rút gọn `DEFAULT_PRONOUNCE` theo kết quả A/B hay không và duyệt commit message.

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-07 — Sidecar `chXX.chunks.json`, tách `text_mismatch` / `alignment_collapse` & rà/chống lặp bản dịch

### Đã làm
- **Sidecar `chXX.chunks.json` (Mục A)**:
  - `scripts/audiobook/audiobook_long.py`: thêm cờ `--out-dir` (giữ an toàn progress book thật khi xuất thử nghiệm) và hàm `write_chapter_sidecar()` ghi `<out_dir>/chXX.chunks.json` (`vi_md_sha256`, `chapter`, `chapter_title`, `vieneu_version`, `voice`, `ref_sha256`, `chunks=[{chunk_id, text_after_prepare, start_s, end_s}]`), giữ nguyên `_audio_cache_signature()`.
  - `scripts/audiobook/asr_check.py`: thêm `load_chapter_sidecar()`, `_align_words_by_sidecar()` (gán từ ASR trực tiếp theo timestamp thật từ sidecar, bỏ qua căn chỉnh toàn cục) và `--audio-dir`.
  - Test E2E trên `zuo-yi-ge-you-jing-jie-de-nu-zi` `ch02` (`output/samples/sidecar_test/`): 36 chunks, `507.2s`, gen `18.0s`, RTF `0.04` → chạy `--scan --chapters 2 --audio-dir output/samples/sidecar_test --gpu --force-rescan` xác nhận `sidecar_used=True`, `CER TB=2.24%`, `asr_gap=0`, `alignment_collapse=0` (đã khôi phục QA `ch02.json` thật).
- **Tách `text_mismatch`, `mapped_to` & `alignment_collapse` (Mục B)**:
  - `asr_check.py`: phân loại `text_mismatch` (`len_ratio` ngoài `0.70–1.40`, `similarity < 0.60`, hoặc `empty_ratio > 0.20`), ghi `vi_md_newer_than_mp3`, dò `_find_best_matching_chapter()` (`mapped_to`), loại khỏi `CER đọc thật` và gợi ý tạo lại; phân loại `alignment_collapse` (`> 120s` hoặc `> 5×` dự kiến) để gán `cer=0.0` (giữ `raw_cer`) và tách riêng mốc thời gian cần nghe kiểm. Tối ưu `difflib.SequenceMatcher(..., autojunk=...)` cho chương dài.
  - Test hồi quy thực tế 5/5 chương: `rung-na-uy ch01` (`text_mismatch`, `len_r=69.554, sim=0.005`), `qie-yi-qing-shen-gong-bai-tou ch01` (`text_mismatch`, `len_r=0.033, sim=0.045, empty=89%`), `zuo-yi-ge-gang-gang-hao-de-nu-zi-2 ch01` (`text_mismatch`, `len_r=0.04, sim=0.019, empty=20%`), `zuo-yi-ge-you-jing-jie-de-nu-zi ch01` (`ok`, `CER TB=2.26%`, đoạn 32 `lặp cụm từ`), `dac-nhan-tam ch10` (`alignment_collapse`, `CER TB=5.34%`, đoạn 40 `08:21–24:31`, 970s vs 12.9s).
- **Chống lặp bản dịch & tìm nguyên nhân gốc `Đắc Nhân Tâm` (Mục C)**:
  - `scripts/output/merge_chunks.py`: nâng `validate_chunk_coverage()` (`duplicate_source_pairs`) và `merge_texts()` (`dedup_overlap=True` mặc định: bỏ chunk trùng `source_text`/`translated_text` >= 120 ký tự, cắt đoạn gối đầu `>= 2` dòng / `>= 120` ký tự).
  - Tạo `scripts/qa/find_duplicate_passages.py` rà toàn bộ `output/books/*/final/{vi,tamngu}.md` (`working/qa/duplicate_passages.md`) phát hiện **48 khối lặp (>= 300 ký tự)** trên 23 file: **`dac-nhan-tam/final/vi.md`** bị **38 khối / 38 chương** (273.525 ký tự, `sim=1.000` — thừa hưởng trực tiếp từ `working/extracted/dac-nhan-tam/raw.md` lúc extract EPUB, mỗi mục XHTML bị kẹp bản sao 1 dòng ở cuối nên gần như toàn bộ ~38 chương MP3 đọc lặp, gồm `ch10.mp3` dư ~16 phút); `zuo-yi-ge-you-feng-gu-de-nu-zi-wan-qing` (`vi.md`/`tamngu.md`: 4 khối mỗi file = mục lục đầu-cuối); `zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing` (`vi.md`/`tamngu.md`: 1 khối mỗi file = 333 ký tự cuối ch29). Xuất nháp dedup + diff vào `working/tmp/*_dedup.{md,diff}` (không ghi đè sách thật).
- **Ngưỡng tạo lại, bảng tổng quan & `--fix-metadata` (Mục D)**:
  - Báo cáo `chXX.json` lên `schema_version: 3` (`heavy_error_chunks` / `light_error_chunks`, `regen_recommended` chỉ bật khi `heavy >= 1` hoặc `avg_cer > 5%` hoặc `real_error >= 3`); cập nhật bảng `working/qa_audio/_all_books.md`; thêm `--fix-metadata [--yes]` phát hiện **9 sách** lệch `has_audio: False → True` (chạy thử với `n`, chưa sửa file).
  - **Hoàn tất `--scan-all --gpu` toàn bộ 11 sách** (`working/qa_audio/_all_books.md`): `dac-nhan-tam` 5.83% (`alignment_collapse`: 18, 37 chương), `zuo-yi-ge-you-feng-gu-de-nu-zi-wan-qing` 3.22% (25 chương), `you-duo-xiang-jiu-you-duo-xing-fu` 3.30% (31 chương), `zuo-yi-ge-you-jing-jie-de-nu-zi` 3.58% (17 chương), `zuo-yi-ge-you-feng-gu-de-nu-zi` 3.91% (`text_mismatch`: 79/81, 1 chương), `zuo-yi-ge-gang-gang-hao-de-nu-zi-3` 6.12% (`text_mismatch`: 59/60, 1 chương), 4 sách `-` (100% `text_mismatch`: `qie-yi-qing-shen-gong-bai-tou` 73/75, `rung-na-uy` 11/11, `wo-zai-hao-men-de-ri-ri-ye-ye` 3/3, `zuo-yi-ge-gang-gang-hao-de-nu-zi-2` 61/61); duy nhất `zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing` đạt 38.21% (`text_mismatch`: 24/50, `collapse`: 1) do 50/50 chương có `vi_md_newer_than_mp3=True` và bản dịch mới diễn đạt lại trên cùng nguyên tác nên `similarity` nằm ở `0.550–0.688`.
- **Tài liệu & Test**: Cập nhật `AGENTS.md` (thêm bước `find_duplicate_passages.py`, sidecar, `text_mismatch`/`alignment_collapse`, `--fix-metadata`), `docs/STATE.md`; `pytest tests/audiobook -q` đạt **59 passed**.

### File đổi
- `AGENTS.md`
- `docs/STATE.md`
- `docs/session_log.md`
- `scripts/audiobook/asr_check.py`
- `scripts/audiobook/audiobook_long.py`
- `scripts/output/merge_chunks.py`
- `scripts/qa/find_duplicate_passages.py` (mới)
- `tests/audiobook/test_text_pipeline.py`

### Còn dở
- Chờ người dùng quyết định: (1) ghi đè `dac-nhan-tam/final/vi.md` từ `working/tmp/dac-nhan-tam_vi_dedup.md` (và xử lý lặp nhỏ ở 2 cuốn Vãn Tình), (2) chạy `asr_check.py --fix-metadata --yes` cho 9 sách lệch `has_audio`, (3) tạo lại các chương audiobook lỗi nặng thật / sách `Đắc Nhân Tâm` (và `zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing` / các sách `text_mismatch` nếu muốn khớp `vi.md` mới + gắn sidecar), (4) chọn nguồn audio LoRA (`core/Ke_chuyen.mp3` vs file khác), (5) duyệt commit message (trừ `desktop/ViewModels/MainViewModel.cs`).

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-07 (tiếp) — Sửa triệt để cửa sổ ASR, xác nhận `scan_artifact`, tách `text_changed` & chặn lặp EPUB nguồn

### Đã làm
- **Mục A — Sửa lỗi rớt từ trong `_transcribe_windowed()` (`scripts/audiobook/asr_check.py`)**:
  - Xác định 2 nguyên nhân gốc ở cửa sổ `208..238s` (`ch05.mp3` `zuo-yi-ge-you-jing-jie-de-nu-zi`): (1) giải cứu chèn `alt_words` trực tiếp vào `win_words` đang dùng để kiểm tra `has_existing` làm từ vừa thêm tự chặn các từ lân cận `±0.25s`, (2) phần sau ảo giác `sub2` (`224.5..234s`) bị bỏ qua khi `sub1` có chữ.
  - Sửa `merge_window_words()` (khử trùng theo thời gian `±0.30s` qua `_dedup_adjacent_words_by_time`), tách `_append_missing_words()` (snapshot vùng đã có trước vòng lặp), thêm `_find_uncovered_speech_gaps()` cứu khoảng trống năng lượng `>= 3.0s`.
  - Test hồi quy GPU trên `zuo-yi-ge-you-jing-jie-de-nu-zi` `ch01, ch05, ch09`: `ch05` giảm CER TB **`10.65% → 2.42%`** (**0/0 nặng/nhẹ**, `asr_gap=0`; đoạn 17/18/19 từ CER 80–100% xuống `0.00%` / `4.89%` / `3.17%`), `ch01` **2.26%** (bắt lặp đoạn 32), `ch09` **2.61%** (bắt lặp đoạn 66 `'cô ta có việc còn'` ×3). Thêm test tổng hợp trong `tests/audiobook/test_text_pipeline.py`.
- **Mục B & C — Lượt xác nhận cục bộ & phân loại `text_changed`**:
  - Thêm `confirm_chunk_window()` (cắt MP3 `[prev_start-2s, next_end+2s]` bằng ffmpeg, chạy Whisper `vad_filter=False, condition_on_previous_text=False, word_timestamps=True` + căn chỉnh 3 đoạn cục bộ), `select_confirm_target_indices()` (bỏ qua đoạn rỗng sau vùng `alignment_collapse`), `confirm_records_in_chapter()`, `reclassify_chapter_report_from_json()`, `--no-confirm`, `--confirm-only`, `--confirm-all`, `--force-reconfirm`, `--dry-run`. Giữ `raw_cer`, phân biệt `confirmed=True` (`real_error`) vs `scan_artifact`.
  - Đo `similarity` 11 sách: sách không dịch lại có `sim >= 0.878`, còn `zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing` (`vi_md_newer_than_mp3=True`) nằm trọn trong `0.550–0.688`. Đặt ngưỡng `text_changed` ở `0.55 <= sim < 0.80` khi `vi.md` mới hơn MP3: loại khỏi `CER đọc thật`, vẫn giữ cảnh báo `lặp cụm từ` đã xác nhận.
- **Mục D — Chặn khối HTML lặp từ nguồn EPUB**:
  - `scripts/extract/epub_extract.py`: thêm `strip_duplicate_html_blocks()` (bỏ đoạn lặp/tự lặp/lồng nhau `>= 300` ký tự cùng mục hoặc 30K ký tự gần nhất, giữ phần mới trước/sau; tắt bằng `--keep-duplicates`), xuất `extract_warnings.json`.
  - `scripts/process/post_extract_qc.py` + `scripts/qa/find_duplicate_passages.py`: thêm cảnh báo `kiem_tra_khoi_lap` (`>= 300` ký tự) và guard `sys.stdout.reconfigure`.
  - Thử nghiệm không ghi đè gốc vào `working/tmp/`: `Đắc Nhân Tâm` giảm **`582.128 → 298.175` ký tự** (**64 khối** bỏ/cắt); kiểm tra đủ **9/9 EPUB** trong `input/`: chỉ `Đắc Nhân Tâm` bị lặp, **8/9 EPUB** còn lại có `0` khối bị cắt.
- **Mục E — `--confirm-all --gpu` trên JSON hiện có & kiểm chứng 10+10 (`working/qa_audio/_all_books.md`)**:
  - Chạy `--confirm-all --gpu` hoàn tất trong **1362.3s** (bỏ qua 4 sách 100% `text_mismatch`). Toàn bộ 6 sách có chương hợp lệ đều đạt `CER đọc thật` **≤ 6.12%** (0 sách >10%):
    | Slug | Nặng trước → sau | `scan_artifact` | Hạ nhẹ | Chương tạo lại | CER đọc thật |
    |---|---:|---:|---:|---:|---:|
    | `dac-nhan-tam` | 95 → **56** | 32 | 8 | 37 → **33** | 5.83% → **4.87%** |
    | `zuo-yi-ge-you-feng-gu-de-nu-zi-wan-qing` | 35 → **19** | 13 | 4 | 25 → **16** | 3.22% → **2.81%** |
    | `you-duo-xiang-jiu-you-duo-xing-fu` | 45 → **26** | 20 | 0 | 31 → **21** | 3.30% → **2.54%** |
    | `zuo-yi-ge-you-jing-jie-de-nu-zi` | 36 → **17** | 21 | 0 | 16 → **8** | 3.58% → **2.60%** |
    | `zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing` | 150 → **11** | 0 | 2 | 26 → **10** | 38.21% → **-** (`45 text_changed`) |
    | `zuo-yi-ge-gang-gang-hao-de-nu-zi-3` | 0 → **0** | 0 | 0 | 1 → **0** | **6.12%** |
    | `zuo-yi-ge-you-feng-gu-de-nu-zi` | 1 → **1** | 0 | 0 | 1 → **1** | 3.91% → **4.01%** |
  - Kiểm chứng ngẫu nhiên ±10s Whisper (`working/tmp/spot_check_20.json`): **`confirmed=True` 10/10 đúng (100%)** (8 lặp cụm từ thật + 2 thiếu đoạn tại audio `dac-nhan-tam ch16#46, ch17#74`); **`scan_artifact` 9/10 đúng (90%)**, 1 ca âm tính giả (`dac-nhan-tam ch37#42`: lặp thật `"những cơn thịnh nộ đó"`, Whisper lượt xác nhận chèn 1 từ `"đó"` ở giữa nên khớp liền kề bỏ sót). Tổng **19/20 (95.0%)**.
- **Mục F — Sửa cấu hình test & tổng hợp legacy tests**:
  - `tests/conftest.py`: cấu hình `sys.path` cho `scripts/*` (không thêm `scripts/translate` để tránh `translate.py` che package `translate`) và sửa đường dẫn `scripts/output/make_epub.py`.
  - Tạo `tests/test_epub_extract_dedup.py` (2 test mới pass), cập nhật `AGENTS.md` và `docs/STATE.md`.
  - Kết quả kiểm thử: `tests/audiobook` đạt **61 passed**; `tests --ignore=tests/audiobook` đạt **95 passed, 8 failed** (8 test lỗi thời gồm 6 test `TestChapterHeadings` trong `test_merge_chunks.py` do `merge_texts()` đã bỏ tự chèn `## <chapter>`, 1 test `test_chapter_separated` trong `test_chunk_text.py` do min_chars=100, 1 test `test_manifest_groups_by_chapter_and_resumes` trong `test_batch_manifest.py` do `verify_manifest()` kiểm tra file `progress/chunk_*.json` trên đĩa).

### File đổi
- `AGENTS.md`
- `docs/STATE.md`
- `docs/session_log.md`
- `scripts/audiobook/asr_check.py`
- `scripts/extract/epub_extract.py`
- `scripts/process/post_extract_qc.py`
- `scripts/qa/find_duplicate_passages.py`
- `tests/conftest.py`
- `tests/audiobook/test_text_pipeline.py`
- `tests/test_epub_extract_dedup.py` (mới)

### Còn dở
- Chờ người dùng quyết định: (1) ghi đè `dac-nhan-tam/final/vi.md` từ `working/tmp/dac-nhan-tam_vi_dedup.md` (hoặc re-extract sạch + xử lý lặp nhỏ ở 2 cuốn Vãn Tình), (2) chạy `asr_check.py --fix-metadata --yes` cho 9 sách lệch `has_audio`, (3) tạo lại các chương lỗi nặng xác nhận / `dac-nhan-tam`, (4) chọn nguồn audio LoRA (`core/Ke_chuyen.mp3` vs file khác), (5) cập nhật hay bỏ 8 test legacy lỗi thời và duyệt commit message (trừ `desktop/ViewModels/MainViewModel.cs`).

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-07 (tiếp 2) — Sửa lỗi chặn lặp EPUB làm mất câu & chặn `make_epub.py` ghi đè file đầu vào

### Đã làm
- **Khôi phục file mẫu & sửa `scripts/output/make_epub.py` (Mục C)**:
  - Chạy `git checkout -- tests/test_epub_data/test_input.md` khôi phục nguyên bản file mẫu test.
  - Sửa `make_epub.py`: tách `clean_markdown_for_epub()` xử lý hoàn toàn trong bộ nhớ, ghi ra file tạm cạnh input rồi truyền cho `pandoc` (không bao giờ ghi đè file đầu vào, thêm `--output` tuỳ chọn); chỉ gỡ đúng cặp `<div class="tri-block">...</div>` nếu bên trong chứa heading Markdown cản trở TOC thay vì `.replace('</div>', '')` xoá mất thẻ đóng của `bi-block`.
  - Cập nhật `tests/conftest.py` (fixture `epub_test_output` chép `test_epub_data` sang thư mục tạm rồi mới chạy `make_epub.py`) và thêm 2 test trong `tests/test_make_epub.py` (cân bằng `<div`/`</div>` và SHA-256 đầu vào không đổi).
- **Sửa triệt để `strip_duplicate_html_blocks()` trong `scripts/extract/epub_extract.py` (Mục A)**:
  - **Nguyên nhân mất 7 câu thật trước đây**: Các thẻ gộp khổng lồ cuối mỗi chương của `Đắc Nhân Tâm` (`Section0002` `20.138` ký tự, `Section0037` `4.150` ký tự) chứa `~97.6%–98.5%` nội dung cũ + các câu tổng kết mới ở đầu/cuối thẻ → vượt ngưỡng `sim >= 0.95` của `_is_duplicate_against_history()` nên bị `tag.decompose()` xoá trọn cả thẻ.
  - **Sửa thuật toán mức câu + chốt an toàn bắt buộc**: Tách câu/tiểu đoạn theo `[.!?…]` và `:(?=\s+|$)`, chỉ cắt dải các câu đã xuất hiện trước đó có tổng độ dài `>= 300` ký tự (kể cả hai dải cạnh nhau quanh câu mới chêm ở giữa), giữ nguyên 100% lần xuất hiện đầu tiên và mọi câu mới ở đầu/giữa/cuối khối. Thêm `verify_no_missing_sentences()` làm chốt an toàn ở cấp tài liệu (HTML + sau `markdownify`) lẫn cấp toàn sách: thiếu bất kỳ câu `>= 20` ký tự chuẩn hoá nào so với đầu vào (trừ câu đã có trong chương trước) thì rollback giữ nguyên bản gốc và ghi `"dedup_rolled_back": true` vào `extract_warnings.json`. Thêm cờ `--dedup-report-only`.
- **Test mới & tích hợp EPUB thật (Mục B)**:
  - Mở rộng `tests/test_epub_extract_dedup.py` (dùng `pytest.importorskip`, chạy qua `.venv\Scripts\python.exe`): tái hiện lỗi khối gộp có câu mới ở cuối & đầu, câu mới ở giữa, hai đoạn dài giống nhau một phần (`< 0.95`), mô phỏng chốt an toàn rollback, `--dedup-report-only`, và kiểm chứng EPUB thật `Đắc Nhân Tâm - Dale Carnegie.epub` (`0` câu mất so với `--keep-duplicates` và `working/extracted/dac-nhan-tam/raw.md`, `0` khối lặp không gối đầu `>= 300`, cả 7 câu tổng kết mẫu đều có đúng 1 lần).
- **Kiểm tra lại toàn bộ 9 EPUB trong `input/` ra `working/tmp/reextract_check/` (Mục D)**:
  | EPUB trong `input/` | Slug | Khối cắt | Rollback | Thiếu vs gốc EPUB | Thiếu vs `extracted` | Lặp sót |
  |---|---|---:|:---:|---:|---:|---:|
  | `Đắc Nhân Tâm - Dale Carnegie.epub` | `dac-nhan-tam` | 63 | False | **0** | **0** | 0 |
  | `且以情深共白头...epub` | `qie-yi-qing-shen-gong-bai-tou` | 0 | False | **0** | **0** | 0 |
  | `做一个刚刚好的女子  不攀附, 不将就 (晚情).epub` | `zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing` | 0 | False | **0** | **0** | 0 |
  | `不畏将来 不念过去 (十二 [十二])...epub` | `不畏将来 不念过去...` | 0 | False | **0** | **0** | 0 |
  | `你所谓的稳定，不过是在浪费生命 (李尚龙)...epub` | `你所谓的稳定...` | 0 | False | **0** | **0** | 0 |
  | `Ban Co Nam Cho Ngoi - Nguyen Nhat Anh.epub` | `ban-co-nam-cho-ngoi-nguyen-nhat-anh` | 0 | False | **0** | *(chưa extract)* | 0 |
  | `做一个有境界的女子...epub` *(EPUB scan ảnh)* | `zuo-yi-ge-you-jing-jie-de-nu-zi` | 0 | False | **0** | *(275 câu từ OCR)* | 0 |
  | `有多想要，就有多幸福...epub` *(EPUB scan ảnh)* | `you-duo-xiang-jiu-you-duo-xing-fu` | 0 | False | **0** | *(3.403 câu từ OCR)* | 0 |
  | `我在豪门的日日夜夜 (晚情).epub` *(EPUB scan ảnh)* | `wo-zai-hao-men-de-ri-ri-ye-ye` | 0 | False | **0** | **0** | 0 |
  - Đối chiếu `working/tmp/dac-nhan-tam_reextract/raw.md` (`301.144` ký tự, `39` mục, `1.497` đoạn) vs `working/tmp/dac-nhan-tam_vi_dedup.md` (`295.741` ký tự, `38` mục, `1.446` đoạn): **`0` câu bị thiếu trong `reextract/raw.md` so với `vi_dedup.md`** (chênh lệch duy nhất là metadata/heading `## [N] OEBPS/...`).
  - Thử `--dedup-report-only` trên `Đắc Nhân Tâm` → `working/tmp/dac-nhan-tam_report_only/raw.md` giữ nguyên `582.234` ký tự và ghi đủ 63 cảnh báo.

### File đổi
- `AGENTS.md`
- `docs/STATE.md`
- `docs/session_log.md`
- `scripts/extract/epub_extract.py`
- `scripts/output/make_epub.py`
- `tests/conftest.py`
- `tests/test_epub_extract_dedup.py`
- `tests/test_make_epub.py`
- `tests/test_epub_data/test_input.md` (đã khôi phục nguyên bản git)

### Còn dở
- Chờ người dùng quyết định: (1) ghi đè `dac-nhan-tam/final/vi.md` từ `working/tmp/dac-nhan-tam_vi_dedup.md` (hoặc dùng `raw.md` mới + xử lý lặp nhỏ ở 2 cuốn Vãn Tình), (2) chạy `asr_check.py --fix-metadata --yes` cho 9 sách lệch `has_audio`, (3) tạo lại các chương lỗi nặng đã xác nhận / `dac-nhan-tam`, (4) chọn nguồn audio LoRA (`core/Ke_chuyen.mp3` vs file khác), (5) cập nhật hay bỏ 8 test cũ lỗi thời và duyệt commit message (trừ `desktop/ViewModels/MainViewModel.cs`).

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-07 (tiếp 3) — Dọn workspace vào lưu trữ, sửa phòng ngừa path lạc & đồng bộ 8 test cũ

### Đã làm
- **Bước 0–E — Kiểm kê & lưu trữ an toàn (`scripts/tidy_workspace.py`)**:
  - Xây dựng `scripts/tidy_workspace.py` hỗ trợ `--plan`, `--apply [--yes]`, `--restore <manifest> [--only ...]`, quét tham chiếu trước trong `scripts/`, `tests/`, `.commandcode/`, `.opencode/`, `desktop/`, `AGENTS.md`.
  - Sau khi người dùng duyệt `--plan`, chạy `--apply --yes` chuyển **88 mục (`1.308` files, `194,19 MB`)** vào `working/_archive/2026-12-07/` và ghi `working/_archive/2026-12-07/MANIFEST.md`; xoá `11` thư mục rỗng và `14` cache (`__pycache__`/`.pytest_cache`, `1,48 MB`); kiểm chứng `--restore ... --only working/_check_num.txt` hoạt động (rồi đưa lại vào lưu trữ).
  - **Nhóm A/B/C/D thực tế**:
    - `working/` cấp gốc: dọn các script nháp, text lẻ, EPUB thử, log/pid, glossary prompt cũ (6 cuốn đã xong), `glossary_backup_20260813_150604/`, thư mục tạm cũ (`_dich_mineru`, `_tmp`, `ocr_tmp`, `test_merge`, `tmp_azw3`, `tmp_translate`) + 6 thư mục rỗng; giữ lại `working/_ocr_imgs/` (`687,87 MB`) và `working/tmp_epub/` (`55,01 MB`) do có tham chiếu trong `dich.md`.
    - `working/tmp/`: giữ nguyên 12 mục được bảo vệ + `voice_candidates/` (có tham chiếu trong `manage_voice.py`), chuyển 35 mục rác/cũ (`115,88 MB`) + 1 thư mục rỗng.
    - `working/progress_audio/`: chuyển `long-test.json`, `*.bak`, và `有多想要，就有多幸福 (晚情著).json` (cũ hơn bản slug); giữ nguyên báo cáo 2 file CN khác/chưa có slug (`做一个刚刚好的女子  不攀附, 不将就 (晚情).json` mới hơn bản slug `08-22`, `我在豪门的日日夜夜 (晚情).json` chưa có bản slug).
    - Thư mục lạc chỗ: xoá `scripts/core/voices/` (`scripts/core/`), `scripts/output/output/`, `output/preview/`; chuyển file trong `scripts/process/working/` (`27,0 KB`) và bản output cũ `output/you-duo-xiang-yao-jiu-you-duo-xing-fu-wan-qing/` (`2,29 MB`, ngày `08-14` cũ hơn `08-31`) vào lưu trữ rồi xoá thư mục rỗng.
  - **Bảng trước/sau**:
    | Thư mục (trừ venv) | Trước dọn | Sau dọn | Chênh lệch |
    |---|---:|---:|---:|
    | `working/` *(không tính `_archive/`)* | 6.609 files (1.817,08 MB) | 5.304 files (1.625,18 MB) | -1.305 files (-191,90 MB) |
    | `working/tmp/` | 519 files (430,14 MB) | 56 files (314,26 MB) | -463 files (-115,88 MB) |
    | `working/_archive/` | 0 files (0,00 MB) | 1.308 files (194,19 MB) | +1.308 files (+194,19 MB) |
- **Phòng ngừa path lạc & `.gitignore` (Mục D & E)**:
  - Bổ sung `resolve_project_path()` trong `scripts/common/_common.py` và áp dụng cho đường dẫn đầu ra CLI trong `generate_glossary.py`, `merge_chunks.py`, `epub_extract.py`, `make_epub.py`. Sửa lỗi nhỏ `%` chưa thoát trong help text `--confirm-all` của `scripts/audiobook/asr_check.py`.
  - Cập nhật `.gitignore`: thêm `working/_archive/`, `scripts/**/working/`, `scripts/**/output/`, `scripts/core/`; gom các rule con trùng của `working/`.
- **Tài liệu & 8 test cũ (Mục F)**:
  - Cập nhật `README.md` (cấu trúc thư mục, pipeline chống lặp, VieNeu 3.8.6 + ASR QA) và `AGENTS.md` (quy ước `working/tmp/`, `tidy_workspace.py --plan`, `working/_archive/`).
  - Sửa cả 8 test cũ theo hành vi hiện tại đã xác nhận: `test_batch_manifest.py::test_manifest_groups_by_chapter_and_resumes` (ghi file `chunk_001.json` trên đĩa đúng kiểm tra `verify_manifest()`), `test_chunk_text.py::TestHeadings::test_chapter_separated` (đoạn thân đủ `>= min_chars` để tách heading), và 6 test `TestChapterHeadings` trong `test_merge_chunks.py` (kiểm `page-break-before` theo chapter mà không tự chèn `## <chapter>` trùng lặp).
- **Kiểm tra sau dọn (Mục G)**:
  - `.venv\Scripts\python.exe -m pytest tests -q --ignore=tests/audiobook` → **110 passed, 0 failed**.
  - `working\venv-vieneu\Scripts\python.exe -m pytest tests\audiobook -q` → **61 passed**.
  - `run_pipeline.py --help`, `audiobook_long.py --help`, `asr_check.py --help`, `manage_input.py`, `verify_memory.py` → đều pass sạch.

### File đổi
- `.gitignore`
- `AGENTS.md`
- `README.md`
- `docs/STATE.md`
- `docs/session_log.md`
- `scripts/audiobook/asr_check.py` (sửa `100%%` trong help `--confirm-all`)
- `scripts/common/_common.py`
- `scripts/extract/epub_extract.py`
- `scripts/output/make_epub.py`
- `scripts/output/merge_chunks.py`
- `scripts/process/generate_glossary.py`
- `scripts/tidy_workspace.py` (mới)
- `tests/test_batch_manifest.py`
- `tests/test_chunk_text.py`
- `tests/test_merge_chunks.py`

### Còn dở
- Chờ người dùng quyết định: (1) giữ hay dọn luôn `working/_ocr_imgs/` (`687,87 MB`), `working/tmp_epub/` (`55,01 MB`), `working/tmp/voice_candidates/` (`4,04 MB`); (2) xử lý 2 file CN trong `working/progress_audio/` (`做一个刚刚好的女子...json` mới hơn slug `08-22`, `我在豪门的日日夜夜 (晚情).json` chưa có slug) và 3 script tiện ích cũ (`bench_batch.py`, `check_all_epubs.py`, `spot_check_confirm.py` trong `_archive`); (3) thời hạn xoá hẳn `working/_archive/2026-12-07/` sau vài tuần; (4) các đầu việc sản phẩm còn chờ từ phiên trước (`dac-nhan-tam/final/vi.md`, `--fix-metadata --yes`, tạo lại chương lỗi xác nhận, nguồn LoRA) và duyệt commit message (trừ `desktop/ViewModels/MainViewModel.cs`).

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-08 — Sửa lỗi và nâng cấp giao diện desktop WPF khớp pipeline mới

### Đã làm
- **Nhóm A (Lỗi cao)**:
  - **A1**: Tách logic phân tích stdout `audiobook_long.py` ra `desktop/Services/AudioLogParser.cs` (dùng `TrimStart()` + `[GeneratedRegex]`, bắt đủ `📑 Chapter XX:`, `[X/Y]`, `[batch X/Y]`, `🔎 [ASR] chunk X/Y`, `RTF: ...`, `Chapters: X/Y`, `Found N chapters` và định dạng cũ). Tạo project test xUnit `desktop.Tests/TranslateBook.Tests.csproj` (10 test cases trong `AudioLogParserTests.cs`).
  - **A2**: Tạo `desktop/Services/BookProgressScanner.cs` cache theo từng file `(LastWriteTimeUtc, Length, IsTranslated)` thay cho `Directory.GetLastWriteTimeUtc` (vốn không đổi trên NTFS khi ghi đè file skeleton tại chỗ). Thêm test `BookProgressScannerTests.cs` xác nhận đếm tăng khi ghi đè 1 file và `0` lần parse lại khi không đổi.
  - **A3**: Loại bỏ 100% `async void` trong `desktop/` (`LoadBooksAsync` + `LoadBooksSafe`, `RefreshBookProgressAsync` có guard chống chồng chéo, `EpubPreviewWindow`, `MdPreviewWindow` chuyển toàn bộ sang `async Task` bọc `try/catch`). Nâng cấp `desktop/App.xaml.cs`: bắt `DispatcherUnhandledException` (ghi version + timestamp, rate-limit tối đa 1 lần/5s, chống re-entrant, hỏi mở `crash.log`) và `TaskScheduler.UnobservedTaskException`.
  - **A4 & A5**: Thống nhất `BatchSize = 32` (`MainViewModel`, `PythonPipelineService`, `AudioPage.xaml`, `ResetAudioConfig`); thêm cấu hình `--asr-check`, `--asr-cer-max`, `--asr-retries`, `--ref-denoise`, tự phát hiện `--model-dir` qua `audiobook_long.py --help` (hiện đang ẩn + ghi chú chưa hỗ trợ), `--out-dir` trong `Expander` Nâng cao; lưu/đọc `AudioSettings` trong `Models/ApiConfig.cs` + `ConfigService`. Thay chuỗi cứng `"van_tinh"` bằng đọc động từ `core/voices/active.json`, sidecar `chXX.chunks.json` và `working/progress_audio/<slug>.json`; cập nhật khi bấm `Đặt chính`.
- **Nhóm B (Lỗi trung bình)**:
  - **B1**: Chuyển log stdout/stderr từ `Dispatcher.Invoke` từng dòng sang `ConcurrentQueue` + `DispatcherTimer` 100ms + `LogBatchAdded` + `RichTextBox.BeginChange/EndChange`. Benchmark 20.000 dòng (`ServiceAndQaTests.Benchmark_Log20000Lines`): `17.297,8 ms` → `3,2 ms` enqueue + `3.543,2 ms` flush UI.
  - **B2**: Thêm helper `LogSwallowed`, xử lý toàn bộ 41 chỗ `catch { }` rỗng trong `MainViewModel.cs` (0 chỗ còn im lặng hoàn toàn).
  - **B3 & B4**: Chuyển `PythonPipelineService` sang `ProcessStartInfo.ArgumentList` (đánh dấu `[Obsolete]` cho overload `string args`), thêm `SemaphoreSlim` chống chạy đồng thời và `SafeKillAndWait` (`Kill(true)` + xử lý `ObjectDisposedException`/`InvalidOperationException`).
  - **B5**: `ConfigService` thêm ghi nguyên tử (file tạm + `File.Move`), hỗ trợ đọc/mã hóa DPAPI (`dpapi:`) tương thích ngược plaintext. Phát hiện `scripts/audiobook/suggest_music.py` đọc trực tiếp `ApiKey` plaintext từ `~/.translate_book/config.json` nên giữ ghi plaintext mặc định (chờ quyết định người dùng để tránh gãy `--music-auto`). `ApiTranslationService` xóa `?key=` khỏi URL Gemini (dùng header `x-goog-api-key`) và che key trong thông báo lỗi (`SanitizeSecret`).
  - **B6 & B7**: `ProjectHelper.FindProjectRoot()` tìm `AGENTS.md` + `scripts/` và hỗ trợ `TRANSLATE_BOOK_ROOT`; đổi tên nút dịch bù/tạo bù (`Dịch bù chunk thiếu`, `Tạo bù chương thiếu`).
- **Nhóm C (Nâng cấp mới)**:
  - **C1**: Tạo `Views/QualityPage.xaml(.cs)`, `Services/QaReportService.cs`, `ViewModels/MainViewModel.Quality.cs`, đăng ký tab `Chất lượng` trong `MainWindow.xaml`. Đọc dữ liệu thực tế `working/qa_audio/` (11 sách) + `working/qa/duplicate_passages.md`, phát MP3 tại mốc giây tệ nhất, tạo lại chương (`--chapter N --force`), chạy `--scan --gpu`, `--confirm-only --gpu`, `find_duplicate_passages.py`.
  - **C2**: Tạo `Services/BookWarningService.cs` (cache theo mtime) và gắn chip cảnh báo trên thẻ `BooksPage` / `AudioPage` (`Văn bản mới hơn audio`, `Có đoạn lặp`, `Metadata lệch` + nút Sửa dùng `--fix-metadata` xác nhận 2 bước).
  - **C3**: Cải thiện Console: lọc mức log (`Tất cả`/`Info`/`Cảnh báo`/`Lỗi`), nút `Chép lỗi`, nút `Lưu log` (giữ 20 file tại `%LOCALAPPDATA%\TranslateBook\logs\`), tạm dừng tự cuộn khi cuộn lên + nút `Xuống cuối`.
- **Kiểm tra & tài liệu (Nhóm D)**:
  - `dotnet build` Debug & Release: **0 Warning, 0 Error**.
  - `dotnet test desktop.Tests/TranslateBook.Tests.csproj`: **19 passed, 0 failed**.
  - Python tests: `pytest tests --ignore=tests/audiobook` (**110 passed**), `pytest tests/audiobook` (**61 passed**).
  - Thử chạy `TranslateBook.exe`: tiến trình chạy ổn định (`MainWindowHandle` hợp lệ, `crash.log` không tăng byte); không chụp được ảnh màn hình do `CopyFromScreen` lỗi handle GDI trong session nền.
  - Cập nhật `AGENTS.md`, `docs/STATE.md`, `docs/session_log.md`.

### File đổi
- `AGENTS.md`
- `docs/STATE.md`
- `docs/session_log.md`
- `desktop/App.xaml` & `desktop/App.xaml.cs`
- `desktop/Converters/BoolToEmojiConverter.cs`
- `desktop/Models/ApiConfig.cs` & `desktop/Models/BookStatus.cs`
- `desktop/Services/ApiTranslationService.cs`, `ConfigService.cs`, `ProjectHelper.cs`, `PythonPipelineService.cs`
- `desktop/Services/AudioLogParser.cs`, `BookProgressScanner.cs`, `BookWarningService.cs`, `QaReportService.cs` (mới)
- `desktop/ViewModels/MainViewModel.cs` & `desktop/ViewModels/MainViewModel.Quality.cs` (mới)
- `desktop/Views/AudioPage.xaml(.cs)`, `BooksPage.xaml(.cs)`, `MainWindow.xaml(.cs)`, `EpubPreviewWindow.xaml.cs`, `MdPreviewWindow.xaml.cs`
- `desktop/Views/QualityPage.xaml(.cs)` (mới)
- `desktop.Tests/` (mới: `.gitignore`, `TranslateBook.Tests.csproj`, `AudioLogParserTests.cs`, `BookProgressScannerTests.cs`, `ServiceAndQaTests.cs`)

### Còn dở
- Chờ người dùng quyết định: (1) có muốn tách tiếp `MainViewModel.cs` thành các partial class (`.Books.cs`, `.Audio.cs`, `.Api.cs`) hay giữ nguyên cấu trúc hiện tại; (2) phương án mã hoá DPAPI cho `ApiKey` trong `config.json` vs `scripts/audiobook/suggest_music.py`; (3) duyệt commit message theo chủ đề (không tự commit/push).

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-08 (lần 2) — Sửa 10 lỗi giao diện WPF & kiểm chứng trực quan 1400x900 / 1000x650

### Đã làm
- **Nhóm A (Nặng — bố cục & responsive)**:
  - **A1 (Cửa sổ 1000px & Console)**: Đặt `MinWidth="960" MinHeight="600"` trên `MainWindow.xaml`, `MinWidth="540"` cho cột nội dung, `OpenPaneLength="195"`. Bổ sung `ApplyResponsiveLogPanel` trong `MainWindow.xaml.cs` tự thu gọn Console về `36px` khi `ActualWidth < 1160` (tôn trọng lựa chọn tự mở của người dùng và tự khôi phục khi kéo rộng lại `>= 1160`).
  - **A2 (`QualityPage.xaml` & `MainViewModel.Quality.cs`)**: Đổi header `DockPanel` → `Grid` để `"Kiểm lặp toàn kho"` không đè lên phụ đề; dùng `GridSplitter` + tỷ lệ `0.9*`/`1.3*` cho 2 `DataGrid` + thanh cuộn ngang; tạo `QaStatusMapper.ToVietnamese` + `QaChapterReport.StatusDisplay` ánh xạ `ok`/`text_mismatch`/`text_changed`/`alignment_collapse`/... sang tiếng Việt; thêm `EllipsisCellStyle` (`TextTrimming="CharacterEllipsis"` + `ToolTip`); thay `HeaderStyle` (từng làm 4 cột bị nền trắng) bằng `<DataGridTextColumn.Header><TextBlock .../></DataGridTextColumn.Header>`; rút gọn `DuplicateSummaryText` thành 1 dòng + `Expander` `"Xem chi tiết khối lặp"` cho `DuplicateDetailsText`.
  - **A3 (`AudioPage.xaml`)**: Nới rộng 6 `NumberBox` (`125–145px`) + gán `MaxDecimalPlaces` (`1` cho Temperature, `2` cho MusicVolume & AsrCerMax, `0` cho TopK/BatchSize/AsrRetries); đổi header sang `Grid` + `WrapPanel` chống cắt chữ ở `1000px`.
- **Nhóm B (Vừa — lọc dữ liệu & thẻ sách)**:
  - **B4 (`UiFormatters.cs` & `MainViewModel.cs`)**: Thêm `BookDisplayHelper.IsInputTabCategory` chỉ nhận `"chua-lam"`, lọc đúng `InputBooks` (`0` sách thay vì lẫn `da-audio`/`da-dich`), chuẩn hoá `TranslatedBooksCount`/`AudioBooksCount`, thêm guard `_loadBooksSemaphore` + `IsLoadingBooks`/`HasLoadedBooksOnce` chống nạp trùng trong `BooksPage.Page_Loaded`.
  - **B5 (`BooksPage.xaml`)**: Chuyển hàng chip thống kê sang `WrapPanel`; sửa ngược `DataTrigger` `CoverPath` để hiện avatar chữ cái đầu khi thiếu bìa; thống nhất card Output `Width="254" Height="304"` dùng `Grid` 3 hàng (hiển thị 3 cột ở `1400px`, 2 cột ở `1000px`, thanh progress và nút bấm thẳng hàng).
  - **B6 (`UiFormatters.cs` & `BookStatus.cs`)**: Dùng `BookDisplayHelper.FormatChunksDisplay`/`FormatEpubDisplay`/`FormatAudioDisplay` hiển thị `"—"` thay `"0"`/`"✗"` khi sách đã hoàn thành dọn chunk hoặc không có EPUB/Audio; dùng `_progressScanner.CountTranslatedChunks` trong `GetBookStatus`.
  - **B7 (`QualityPage.xaml`)**: Xác nhận trên đĩa `Rung Na-uy` có 11 `ch*.json` trên 26 `ch*.mp3` (`11/26` chính xác); đổi tiêu đề cột thành `"Đã quét / MP3"` kèm tooltip giải thích.
- **Nhóm C (Nhẹ — Console, ô nhập, API, Preview)**:
  - **C8 (`MainWindow.xaml(.cs)`)**: Rút gọn tiêu đề `"Realtime Console"` → `"Console"`; gọi `FlushPendingLogs()` + `ReplayLogHistory()` **trước** `LogBatchAdded += ...` để hết lặp dòng khởi động; bỏ `timeRun` trong `AppendLogEntryToDocument` để hết double timestamp.
  - **C9 (`AudioPage.xaml`)**: Đổi `VoicePreviewText` `Height="28"` → `MinHeight="36" Padding="10,6"` hết cắt chân chữ tiếng Việt.
  - **C10 (`ApiPage.xaml(.cs)`)**: Gỡ `ApiKeyPlainBox` và nút mắt kính custom (trùng `RevealButtonEnabled="True"` sẵn có trên `PasswordBox`); bỏ cụm `"đang được mã hóa bảo mật"` khỏi `KeyStatusText`. Ngoài ra đổi toolbar `EpubPreviewWindow.xaml` & `MdPreviewWindow.xaml` sang `WrapPanel`.
- **Kiểm chứng**:
  - `dotnet build desktop/TranslateBook.csproj -c Release`: **0 Error, 0 Warning**.
  - `dotnet test desktop.Tests/TranslateBook.Tests.csproj`: **42 passed, 0 failed** (gồm thêm unit test cho `QaStatusMapper`, `IsInputTabCategory`, `FormatChunksDisplay`/`EpubDisplay`/`AudioDisplay`).
  - Khởi chạy `TranslateBook.exe` thật (xác minh log khởi động 1 timestamp, không trùng dòng, `0 input, 13 output`) và dùng WPF `RenderTargetBitmap` chụp trực quan 11 ảnh ở `1400x900` & `1000x650`, phát hiện & sửa nốt lỗi nền trắng 4 header cột `QualityPage` + căn chỉnh `Width="254"` 3 cột tab Output rồi dọn sạch `working/tmp/ui_verify/`.

### File đổi
- `desktop/App.xaml`
- `desktop/Converters/BoolToEmojiConverter.cs`
- `desktop/Models/BookStatus.cs`
- `desktop/Services/QaReportService.cs`
- `desktop/Services/UiFormatters.cs` (mới)
- `desktop/ViewModels/MainViewModel.cs` & `desktop/ViewModels/MainViewModel.Quality.cs`
- `desktop/Views/ApiPage.xaml` & `desktop/Views/ApiPage.xaml.cs`
- `desktop/Views/AudioPage.xaml`
- `desktop/Views/BooksPage.xaml` & `desktop/Views/BooksPage.xaml.cs`
- `desktop/Views/EpubPreviewWindow.xaml` & `desktop/Views/MdPreviewWindow.xaml`
- `desktop/Views/MainWindow.xaml` & `desktop/Views/MainWindow.xaml.cs`
- `desktop/Views/QualityPage.xaml`
- `desktop.Tests/ServiceAndQaTests.cs`
- `docs/STATE.md` & `docs/session_log.md`

### Còn dở
- Chờ người dùng quyết định: tách `MainViewModel.cs` thành partial class, phương án mã hoá DPAPI cho `ApiKey` trong `config.json` vs `scripts/audiobook/suggest_music.py`, và duyệt commit message.

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-08 (lần 3) — Hoàn thiện các điểm giao diện còn sót, Preview Windows & thanh cuộn

### Đã làm
- **1. Thẻ Output nhiều chip (`desktop/Views/BooksPage.xaml`)**:
  - Sửa vùng chip cảnh báo (`Grid.Row="1"`) có `MinHeight="72" Margin="0,6,0,8"` và nâng thẻ lên `Height="350"` để thẻ 0, 1, 2 và cả 3 chip (`Văn bản mới hơn audio`, `Có đoạn lặp`, `Metadata lệch / Sửa`) đều thoáng, không dính hay che thanh tiến độ.
  - Sửa nút Refresh đang dùng `<ui:Button Icon="..." Style="{StaticResource GlassIconButton}"/>` (bị tàng hình icon) sang `<Button Style="{StaticResource GlassIconButton}"><ui:SymbolIcon .../></Button>`.
- **2. Trang Chất lượng & Thanh cuộn (`desktop/Views/QualityPage.xaml`, `desktop/Themes/LiquidGlass.xaml`)**:
  - Nâng cấp `GlassThinScrollBar` & `GlassScrollBarThumbVertical/Horizontal`: tăng kích thước từ `7px` lên `10px`, bổ sung rãnh track `#14FFFFFF`, màu thumb `#6694A3B8` viền `#88CBD5E1` (hover `#8800F0FF`) dễ nhận biết và kéo hơn.
  - Rút hợp lý bề rộng cột 2 bảng `QualityPage`: ở `1000x650` bảng chương (`Grid[1]`) hiển thị trọn 9/9 cột (kể cả `Nặng/Nhẹ`, `Nghe mốc`, `Tạo lại`) với `ScrollableWidth = 0.0`; bảng sách trên hiển thị đủ 9 cột. Sửa nút Refresh hiện icon.
- **3. Trang Audiobook & Console ở cửa sổ hẹp (`desktop/Views/AudioPage.xaml`, `desktop/Views/MainWindow.xaml.cs`)**:
  - Chuyển header `AudioPage` sang `WrapPanel` để tiêu đề `"Cấu hình Audiobook (VieNeu-TTS Turbo)"` không bị cắt `"…"` ở `1000x650`.
  - Đổi `Height="28"` trên `ChapterInput`, `VoiceName`, `VoiceDescription` sang `MinHeight="34" Padding="10,5" VerticalContentAlignment="Center"` tránh cắt chân chữ tiếng Việt.
  - Trong `MainWindow.xaml.cs`: khi cửa sổ hẹp `< 1160px` và người dùng bấm `<` mở lại Console, giới hạn bề rộng ở `260px` (đã xác nhận chu trình mở/đóng `36 → 260 → 36`).
- **4. Cửa sổ Preview (`desktop/Views/EpubPreviewWindow.xaml`, `desktop/Views/MdPreviewWindow.xaml`)**:
  - Phát hiện và sửa toàn bộ nút icon trên toolbar và `FindBar` đang dùng `<ui:Button Icon="..." Style="{StaticResource GlassIconButton}"/>` khiến icon bị ẩn hoàn toàn; chuyển sang `<Button><ui:SymbolIcon .../></Button>` nên các icon Mục lục, Làm mới theme, Tìm kiếm, Pinyin, Tìm trước/sau/đóng đã hiển thị đầy đủ.
  - Tăng `CmbLineHeight` lên `Width="108"` hết cắt `"Vừa (1.8x)"`; nâng `TxtFindQuery` lên `MinHeight="34"`.
- **Kiểm chứng**:
  - `dotnet build desktop/TranslateBook.csproj -c Release`: **0 Error, 0 Warning**.
  - `dotnet test desktop.Tests/TranslateBook.Tests.csproj`: **42 passed, 0 failed**.
  - Chụp & xem trực quan bằng WPF `RenderTargetBitmap` (do session nền không có interactive desktop handle cho `PrintWindow`) đầy đủ: `BooksPage` Output (0/1/2/3 chip), `QualityPage` (`1400x900` & `1000x650`), `AudioPage` top + vùng thẻ sách phía dưới, Console mở/đóng tại `1000x650`, `MdPreviewWindow` & `EpubPreviewWindow` (`1100x720` & `880x600`), rồi xoá thư mục tạm `working/tmp/ui_verify2/`.

### File đổi
- `desktop/Themes/LiquidGlass.xaml`
- `desktop/Views/AudioPage.xaml`
- `desktop/Views/BooksPage.xaml`
- `desktop/Views/EpubPreviewWindow.xaml`
- `desktop/Views/MainWindow.xaml.cs`
- `desktop/Views/MdPreviewWindow.xaml`
- `desktop/Views/QualityPage.xaml`
- `docs/STATE.md` & `docs/session_log.md`

### Còn dở
- Chờ người dùng quyết định hướng tách `MainViewModel.cs`, phương án DPAPI cho `ApiKey` trong `config.json`, và duyệt commit message.

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-08 (lần 4) — Cải thiện giao diện người mới: Audiobook Cơ bản/Nâng cao, Giọng khuyên dùng & Trình nghe audio

### Đã làm
- **Phần I — Trang Audiobook Cơ bản / Nâng cao & Giọng khuyên dùng**:
  - Tạo `desktop/Services/VoiceRecommender.cs`: đọc toàn bộ `core/voices/*.json` (sửa luôn bug `GetVoiceListAsync` cũ vốn tìm thư mục con nên bỏ sót `van_tinh_v2.json`), chấm điểm thuần chọn giọng khuyên dùng (ưu tiên `recommended=true` → `clean=true`/tách nền → `auto_best_score`/`spk_sim`/`test_cer` → xếp cuối nếu thiếu metadata), trả về `van_tinh_v2` kèm lý do tiếng Việt ngắn gọn mà không tự sửa `core/voices/active.json`.
  - Thêm `AudioQualityPresetHelper` (3 preset `standard`/`fast`/`high` + tự nhận diện `custom` để giữ nguyên chỉnh tay ở Nâng cao) và `PythonPipelineService.DetectGpuAsync()` (`nvidia-smi` timeout 2s).
  - Mở rộng `AudioSettings` (`Models/ApiConfig.cs`) thêm `IsAdvancedMode` (mặc định `false`) & `QualityPreset` tương thích ngược JSON cũ.
  - Tạo `desktop/ViewModels/MainViewModel.AudioUx.cs` và thiết kế lại `desktop/Views/AudioPage.xaml`: công tắc Segmented `Cơ bản | Nâng cao`; chế độ Cơ bản hiện giọng khuyên dùng + badge `⭐ Khuyên dùng` + `Nghe thử` + `Chọn giọng khác`, 3 nút chọn chất lượng dễ hiểu, trạng thái GPU tự động, ô chương & nút `Tạo audio` / `🎧 Nghe` thân thiện; chế độ Nâng cao gom thành 4 `Expander` giữ 100% các điều khiển & tham số CLI cũ.
- **Phần II — Nghe audio ở phần đọc sách & thẻ sách**:
  - Tạo `desktop/Services/ReaderAudioHelper.cs`: giải quyết thư mục gốc từ `.epub`/`.md`, tải danh sách `audiobook/*.mp3` kèm đọc `chapter_title` trong sidecar `chXX.chunks.json`, `MatchTrackIndex` ưu tiên khớp sidecar → regex `Chương N`/số đầu dòng → fallback index mục lục, `MatchTocIndexForTrack` đồng bộ ngược mục lục khi hết bài; `AudioBookmarkService` lưu vị trí + tốc độ vào `%LOCALAPPDATA%\TranslateBook\audio_bookmarks.json`.
  - Tạo UserControl dùng chung `desktop/Views/Controls/BookAudioBar.xaml(.cs)` tích hợp vào cả `EpubPreviewWindow` & `MdPreviewWindow`: luôn hiển thị (nếu chưa có MP3 thì hiện hướng dẫn + nút `Tạo audio` chuyển sang Audiobook; nếu có MP3 thì đầy đủ Play/Pause, `-15s`/`+15s`, `0.75x–2x`, âm lượng, nhớ vị trí, phím tắt `Space`/`←`/`→` không xung đột `FindBar`/`SearchBox`).
  - Sửa `MarkdownChapterHeaderRegex` trong `MainViewModel.cs` sang `^#{1,2}\s+` (khớp `audiobook_long.py` để hết lệch `43/5`, `26/1`), sửa `NeedsMissingAudioChapters` (`Mp3Count > 0`), thêm `AudioChapterStatusText` & nút `🎧 Nghe` / `Tạo audio` trên thẻ Output (`BooksPage.xaml`) & `AudioPage.xaml`.
- **Kiểm chứng**:
  - `dotnet build desktop/TranslateBook.csproj -c Release`: **0 Error, 0 Warning**.
  - `dotnet test desktop.Tests/TranslateBook.Tests.csproj`: **54 passed, 0 failed** (gồm 12 test mới trong `desktop.Tests/VoiceAndReaderTests.cs`).
  - Chụp và xem trực quan bằng WPF `RenderTargetBitmap` (do session nền không có desktop handle cho `PrintWindow`): tab Output (nút `🎧 Nghe`/`Tạo audio` và `Audio 43/43 chương`, `Audio 26/37 — thiếu 11`), `AudioPage` Cơ bản & Nâng cao ở `1400x900` & `1000x650`, `MdPreviewWindow` & `EpubPreviewWindow` cả khi có audio lẫn chưa có audio. Xoá thư mục tạm `working/tmp/ui_verify3/` và giữ `IsAdvancedMode=false` làm mặc định trong `~/.translate_book/config.json`.

### File đổi
- `desktop/Models/ApiConfig.cs` & `desktop/Models/BookStatus.cs`
- `desktop/Services/PythonPipelineService.cs`, `UiFormatters.cs`
- `desktop/Services/VoiceRecommender.cs` (mới), `ReaderAudioHelper.cs` (mới)
- `desktop/ViewModels/MainViewModel.cs` & `desktop/ViewModels/MainViewModel.AudioUx.cs` (mới)
- `desktop/Views/Controls/BookAudioBar.xaml` & `BookAudioBar.xaml.cs` (mới)
- `desktop/Views/AudioPage.xaml`, `BooksPage.xaml`, `MainWindow.xaml.cs`
- `desktop/Views/EpubPreviewWindow.xaml(.cs)`, `MdPreviewWindow.xaml(.cs)`
- `desktop.Tests/VoiceAndReaderTests.cs` (mới)
- `docs/STATE.md` & `docs/session_log.md`

### Còn dở
- Chưa dựng mini-player nổi ở đáy `MainWindow` (mục tuỳ chọn #6 của Phần II).
- Chờ người dùng duyệt commit message.

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-08 (lần 5) — Sửa số Audio N/M chương, trình phát ch01, thẻ Output co gọn theo hàng & BuildAudiobookArguments

### Đã làm
- **1. Sửa đếm số chương Audio & nút `"Tạo bù chương thiếu"` (`ReaderAudioHelper.cs`, `UiFormatters.cs`, `BookStatus.cs`, `MainViewModel.cs`)**:
  - Đối chiếu trực tiếp với `detect_chapters()` trong `scripts/audiobook/audiobook_long.py`: thêm `ReaderAudioHelper.CountExpectedAudioChapters` ưu tiên `ScriptChapterRe` (`# Chương N`, `# 1. ...`, v.v., khi có trận khớp sẽ không đếm tiêu đề `##` con), chỉ fallback `^#{1,2}` (bỏ `^[0-9()（）]`, `Mục Lục`/`CONTENTS`/`目录`, `^[N] `) khi không có heading chính.
  - Chặn `mp3Count > totalChapters` trong `BookDisplayHelper.FormatAudioChapterStatus`, `BookStatus.NeedsMissingAudioChapters` và `BookStatus.AudioProgressPercent`: khi văn bản `vi.md` đã sửa khiến số MP3 lớn hơn số chương mới (như `且以情深共白头`: 75 MP3 vs 73 chương), chỉ hiện `"Audio 75 chương"` và không hiện `"thiếu"`.
  - Xác thực toàn bộ 13 sách Output thực tế khớp 100% logic Python (`Đắc Nhân Tâm` `43/43`, `Rung Na-uy` `26/37 — thiếu 11`, `且以情深` `Audio 75 chương`, `做一个刚刚好的女子 不攀附` `50/50`, `2` `61/67 — thiếu 6`, `3` `60/66 — thiếu 6`, `有境界` `34/35 — thiếu 1`, `有风骨` `81/86 — thiếu 5`, `有风骨 不迎合` `44/44`, `有多想要` `71/71`, `我在豪门` `3/225 — thiếu 222`, `不畏将来` & `你所谓的稳定` `Chưa có audio`).
- **2. Trình phát Audio & Bookmark (`BookAudioBar.xaml.cs`, `ReaderAudioHelper.cs`, `EpubPreviewWindow.xaml.cs`, `MdPreviewWindow.xaml.cs`)**:
  - Xác định nguyên nhân Rừng Na-uy từng mở ở `ch02.mp3` (`00:19`): file `ch01.mp3` chỉ dài `2.22s`, khi bấm `Nghe` (`autoStartAudio=true`) hệ thống phát hết intro 2.2s rồi tự chuyển sang `ch02.mp3` và lưu vào `audio_bookmarks.json`.
  - Thêm `ReaderAudioHelper.SelectInitialTrack` (luôn mở ở track 0 / `00:00` khi không có bookmark hoặc bookmark không hợp lệ) và `BuildBookAudioKey` (thống nhất khóa bookmark theo `slug` giữa EPUB & MD).
  - Thêm `if (!IsLoaded) return;` ở `TocTreeView_SelectedItemChanged`, và reset `AudioSlider.Maximum = 100; AudioTimeTotal.Text = "--:--"` trước `_mediaPlayer.Open(...)` trong `LoadTrack`.
- **3. Thẻ Output co gọn theo hàng & nổi bật sách chọn từ `"Tạo audio"` (`BooksPage.xaml(.cs)`, `AudioPage.xaml(.cs)`, `BookStatus.cs`, `MainViewModel.cs`, `MainViewModel.AudioUx.cs`)**:
  - Nhóm `OutputBooks` thành `OutputBookRows` (`BookRow` với `Columns` tự chỉnh `3/2/1` theo độ rộng `OutputScrollViewer`) dùng `<UniformGrid Rows="1" Columns="{Binding Columns}">`; gỡ `Height="362"` và `MinHeight="72"` vùng chip để hàng 0/1 chip co gọn (~305–310px, bỏ khoảng trống đen) nhưng các thẻ cùng hàng vẫn cao bằng nhau và hàng 2–3 chip không chạm thanh tiến độ.
  - Thêm `BookStatus.IsSelectedTarget`, viền cyan `#00F0FF` + badge `"Đang chọn"` + `BringIntoView()` trong `AudioPage` khi người dùng bấm `"Tạo audio"` ở `BooksPage` (đã xác nhận nhảy đúng vào `不畏将来 不念过去`).
- **4. Tách hàm thuần `BuildAudiobookArguments` (`PythonPipelineService.cs`) & Unit tests (`desktop.Tests/VoiceAndReaderTests.cs`)**:
  - Tách `PythonPipelineService.BuildAudiobookArguments(...)` để unit test thẳng cả 3 preset (`standard` GPU batch 32 + `van_tinh_v2`, `fast`, `high`) và cấu hình Nâng cao tùy chỉnh.
- **Kiểm chứng**:
  - `dotnet build desktop/TranslateBook.csproj -c Release`: **0 Error, 0 Warning**.
  - `dotnet test desktop.Tests/TranslateBook.Tests.csproj`: **60 passed, 0 failed** (từ 54 lên 60 test).
  - Chụp & xem trực quan qua WPF `RenderTargetBitmap` (do session nền không có desktop handle cho `PrintWindow`): `BooksPage` Output (`1400x900` & `1000x650`), `AudioPage` Cơ bản sau khi bấm `"Tạo audio"` trên `不畏将来`, `AudioPage` Nâng cao (`1000x650`), `EpubPreviewWindow` (`Rung Na-uy` tại `Phần 1/26 ch01.mp3 00:02`), `MdPreviewWindow` (`Đắc Nhân Tâm ch01.mp3` & `不畏将来` chưa có audio). Đã xoá `working/tmp/ui_verify4/` và khôi phục `audio_bookmarks.json` + `config.json`.

### File đổi
- `desktop/Models/BookStatus.cs`
- `desktop/Services/PythonPipelineService.cs`, `ReaderAudioHelper.cs`, `UiFormatters.cs`
- `desktop/ViewModels/MainViewModel.cs`, `MainViewModel.AudioUx.cs`
- `desktop/Views/AudioPage.xaml(.cs)`, `BooksPage.xaml(.cs)`, `Controls/BookAudioBar.xaml.cs`, `EpubPreviewWindow.xaml.cs`, `MdPreviewWindow.xaml.cs`
- `desktop.Tests/VoiceAndReaderTests.cs`
- `docs/STATE.md` & `docs/session_log.md`

### Còn dở
- Chưa dựng mini-player nổi ở đáy `MainWindow` (tuỳ chọn).
- Chờ người dùng duyệt commit message.

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-08 (lần 6) — Mini-Player nổi ở đáy MainWindow & AudioPlayerService dùng chung

### Đã làm
- **1. Lõi dịch vụ phát dùng chung (`desktop/Services/AudioPlayerService.cs`, `ReaderAudioHelper.cs`)**:
  - Tạo `AudioPlayerService` (singleton qua UI `Dispatcher`), trừu tượng hóa `IMediaPlayerAdapter` (`WpfMediaPlayerAdapter`) và `IBookmarkStore` (`JsonAudioBookmarkStore`) để test độc lập. Tái sử dụng trọn vẹn `ReaderAudioHelper` (bổ sung thêm `FormatDuration`, `ResolveTrackDisplayTitle`, `FormatTrackCounter`).
  - Xử lý an toàn các ca biên: file MP3 bị xóa giữa chừng (nhảy qua chương kế tiếp có file và phát `PlaybackWarning`, hoặc tắt phiên nếu hết track hợp lệ), hết chương cuối dừng gọn (`IsPlaying=false`, không lặp), `MediaFailed` không văng exception, tự lưu bookmark định kỳ 3s (không ghi đè vị trí seek bằng `0` trước `MediaOpened`), tạm dừng khi thoát/xóa sách.
- **2. Mini-Player nổi ở đáy `MainWindow` (`desktop/Views/Controls/MiniAudioPlayerBar.xaml(.cs)`, `MainWindow.xaml(.cs)`, `App.xaml.cs`)**:
  - Thêm hàng `Grid.Row="2"` ở đáy `MainWindow` (hiện xuyên suốt 4 trang kể cả khi Console thu gọn, `Visibility=Collapsed` khi chưa có phiên nghe).
  - Giao diện Liquid Glass cao `62px` dùng `<Button Style="{StaticResource GlassIconButton}"><ui:SymbolIcon .../></Button>` (không tàng hình icon): bìa/avatar sách, tên sách + tên chương cắt bằng `...` kèm `ToolTip`, đầy đủ `-15s`, `Prev`, `Play/Pause`, `Next`, `+15s`, thanh tua + thời gian, tốc độ (`0.75x–2x`), âm lượng, nút `Mở trình đọc` và nút đóng. Ở cửa sổ hẹp `< 1120px` (`1000x650`), tốc độ & âm lượng thu gọn vào `Popup` nút loa và rút nhãn sang `Đọc`.
  - Phím tắt toàn cục `ShouldHandleGlobalPlayPause`: hỗ trợ `Ctrl+Space` mọi lúc và `Space` chỉ khi focus không nằm trong ô nhập/nút/combo/slider (`TextBoxBase`/`PasswordBox`/`ComboBox`/`ButtonBase`/`Slider`), không xung đột `Ctrl+F` hay `FindBar`.
- **3. Hợp nhất trình đọc & vòng đời (`desktop/Views/Controls/BookAudioBar.xaml(.cs)`, `EpubPreviewWindow.xaml.cs`, `MdPreviewWindow.xaml.cs`, `MainViewModel.AudioUx.cs`, `MainViewModel.cs`, `MainViewModel.Quality.cs`)**:
  - Bấm `🎧 Nghe` trên thẻ sách phát ngay qua `AudioPlayerService` trên Mini-Player (không tự bật cửa sổ đọc).
  - Khi mở `EpubPreviewWindow`/`MdPreviewWindow` cùng cuốn sách, `BookAudioBar` điều khiển chung `AudioPlayerService` (không tạo `MediaPlayer` thứ hai, đóng cửa sổ đọc chỉ ngắt event giao diện mà không tắt tiếng). Khi mở trình đọc sách khác trong lúc đang phát, `BookAudioBar` giữ nguyên 1 nguồn phát và hiện banner `"Mini-Player đang phát: ..."` + nút `Chuyển sang nghe sách này`.
  - Tự tắt & giải phóng handle MP3 trên Mini-Player khi xóa sách (`DeleteBookAsync` / `LoadBooksAsync`), lưu bookmark & giải phóng tài nguyên khi đóng `MainWindow`/`App.OnExit`, và tự tạm dừng Mini-Player khi QualityPage bấm `"Nghe mốc"`.
- **Kiểm chứng**:
  - `dotnet build desktop/TranslateBook.csproj -c Release`: **0 Error, 0 Warning**.
  - `dotnet test desktop.Tests/TranslateBook.Tests.csproj`: **67 passed, 0 failed** (`+7` test mới trong `desktop.Tests/AudioPlayerServiceTests.cs`).
  - Kiểm tra thực tế kịch bản (a)–(e) bằng WPF `RenderTargetBitmap` (do session nền không có interactive desktop handle cho `PrintWindow`) + đọc visual tree text ở `1400x900` và `1000x650`; xác nhận mở lại phiên sau khi đóng Mini-Player ở `01:05` `ch03.mp3` `1.5x` khôi phục đúng `01:05/07:59`, `1.5x`. Đã xoá `working/tmp/ui_verify5/` và khôi phục `config.json` + `audio_bookmarks.json`.
  - Lưu ý: âm thanh thực ra loa không thể nghe trực tiếp trong phiên nền tự động; hành vi `Play`/`Pause`/`Seek`/`Next`/`MediaEnded`/`MediaFailed` đã kiểm chứng qua `FakeMediaPlayerAdapter` + trạng thái `MediaPlayer` trong UI runner.

### File đổi
- `desktop/Services/AudioPlayerService.cs` (mới), `ReaderAudioHelper.cs`
- `desktop/Views/Controls/MiniAudioPlayerBar.xaml` & `.xaml.cs` (mới)
- `desktop/Views/Controls/BookAudioBar.xaml` & `.xaml.cs`
- `desktop/Views/MainWindow.xaml` & `.xaml.cs`, `App.xaml.cs`
- `desktop/Views/EpubPreviewWindow.xaml.cs`, `MdPreviewWindow.xaml.cs`
- `desktop/ViewModels/MainViewModel.AudioUx.cs`, `MainViewModel.cs`, `MainViewModel.Quality.cs`
- `desktop.Tests/AudioPlayerServiceTests.cs` (mới)
- `docs/STATE.md` & `docs/session_log.md`

### Còn dở
- Không còn hạng mục UI nào tồn đọng của đợt Mini-Player; chờ người dùng duyệt commit message.

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-08 (lần 7) — Sửa lỗi ghi đè ở nút "Tạo audio" & xử lý watermark resemble-perth

### Đã làm
- **Phần 1 — Sửa nút "Tạo audio" tránh ghi đè ngầm (`desktop/Services/AudioGenerationHelper.cs`, `AudioOverwriteConfirmDialog.xaml(.cs)`, `BookStatus.cs`, `MainViewModel.cs`, `MainViewModel.AudioUx.cs`, `AudioPage.xaml`)**:
  - Sửa bug trong `GenerateFullAudiobookAsync` & `CreateBasicAudioAsync` (vốn truyền cứng `force: true` & log cứng `"force=TRUE"` làm ghi đè cả 50 MP3 đã có ở sách đủ chương như `做一个刚刚好的女子 不攀附`).
  - Tạo hàm thuần `AudioGenerationHelper.DecideAudioGeneration` & `ResolveDialogSelection`: `0` MP3 chạy thẳng `force=false`; đã có MP3 (Cơ bản, hoặc Nâng cao khi bật `--force`) mở hộp thoại Liquid Glass 3 lựa chọn (`Chỉ tạo X chương còn thiếu` mặc định & vô hiệu hóa thành `"Không còn chương thiếu"` khi đủ, `Tạo lại toàn bộ (ghi đè)` chỉ bật sau khi tick `"Tôi hiểu..."`, `Huỷ`); ở Nâng cao khi tắt `--force`, `"Tạo audio"` chỉ tạo thiếu (`force=false`). Nút phụ `"Chỉ tạo các chương còn thiếu"` luôn truyền `force: false`.
  - Đọc sidecar `chXX.chunks.json` trường `"voice"` (`DetectExistingSidecarVoices`) để hiển thị cảnh báo nếu giọng sắp dùng (`EffectiveAudioVoice`) khác giọng cũ. Thêm dòng gợi ý `BasicAudioActionHint` dưới nút `"Tạo audio"` chế độ Cơ bản (`"Sẽ tạo N chương còn thiếu"` / `"Đã đủ chương"` / `"Sẽ tạo mới toàn bộ M chương"`). Sửa log in giá trị `force` thật và mô tả chế độ rõ ràng.
- **Phần 2 — Sửa watermark `perth` trong `working/venv-vieneu` (không đụng `.venv`)**:
  - Backup `working/tmp/venv-vieneu-freeze-before-perth.txt`.
  - Gỡ `perth 1.0.0`, cài `resemble-perth 1.0.1` và hạ `setuptools` `83.0.0 → 80.10.2` (`<81` để có `pkg_resources` cho `perth.perth_net`), giữ nguyên `torch 2.13.0+cu126`, `torchaudio 2.11.0+cu126`, `vieneu 3.8.6`.
  - Chạy thực tế `vieneu.Vieneu(device='cuda:0')` xác nhận log `🔒 Audio watermarking initialized (Perth)` (`PerthImplicitWatermarker` nạp thành công, hết warning) và `pytest tests/audiobook -q` đạt **61 passed**.
- **Kiểm chứng**:
  - `dotnet build desktop/TranslateBook.csproj -c Release`: **0 Error, 0 Warning** (lưu ý `bin/Debug/TranslateBook.exe` đang bị khóa bởi PID 30700 đang mở sẵn của người dùng nên giữ nguyên, chạy test bằng `-c Release`).
  - `dotnet test desktop.Tests/TranslateBook.Tests.csproj -c Release`: **78 passed, 0 failed** (`+11` tests/cases mới trong `desktop.Tests/AudioGenerationHelperTests.cs`).
  - Chụp & kiểm tra trực quan qua WPF `RenderTargetBitmap` (do phiên nền không có desktop handle cho `PrintWindow`): `AudioPage` Cơ bản (`1400x900` & `1000x650`), `AudioOverwriteConfirmDialog` (cả thiếu chương `26/37` + khác giọng và đủ chương `43/43` vô hiệu nút thiếu + kiểm tick checkbox → chọn Huỷ). Đã xoá `working/tmp/ui_verify6/` và không ghi đè bất kỳ MP3 nào.

### File đổi
- `desktop/Services/AudioGenerationHelper.cs` (mới)
- `desktop/Views/Controls/AudioOverwriteConfirmDialog.xaml` & `.xaml.cs` (mới)
- `desktop/Models/BookStatus.cs`, `desktop/ViewModels/MainViewModel.cs`, `MainViewModel.AudioUx.cs`, `desktop/Views/AudioPage.xaml`
- `desktop.Tests/AudioGenerationHelperTests.cs` (mới)
- `working/venv-vieneu/` (`resemble-perth==1.0.1`, `setuptools==80.10.2`; freeze tại `working/tmp/venv-vieneu-freeze-before-perth.txt`)
- `docs/STATE.md` & `docs/session_log.md`

### Còn dở
- Chưa commit/push — chờ người dùng duyệt.

### Git
- Chưa commit — chờ người dùng duyệt.


## 2026-12-08 (lần 8) — Trị tận gốc lỗi lặp của Đắc Nhân Tâm + sửa hết RAM khi trộn nhạc

### Đã làm
- **Nguyên nhân gốc**: `working/extracted/dac-nhan-tam/raw.md` trích từ EPUB ngày 10/08 bằng extractor cũ (mỗi mục XHTML bị kẹp bản sao) → `vi.md` có 38 khối lặp (273.525 ký tự) → 43 MP3 tạo ngày 08/12 đọc lặp. Extractor đã vá từ 07/12 nhưng `raw.md` của sách này chưa được trích lại.
- Trích lại EPUB bằng extractor mới (`301.144` ký tự, 63 cảnh báo lặp đã xử lý, 0 câu mất) và thay `raw.md` + `extract_warnings.json`; ghi đè `output/books/Đắc Nhân Tâm - Dale Carnegie/final/vi.md` bằng bản đã khử lặp (`0` khối lặp, đủ 43 heading, 7 câu "mất" chỉ là tiêu đề dính câu đầu). Sao lưu bản cũ: `working/_archive/dac-nhan-tam_vi_before_dedup_20261208.md`, `working/_archive/dac-nhan-tam_raw_before_reextract_20261208.md`.
- **Chốt chặn mới** `check_vi_duplicates()` + cờ `--allow-duplicates` trong `scripts/audiobook/audiobook_long.py`: `vi.md` có tổng ký tự lặp >= 1000 thì thoát mã 3 (dưới mức đó chỉ cảnh báo). Test: `tests/audiobook/test_vi_duplicate_guard.py`. Thử thật: bản vi.md cũ bị chặn, bản mới qua.
- **Sửa hết RAM trong `mix_music_bed`** (chương ~68 phút cấp phát 2,93 GiB): tính RMS và nội suy theo khối; kết quả số học giống hệt.

### Còn dở
- 43 MP3 Đắc Nhân Tâm vẫn là bản cũ (đọc lặp) — cần tạo lại toàn bộ bằng `vi.md` mới (ghi đè, nhiều giờ).
- Rung Na-uy dừng ở ch18 (hết RAM, đã sửa) — chạy lại để làm tiếp.
- 2 cuốn Vãn Tình còn khối lặp nhỏ (ch29 333 ký tự; mục lục ~2.385 ký tự).

### Còn dở
- Chưa thử 4.x trên PDF scan thuần dài; legacy 3.x chỉ xác nhận import được, chưa chạy trọn.

### Git
- Chưa commit.


## 2026-12-08 (lần 9) — Dọn hết khối lặp toàn kho & thêm chốt chặn Extract / Merge / QA (`--apply`)

### Đã làm
- **Chẩn đoán A**: Kiểm tra toàn bộ 17 `working/extracted/*/raw.md` và trích lại 8 EPUB cũ vào `working/tmp/` (không phát hiện khối lặp mới từ extractor). Xác nhận nguồn lặp 2 cuốn còn lại:
  - `zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing` (`vi.md`/`tamngu.md`, 1 khối 333 ký tự): lặp tu từ sẵn trong nguyên tác EPUB (`OEBPS/text00032.html`), đi qua `chunk_015.json`.
  - `zuo-yi-ge-you-feng-gu-de-nu-zi-wan-qing` (`vi.md`/`tamngu.md`, 4 khối 2.385/2.377 ký tự): `raw.md` không lặp, do `working/chunks/.../chunk-065.json` và `working/progress/.../chunk_065.json` đính thừa một mục `## Table of Contents` / `## Mục lục` sau `Lời bạt`.
- **Sửa dữ liệu B (sao lưu vào `working/_archive/*_before_dedup_20261208.*`)**:
  - `zuo-yi-ge-you-feng-gu-de-nu-zi-wan-qing`: xóa mục lục lặp cuối `chunk-065.json` & `chunk_065.json`, chạy lại `merge_chunks.py` tái tạo sạch `final/vi.md` và `final/tamngu.md` (`50` headings khớp nhau, 0 khối lặp).
  - `zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing`: rút gọn câu lặp lần 2 trong `chunk_015.json` và vá khớp `final/vi.md` + `final/tamngu.md` thành `"” Với tất cả bạn bè muốn trả thù, lời khuyên của tôi vẫn là ba điều trên."` (giữ nguyên toàn bộ 3 điều khuyên ở lần 1; 0 khối lặp; giữ nguyên tất cả heading).
- **Chốt chặn tận gốc C**:
  - `scripts/qa/find_duplicate_passages.py`: thêm cờ `--apply`, kiểm định `verify_dedup_safety()` (3 tiêu chí bắt buộc), mở rộng cắt trọn `<div class="tri-block">...</div>` cho `tamngu.md`, tự sao lưu `working/_archive/`.
  - `scripts/output/merge_chunks.py` + `.opencode/command/dich.md`: tự động kiểm lặp và in cảnh báo sau merge (không tự xoá), đồng bộ hướng dẫn bước kiểm lặp.
  - `scripts/process/post_extract_qc.py` + `scripts/pipeline/run_pipeline.py`: thêm `kiem_tra_raw_extractor_cu()` cảnh báo khi `raw.md` cũ hơn `07/12/2026` và thiếu ghi nhận dedup trong `extract_warnings.json`.
  - Làm mới `working/qa/duplicate_passages.md` -> chip `"Có đoạn lặp"` trên Desktop (`BookWarningService.cs`) tự tắt khi tải lại.
- **Kiểm chứng D**:
  - `.venv\Scripts\python.exe scripts\qa\find_duplicate_passages.py --all`: **23 file, 0 khối lặp**.
  - `.venv\Scripts\python.exe -m pytest tests --ignore=tests/audiobook`: **121 passed** (thêm `tests/test_find_duplicate_passages.py` và bổ sung `tests/test_merge_chunks.py`, `tests/test_post_extract_qc.py`).
  - `working\venv-vieneu\Scripts\python.exe -m pytest tests/audiobook`: **67 passed**.
  - `dotnet build desktop/TranslateBook.csproj -c Release`: **0 Error, 0 Warning**; `dotnet test desktop.Tests/TranslateBook.Tests.csproj -c Release`: **81 passed**.
  - Xác nhận 548 MP3 trong `output/books/` và toàn bộ `working/qa_audio/` giữ nguyên mtime.

### File đổi
- `scripts/qa/find_duplicate_passages.py`, `scripts/output/merge_chunks.py`, `scripts/process/post_extract_qc.py`, `scripts/pipeline/run_pipeline.py`, `.opencode/command/dich.md`
- `tests/test_find_duplicate_passages.py` (mới), `tests/test_merge_chunks.py`, `tests/test_post_extract_qc.py`
- `working/chunks/zuo-yi-ge-you-feng-gu-de-nu-zi-wan-qing/chunk-065.json`, `working/progress/zuo-yi-ge-you-feng-gu-de-nu-zi-wan-qing/chunk_065.json`, `working/progress/zuo-yi-ge-gang-gang-hao-de-nu-zi-wan-qing/chunk_015.json`
- `output/books/做一个刚刚好的女子  不攀附, 不将就 (晚情)/final/{vi,tamngu}.md`, `output/books/做一个有风骨的女子  不迎合, 不媚俗 (晚晴)/final/{vi,tamngu}.md`, `working/qa/duplicate_passages.md`
- `docs/STATE.md` & `docs/session_log.md`

### Còn dở
- Chưa commit/push — chờ người dùng duyệt.
- Lưu ý: `final/vi.md` của 2 cuốn Vãn Tình vừa được dọn sạch có mtime mới hơn các MP3 cũ (theo đúng ràng buộc không tạo lại audio), nên chip `"Văn bản mới hơn audio"` là đúng thực tế.

### Còn dở
- Chưa thử 4.x trên PDF scan thuần dài; legacy 3.x chỉ xác nhận import được, chưa chạy trọn.

### Git
- Chưa commit.


## 2026-12-08 (lần 10) — Nâng VieNeu 3.8.7 & A/B `repetition_penalty`

### Đã làm
- Đối chiếu `VieNeu-TTS-main` (3.8.7) với 3.8.6: chỉ 1 thay đổi chức năng (`onnx_runtime_lite._decode_codes` giải mã theo cửa sổ 25 frame, sửa phình RAM đường ONNX/CPU, #241); `finetune/` và `apps/` giống hệt bản đã có ở `working/lora/`.
- Nâng `working/venv-vieneu` lên `vieneu==3.8.7` (chỉ đổi gói vieneu, `torch 2.13.0+cu126` giữ nguyên, 67 test audio pass). Freeze trước/sau: `working/tmp/venv-vieneu-freeze-{before,after}-3.8.7.txt`.
- A/B `repetition_penalty` 1.2 vs 1.5 (60 đoạn Đắc Nhân Tâm × 3 seed, giọng `van_tinh_v3`, chấm Whisper large-v3, kết quả `working/tmp/ab_rep/`): T0.3/k10: 1.2 → CER 3,07%, 1.5 → 2,33%; T0.7/k20: 1.2 → 2,45%, 1.5 → 3,41%. Không có người thắng nhất quán (chênh nằm trong dao động giữa các seed) → **giữ nguyên mặc định**, không đổi code.

### Còn dở
- Chưa commit AGENTS.md/session_log.md. A/B chỉ ở mức đoạn ngắn, chưa phản ánh lỗi lặp do văn bản nguồn.


## 2026-12-08 (lần 11) — Rà soát bước 6–10 audio: ngắt nghỉ, tiêu đề, độ to MP3

### Đã làm (đo trên dữ liệu thật rồi mới sửa)
- **Phát hiện** (Đắc Nhân Tâm, Rung Na-uy, 且以情深, mỗi sách 6 chương mẫu): tiêu đề chương dính vào câu đầu thân bài ở 16/18 chương và kết bằng dấu phẩy; 90%+ khoảng nghỉ đều 0,8s (cờ hết đoạn thật không bao giờ bật, chỉ cờ hết mục); 33/231 và 109/617 chunk chứa ranh giới đoạn bên trong (đọc xuyên đoạn không nghỉ); độ to MP3 lệch 5,8 LU giữa các chương (-23,2 đến -17,4 LUFS) do chỉ chuẩn hoá theo đỉnh.
- **Sửa** `scripts/audiobook/audiobook_long.py`: `smart_chunk(paragraph_aware=True)` (tiêu đề chunk riêng kết bằng "." + cờ `HEADING_MARK`, mọi đoạn văn mang cờ hết đoạn, không gộp chunk qua ranh giới đoạn); `gap_after_chunk()` (tiêu đề 1,2s / hết đoạn 0,9s / hết câu 0,5s / cắt giữa câu 0,3s); `convert_to_mp3(loudnorm=True)` loudnorm hai lượt (-19 LUFS, -1,5 dBTP) + cờ `--no-loudnorm`. Chế độ cũ `paragraph_aware=False` giữ nguyên cho `asr_check.py` dựng lại chunk của MP3 cũ.
- Test: `tests/audiobook/test_pause_and_chunking.py` (8 test; bắt được lỗi truyền trùng `capture_output` làm loudnorm âm thầm không chạy). 75 test audio pass.
- Chạy thật Đắc Nhân Tâm ch09 ra `working/tmp/q_ch09/` (không đụng MP3 thật): độ to -21,0 → -19,4 LUFS, nghỉ sau tiêu đề 1,2s, CER TB 2,33%, nghi vấn 1/56, độ dài 10,5 → 10,6 phút.

### Còn dở
- Các MP3 đã có vẫn là bản cũ (chưa áp dụng ngắt nghỉ/loudnorm mới); chỉ chương tạo mới hoặc tạo lại mới hưởng. Chưa nghe thử bằng tai. Mức nghỉ (0,3/0,5/0,9/1,2) là hằng số chỉnh được. Chưa commit.

## 2026-12-09 — lần 12: sinh thử trọn Đắc Nhân Tâm + sửa đọc tên viết tắt
- Sửa: `expand_name_initials` (audiobook_long.py) — "F.D.Roosevelt", "J. P. Morgan" đọc thành tên chữ cái, hết "chấm"/"phường"; có test.
- Sinh 43 chương bằng code mới (`--asr-check`, GPU) vào working/tmp/dnt_new: 342 phút, 61 phút chạy, 0 đoạn nghi vấn, CER TB ~1–4%.
- Đã thay vào output/books/Đắc Nhân Tâm.../audiobook; bản cũ ở working/_archive/dac-nhan-tam_audiobook_before_new_20261209.
- Còn dở: chưa nghe thử quãng nghỉ/độ to; chưa chạy --scan độc lập; Rung Na-uy resume từ ch18; audio Vãn Tình cũ so với vi.md đã dedup.

## 2026-12-09 — lần 13: UI clone giọng (chọn file nguồn, ứng viên, đổi tên/xoá) + dọn tab Nâng cao

### Đã làm
- `manage_voice.py`: sửa lỗi relpath khác ổ đĩa (`_source_for_metadata`), thêm lệnh `rename`, `delete` xoá cả mẫu ứng viên.
- Desktop: ô chọn file nguồn + Duyệt, checkbox Demucs, danh sách đoạn ứng viên (nghe ▶ / Dùng), Đổi tên, Xoá giọng; rút gọn tab Nâng cao; preview: rút font còn 3, khoá chọn độ rộng ở chế độ split.
- Test: thêm 2 test audio (cross-drive, rename/delete). Build Debug 0 lỗi/0 cảnh báo.

### Còn dở
- Chưa thử sống Đổi tên/Xoá/Dùng trên giọng thật; 1 test desktop lỗi sẵn (AudioPlayerService_PeriodicTick).

### Git
- PR #9 đã merge vào main (`6ad4a18`).


## 2026-12-09 — lần 14: rà giao diện, sửa chia chương, tối ưu nối/batch audio

### Đã làm
- Desktop: hiệu ứng mờ dần khi chuyển trang, thẻ sách hiện lần lượt, thanh tiến trình mượt (`Converters/UiMotion.cs`); sửa xoá sách còn sót thẻ (thư mục output rỗng bị khoá tạm).
- `audiobook_long.py`: `detect_chapters` nhận heading sâu (`#### Chương N`) + đánh số lại khi trùng số (Rừng Na-uy 1→12 chương, nguyên nhân lỗi 8,5 GiB RAM); lỗi chương → `sys.exit(1)` thay vì báo "hoàn tất".
- Tối ưu audio (đo thật trên Đắc Nhân Tâm ch09): cắt lặng đầu/đuôi mỗi đoạn, batch xếp theo độ dài (~37% nhanh hơn), kiểm tốc độ đọc 9–22 ký tự/s tự sinh lại, tự tách chương > 150.000 ký tự, giải phóng RAM khi nối.
- Test audio: 82 pass (thêm 4 test).

### Còn dở
- Chưa nghe thử nhịp nghỉ mới (mẫu ở working/tmp/q_new/ch09.mp3); bước sinh lại theo tốc độ và tách chương dài mới có test đơn vị. Rừng Na-uy cần tạo lại audio (12 chương).

### Git
- Nhánh feat/audio-chunking-ui-motion, PR merge vào main.


## 2026-12-09 — lần 15: lọc XML rác, file phát âm per-book, tạo lại audio Babylon

### Đã làm
- `audiobook_long.py`: `extract_chapter_text` bỏ dòng `xml version=...` (rác từ EPUB) khỏi văn bản đọc.
- Dữ liệu (ngoài git): làm sạch vi.md Babylon + Rừng Na-uy (XML, chữ dính "ôngArkad"); tạo `working/profile/<slug>-pronunciation.json` cho 2 sách; tạo lại audio Babylon 8 chương (229 phút, ASR CER 1,5–3,3%).
- Đo nhịp nghỉ so giọng người thật (`core/Ke_chuyen.mp3`): tốc độ 202 vs 203 từ/phút, nghỉ sau dấu chấm 430 vs 390 ms → không đổi hằng số nghỉ.

### Còn dở
- Chưa nghe thử độ tự nhiên; Rừng Na-uy chưa tạo lại audio; vi.md các sách ZH khác còn dòng XML; chưa có test cho bộ lọc XML.

### Git
- Nhánh fix/audio-xml-filter, PR merge vào main.


## 2026-12-09 — lần 16: thử nghiệm MinerU 4.4.1, nâng wrapper extract

### Đã làm
- Thử MinerU 4.4.1 (venv tạm) trên PDF ZH 20 trang (RTX 3060, DirectML): flash 25s / basic 63s / standard 197s lần đầu (58s khi nóng). flash≈basic nhưng mất dấu câu/chữ ('。', 'một'); standard sửa các lỗi đó. Ảnh scan: basic ≈ standard (8s vs 11s/trang).
- Phát hiện: MinerU 3.4.4 trong `.venv` đang HỎNG (`huggingface-hub 1.26` xung đột `transformers 4.57`) — chưa sửa vì đã chuyển sang 4.x.
- `mineru_extract.py`: ưu tiên `mineru-kit parse -f zip` (venv `working/venv-mineru4`, env `MINERU_KIT`), thêm `--tier` (mặc định standard), `--pages`, `--legacy`; ghi raw.md + `images/` cạnh raw.md. Chạy thử end-to-end + QC OK.
- Đã xoá file tạm `working/tmp/mu4`.

### Còn dở
- Chưa thử sách PDF dài/scan thật; chưa có test tự động; chưa commit.

### Git
- Chưa commit (sửa `scripts/extract/mineru_extract.py`, `AGENTS.md`, docs).


## 2026-12-10 — lần 17: audio Rừng Na-uy, test bộ lọc XML, dọn nợ

### Đã làm
- Tạo lại audio Rừng Na-uy 12/12 chương (745,6 phút, ASR CER 2,3–3,8%, không còn dòng XML); Babylon đã được người dùng nghe thử và xác nhận ổn.
- Thêm test `test_extract_chapter_text_skips_xml_junk` (83 test audio đạt).
- Sửa test desktop `AudioPlayerService_PeriodicTick_SavesBookmarkEvery3Seconds`: lỗi do test hard-code ngày 2026-12-08 trong khi service lưu bookmark lúc nạp bằng đồng hồ thật → tick "quá khứ" không bao giờ lưu; đổi t0 = UtcNow+1 phút (81/81 pass).
- `.venv`: hạ `huggingface-hub` 1.26→0.36.2 để MinerU 3.4.4 import được (đánh đổi: gradio 6.22 đòi >=1.16, nhưng không dùng mineru-gradio). Freeze trước khi đổi: `working/tmp/venv_freeze_before.txt`.
- Thử MinerU 4.x trên cả cuốn PDF (Rừng Na-uy, 648K ký tự): standard, 264s, 38 heading.
- Dọn file nháp trong `working/tmp/`.

### Còn dở
- Chưa thử 4.x trên PDF scan thuần dài; legacy 3.x chỉ xác nhận import được, chưa chạy trọn.

### Git
- Chưa commit.


## 2026-12-11 — lần 18: rà soát toàn bộ luồng audio (code + desktop), sửa lỗi phát hiện

### Đã làm
- Rà `audiobook_long.py`, `asr_check.py`, `manage_voice.py`, `suggest_music.py`, `build_pronunciation.py`, `pronunciation.py`, `AudioPage`/ViewModel/`AudioPlayerService` ở desktop.
- `audiobook_long.py`: `--force --chapter` không còn xoá tiến độ các chương khác; bản ASR-retry cũng `trim_silence`; cảnh báo khi `--music-auto` mà slug không có trong `music_map.json`; log `[batch N/Total]` tăng đơn điệu (thanh tiến độ desktop); `cleanup_markdown` không còn nuốt số năm ("1945. …") và phép nhân "5 * 3" (thêm test, 84 test audio đạt).
- `asr_check.py --fix`: sinh lại chương với đúng voice/temperature/top-k/bitrate/nhạc của sách (trước đây dùng mặc định).
- `manage_voice.py extract`: báo lỗi rõ khi `--start` ngoài file nguồn.
- `suggest_music.py`: không cache lỗi AI, `--preview` thật sự không ghi cache, tìm `vi.md` theo thư mục tên sách gốc.
- Desktop: "Tạo lại chương" (trang Chất lượng) và nhãn RTF dùng `EffectiveAudioVoice`/`EffectiveAudioUseGpu` (chế độ Cơ bản trước đây dùng nhầm giọng). Build 0 lỗi, 81/81 test.

- Xử lý nợ: đổi tên giọng không còn buộc tạo lại cả cuốn (`audio_metadata_changed` bỏ qua nhãn `voice` khi `ref_sha256` giống); tên giọng có dấu được bỏ dấu ("Văn Tình" → `van_tinh`). 86 test audio đạt.
- Gốc rác "xml version=..." trong raw.md/vi.md: `epub_extract.html_to_markdown` nay bỏ `<?xml?>`/DOCTYPE/comment/`<head>`/`<title>` (`_strip_non_content_nodes`); kiểm trên 3 EPUB thật → 0 dòng rác, nội dung chương giữ nguyên. Đắc Nhân Tâm: 3 chương chỉ có rác nay bị bỏ (42→39 mục). `merge_chunks.merge_texts` cũng lọc dòng rác theo chỉ số (giữ căn dòng orig/pinyin/vi) để merge lại từ chunk cũ vẫn sạch. `find_duplicate_passages`: bỏ cặp khối chồng lên chính nó (dương tính giả). Test mới (extract, merge) + chỉnh test Đắc Nhân Tâm; 123 test chung + 86 test audio đạt.
- `merge_sentences.py`: chỉ xoá số trang đệm số 0 ("002"), giữ số thật; tự sao lưu vào `working/tmp/merge_sentences_backup/` khi ghi đè tại chỗ.
- `make_epub.py`: `normalize_headings_for_epub` (bỏ tiêu đề kỹ thuật `## [N] x.html` + `## Trang NNN`, bỏ khối tiêu đề/metadata đầu file, nâng cấp tiêu đề để cấp nhỏ nhất = H1) → thử EPUB thật: Rừng Na-uy trước 1 file/mục lục toàn "[n] Text/….html", sau 15 file/16 mục chương thật; các sách khác 0 mục kỹ thuật. Tự nhúng font Noto Serif SC khi có chữ Hán (`--embed-font`), bỏ cờ pandoc deprecated. Audio cũng bỏ heading "Trang NNN". 128 test chung + 87 test audio đạt.
- `post_extract_qc.py`: thêm mục "Rác khai báo XML" (tính là lỗi) để raw.md của extractor cũ bị đánh dấu rõ. Đã kiểm app gọi `make_epub.py` (không truyền `--output`, tự di chuyển EPUB ra gốc thư mục sách) → tương thích với các thay đổi; nút `MakeEpubAsync` trong MainViewModel.cs truyền slug thay vì đường dẫn md nhưng không gắn vào XAML (mã chết).
- `chunk_text.py` (chunk_smart): heading không có thân (vd "# Phần I" liền "## Chương 1", "## PART 1") trước đây bị BỎ RƠI khỏi chunk → mất khỏi bản dịch. Đo trên 18 raw.md thật: bản cũ mất 23 heading (Đắc Nhân Tâm, Bàn có năm chỗ ngồi, BIM handbook, 5 sách ZH…), bản mới 0. Sách đã dịch từ chunk cũ có thể thiếu các heading này.
- `manage_input.py`: trước đây chỉ duyệt file ở gốc input/ nên sách đã vào da-dich/ không bao giờ sang da-audio/ khi có audio (Babylon, Rừng Na-uy vẫn nằm da-dich dù đã có MP3). Nay duyệt cả 3 thư mục con, khớp chính xác theo `source_file` trong metadata.json, so tên không dấu, và không đẩy file không nhận diện được về chua-lam. `--check` đề xuất chuyển 5 file sang da-audio (chưa chạy chuyển thật). Thêm test. 132 test chung + 87 audio đạt.

### Còn dở
- `metadata.json` của một số sách lệch thực tế (`has_audio` False dù có 12 MP3 ở Rừng Na-uy; True dù mới 3 MP3 ở "Những ngày đêm trong hào môn"): dùng `asr_check.py --fix-metadata`.
- EPUB đã tạo của các sách cũ vẫn theo cấu trúc cũ (mục lục kỹ thuật, chưa nhúng font): cần chạy lại `make_epub.py` nếu muốn dùng bản mới.
- `suggest_music.py` chưa ghi vào `music_map.json`; ngoài ra 27 bài trong `core/music/` đều là lofi đặt tên số, không có nhãn tâm trạng → chọn nhạc theo nội dung hầu như không có ý nghĩa nếu chưa phân loại bài.
- 8 sách ZH cũ còn dòng XML trong vi.md: người dùng tự bấm chạy lại.

### Git
- Chưa commit (audiobook_long, asr_check, manage_voice, suggest_music, test_pause_and_chunking, MainViewModel.cs, MainViewModel.Quality.cs, docs).


## 2026-12-11 — lần 19: QA bản dịch (chữ Hán sót, ghi chú dịch lọt vào sách)

### Đã làm
- Quét dữ liệu thật: `vi.md` của 不畏将来 (207 dòng còn Hán), 你所谓的稳定 (1666 dòng còn Hán + 69 dòng "Dịch:/Chọn:" lọt vào sách), 我在豪门 (266 dòng Hán, chunk lệch dòng) → các bản dịch này chưa đạt, tạo lại EPUB/audio từ chunk hiện có SẼ KHÔNG sửa được; cần dịch lại chunk lỗi.
- `qa/batch_qa.py check_chunk`: thêm cờ "còn > 4 chữ Hán" và "ghi chú dịch lọt vào bản dịch". Chạy trên `working/progress`: 不畏将来 20/56 chunk, 你所谓的稳定 47/64, 我在豪门 52/76 (chủ yếu lệch dòng, sẵn có), 且以情深 1, 有多想要 1, 做一个刚刚好(晚情) 1 chunk; you-duo-xiang-yao 28/32 chunk rỗng (chưa dịch).
- `qa/glossary_qa.py`: thêm `kiem_tra_ghi_chu_dich_lot` (báo cáo + tính là lỗi). 133 test chung đạt.

- Desktop `RunPipelineAsync` (dịch bằng API): kết quả `RunBatchQaAsync` trước đây bị bỏ qua và bản dịch vừa nhận KHÔNG được kiểm → chunk lỗi (sót Hán/lặp/lệch dòng/ghi chú lọt) vẫn đi tới merge+EPUB, chỉ bị phát hiện ở lần chạy sau. Nay `GetTranslationIssue` (mojibake, sót Hán, lặp, ghi chú dịch lọt, lệch dòng) dùng chung cho bản có sẵn và bản mới nhận; chunk lỗi vào vòng 2, sau 2 vòng vẫn lỗi thì giữ bản dịch + cảnh báo danh sách. `RepairBook` thêm tầng kiểm ghi chú lọt. +2 test desktop (83/83). Mã chết: `StartTranslateAsync`/`TranslateBookInAppAsync`, `MakeEpubAsync` (không gắn XAML).

### Còn dở
- Dịch lại các chunk bị cờ ở trên (chạy `python scripts\qa\batch_qa.py --progress-dir working\progress\<slug>` để lấy danh sách).

### Git
- Chưa commit.

