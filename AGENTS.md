# AGENTS.md — Quy tắc làm việc cho dự án "Translate Book"

Dự án dịch sách tiếng Anh/Trung → tiếng Việt. AI (chat) là engine dịch.

## Ngôn ngữ giao tiếp
- Trả lời bằng **tiếng Việt** (trừ khi người dùng dùng ngôn ngữ khác).

## 🧠 BỘ NHỚ PHIÊN (session memory) — BẮT BUỘC
- **ĐẦU PHIÊN** (trước khi làm bất kỳ việc gì khác): đọc và nắm bắt:
  - `docs/STATE.md` — trạng thái sống (cuốn sách, việc đang làm, còn nợ, quyết định gần đây).
  - 2 entry CUỐI của `docs/session_log.md` — việc gần nhất đã làm / còn dở.
- **CUỐI PHIÊN / KHI XONG MỘT NHIỆM VỤ QUAN TRỌNG**:
  - Cập nhật `docs/STATE.md` (giai đoạn sách, đang làm, còn nợ, quyết định).
  - Thêm 1 entry mới vào CUỐI `docs/session_log.md` (ngày, đã làm, file đổi, còn dở, git).
- Ràng buộc git: 2 file này **CÓ commit** (thuộc phạm vi docs — không chứa sản phẩm; không bỏ vào .gitignore).
- Command hỗ trợ: `/start` (đọc + tóm tắt trạng thái), `/done` (nhắc ghi bộ nhớ + rotate log + đề xuất commit), `/dich` (chỉ DỊCH sách — extract → dịch → merge → EPUB), `/audio` (chỉ tạo AUDIO cho sách đã dịch — nhạc nền AI theo nội dung), `/dich_audio` (dịch + audio trong 1 lệnh). Các lệnh nằm ở `.commandcode/commands/` (Command Code) + `.opencode/command/` (opencode legacy).
- **Rotate session log tự động**: `docs/session_log.md` không tự xoá — khi > 100KB, chạy `python scripts\rotate_session_log.py` (trong `/done`) để dời entry cũ > 3 tháng vào `docs/session_log_archive/<YYYY-MM>.md`, file chính giữ gần nhất.
- **CUỐI PHIÊN: chạy `python scripts\verify_memory.py`** để kiểm tra STATE.md + session_log đã đồng bộ chưa (báo nếu thiếu entry hôm nay / sách mới chưa nhắc / session_log cần rotate). Sửa các cảnh báo trước khi kết thúc.
- Nguyên tắc: agent PHẢI tự đọc bộ nhớ khi bắt đầu — KHÔNG chờ người dùng nhắc.

## GIT — QUY TẮC BẮT BUỘC
- **KHÔNG BAO GIỜ tự động push** lên GitHub (bất kỳ nhánh nào) **trừ khi người dùng ra lệnh rõ ràng**.
- **KHÔNG tự commit** trừ khi được người dùng yêu cầu hoặc đồng ý rõ ràng.
- Khi commit:
  - Kiểm tra `git status --short`, `git branch --show-current`, `git diff --stat` trước.
  - Tạo commit message có cấu trúc, nhiều dòng, phân loại theo emoji:
    - `✨ feat:` — tính năng/script mới
    - `🐛 fix:` — sửa lỗi
    - `📝 docs:` — tài liệu (README, AGENTS...)
    - `🔧 config:` — cấu hình (opencode, env...)
    - `♻️ refactor:` — tái cấu trúc
    - `✅ test:` — test
    - `🗑️ chore:` — việc lặt vặt khác
  - Định dạng message:
    ```
    ✨ feat(scope): tóm tắt ngắn về thay đổi

    - scripts/ten-file.py: mô tả ngắn
    - glossary/ten-sach.csv: mô tả ngắn

    📌 N file thay đổi: +X dòng thêm, -Y dòng xóa
    ```
  - **In message ra cho người dùng duyệt trước khi commit**; chỉ commit sau khi được đồng ý.
- Kiểm tra nhánh hiện tại TRƯỚC khi commit — tránh commit nhầm vào `main` hoặc nhánh feature.
- Có sẵn các command trong `.opencode/command/`:
  - `new-branch` — tạo nhánh feature mới từ main
  - `push-branch` — push lên một nhánh do người dùng chọn (có bước xác nhận nhánh)
  - `push-main` — gộp nhánh hiện tại vào main rồi push (chỉ dùng khi được lệnh)
  - `dich` — tự động dịch trọn một cuốn sách: chỉ cần file PDF/EPUB trong `input/`, lệnh chạy toàn bộ pipeline (extract → QC → detect lang → chunk → glossary → skeleton → dịch bằng AI chat → QA → merge → EPUB → audiobook) rồi trả kết quả trong `output/<slug>/`. Nếu sách đã có chunk/progress thì dịch tiếp phần còn thiếu. Người dùng không phải làm bước thủ công nào. **BƯỚC CUỐI CÙNG (bắt buộc): chạy `python scripts\manage_input.py` để cập nhật `input/`** — file sách chuyển vào `input\chua-lam\` (chưa làm) / `input\da-dich\` (đã dịch) / `input\da-audio\` (đã dịch + audio), để người dùng nhìn input là biết sách xử lý đến đâu.

## VÒNG LẶP DỊCH SÁCH (pipeline)
1. **Extract**: `scripts/pipeline/run_pipeline.py` (MinerU cho PDF — **MinerU 4.x** trong `working/venv-mineru4` qua `mineru-kit parse`, mặc định `--tier standard` [flash/basic mất dấu câu ở PDF có chữ], có `--pages`; không có venv này thì rơi về 3.x `--legacy`; `scripts/extract/epub_extract.py` cho EPUB — mặc định khử lặp mức câu `>= 300` ký tự: luôn giữ lần đầu và mọi câu mới ở đầu/giữa/cuối khối gộp, cắt phần đã xuất hiện trước đó, kèm chốt an toàn bắt buộc kiểm tập câu `>= 20` ký tự cấp chương + toàn sách và rollback giữ nguyên bản gốc nếu thiếu vào `extract_warnings.json` [`dedup_rolled_back`]; có cờ `--keep-duplicates` và `--dedup-report-only`) → `working/extracted/<slug>/raw.md`
2. **QC**: `scripts/process/post_extract_qc.py` (cảnh báo lỗi định dạng, mojibake và khối lặp dài `>= 300` ký tự qua `kiem_tra_khoi_lap`)
3. **Detect lang** + **OpenCC t2s** (nếu zh-Hant)
4. **Chunk**: `scripts/process/chunk_text.py` strategy smart (ZH: min 1500/max 3000 chữ)
5. **Glossary**: `scripts/process/generate_glossary.py` → CSV `glossary/<slug>.csv` (bước trung gian). **Chạy `python scripts\process\merge_glossary.py --book <slug> --author <author> [--genre <genre>]`** để gộp vào **`glossary/master.csv`** (file trung tâm duy nhất, cột `source,target,type,note,book,author,genre`). **Ngay sau khi gộp xong: XÓA file trung gian `glossary/<slug>.csv`** (merge_glossary.py tự xóa), giữ thư mục `glossary/` luôn tối giản và sạch sẽ (chỉ chứa `master.csv` và `_template.*`). Master **tự tách** thành `master_001.csv`, ... khi phình (>300 dòng) — `glossary_lib.py` tự gộp khi đọc. Mọi script (QA, translate, pipeline) tự lọc từ master theo slug qua `filter_for_book()` — **không cần file per-book**. Khi cần dọn: `--normalize` (dedupe) / `--check` / `--info`. Nếu master chưa có, gộp lần đầu bằng `python scripts\common\build_master.py`.
6. **Skeleton trilingual**: `scripts/translate/init_trilingual_skeleton.py --chunks-dir ... --progress-dir ...` → progress JSON `{chunk_id, total_chunks, chapter, source_text, translated_text, word_count_source, word_count_translated, mode:'trilingual', original_text, pinyin_text}`
7. **Dịch**: subagent dịch `original_text` dòng-đối-dòng sang `translated_text` (số dòng BẰNG nhau), giữ heading `#`/`##`, giữ nguyên dòng `![...]` ảnh, bỏ `///` OCR dư, dùng glossary, `translated_at="2026-07-31T00:00:00"`, ghi `json.dumps(ensure_ascii=False, indent=2)` utf-8. (KHÔNG dùng Local AI — chất lượng kém, đã bỏ.)
8. **QA**: tạo `working/qa/<slug>/vi_only.md` (nối `translated_text`) → `scripts/qa/glossary_qa.py` (kiểm tra Hán sót <5%, thuật ngữ, mojibake, dòng lặp)
9. **Merge**: `scripts/output/merge_chunks.py --format trilingual --force` → `output/books/<tên-sách-gốc>/final/tamngu.md` (thư mục output = tên file input, có `metadata.json`; chi tiết xem `.opencode/command/dich.md`; `merge_chunks.py` tự động chặn/cắt chunk trùng `source_text` hoặc gối đầu). Đồng thời sao chép `working/extracted/<slug>/raw.md` vào `output/books/<tên-sách-gốc>/final/raw.md` để lưu trữ trọn vẹn bản gốc cùng với `vi.md`/`tamngu.md`.
   - **Kiểm lặp bắt buộc sau Merge, trước EPUB/Audio**: chạy `python scripts\qa\find_duplicate_passages.py --book <slug>` (xuất `working/qa/duplicate_passages.md`) để phát hiện khối lặp dài (≥ 300 ký tự) trong `final/vi.md`/`tamngu.md` trước khi đóng gói EPUB hoặc tạo audio.
10. **EPUB**: `scripts/output/make_epub.py` (cần pandoc; làm sạch trên bộ nhớ + file tạm cạnh input rồi đưa cho pandoc, **không sửa file đầu vào**, giữ cân bằng cặp thẻ `<div>`) → **chỉ 1 file `<tên-sách-input>.epub` ở gốc** thư mục output; **KHÔNG tạo** `final/*.epub`/`trilingual.epub`. Sách ZH **bắt buộc nhúng font** Noto Serif SC (tránh Calibre hiện `?`). `make_epub.py` tự nhúng khi nội dung có chữ Hán (`--embed-font auto|none|<file.ttf>`), tự bỏ tiêu đề kỹ thuật `## [N] x.html` / `## Trang NNN`, bỏ khối tiêu đề đầu file và nâng cấp tiêu đề để mỗi chương thành 1 file + mục lục chương thật. Chi tiết + checklist bắt buộc xem `.opencode/command/dich.md` mục J/K.
11. **Audiobook** (sách ZH): Clone giọng từ audiobook mẫu → VieNeu-TTS v3 Turbo → tạo audio từ `output/books/<tên-sách-gốc>/final/vi.md` (bản dịch thuần Việt)
12. **Cập nhật input/ (BẮT BUỘC)**: `python scripts\manage_input.py` — di chuyển file nguồn vào `input\da-dich\` (đã dịch) hoặc `input\da-audio\` (đã dịch + audio) để người dùng biết trạng thái.

## BƯỚC 11 — TẠO AUDIOBOOK (VieNeu-TTS v3 Turbo 3.8.6)

### Pipeline
1. **Trích & chọn reference audio**: `manage_voice.py extract` — lấy 3–8s giọng đọc sạch từ file audiobook mẫu (cảnh báo nếu < 3s hoặc > 8s sau khi cắt khoảng lặng 2 đầu giống `VieNeu 3.8.6`), save WAV + metadata vào `core/voices/`.
   - Dùng `--separate` để tách stem `vocals` bằng **Demucs** (`htdemucs`) trước khi cắt (ghi `"clean": true, "separated": "demucs"` vào JSON).
   - Dùng `--auto` (VAD) hoặc `--auto-best N` (mặc định 6: sinh thử câu chuẩn cho N đoạn ứng viên, chấm điểm `speaker_emb` cosine + `(1 - CER)` và lưu đoạn tốt nhất, xuất mẫu nghe vào `output/samples/voice_candidates/`). **Không tự động `set-active`** nếu người dùng chưa nghe xác nhận.
   - `validate_reference` kiểm tra duration + `effective_duration` (ngưỡng 3–8s sau trim khoảng lặng), sample rate, peak, SNR ước lượng, tỷ lệ clipping, khoảng lặng và cảnh báo nghi lẫn nhạc nền; `configure_vieneu_logging()` hiển thị cảnh báo từ logger `Vieneu` ra CLI.
2. **Clone giọng & cache enrollment**: `enroll_or_load_voice` dùng `tts.add_voice(..., denoise=...)` + `tts.save_voices(...)` lưu speaker embedding (192-d x-vector) + MOSS code tokens vào `working/voices_cache/` theo hash WAV + cờ denoise + `vieneu_version` (tự vô hiệu hoá cache 3.4.0 cũ vốn dính lỗi đệm frame #198).
   - Cờ `--ref-denoise {auto,on,off}` (mặc định `auto` = bật denoise nếu metadata voice không có `"clean": true`).
3. **Chuẩn hoá & phát âm văn bản (đúng 1 lần trước chunking)**: `prepare_text_for_tts` chạy tuần tự:
   - `normalize_for_tts()` — xóa ký tự Unicode nguy hiểm (zero-width, bidi, BOM), decode HTML entities (`&amp;→&`), giới hạn ký tự lặp (`!!!!!→!!!`), gộp whitespace.
   - `apply_pronunciation()` — áp dụng cho các mục chuỗi `"từ": "cách đọc"`, đúng 1 lần, longest-key-first, giữ nguyên hoa/thường (`key` có chữ HOA khớp phân biệt hoa/thường; `key` toàn thường khớp không phân biệt). Thứ tự ưu tiên: inline `[[term|replacement]]` > per-book `working/profile/<slug>-pronunciation.json` > `--pronounce-json` > `DEFAULT_PRONOUNCE`.
   - **`phoneme_dict` (VieNeu 3.8.6, PR #231)**: Trong `working/profile/<slug>-pronunciation.json` hoặc `--pronounce-json`, có thể viết mục mức âm vị dạng `{"từ": {"phoneme": "<chuỗi IPA>"}}` (thay nguyên từ, không phân biệt hoa/thường, không cắn vào giữa từ). Kiểm tra phoneme đầu ra bằng `pronunciation.py --show-phonemes "câu" [--slug ...]`.
   - `normalize_by_sea_g2p()` — bộ chuẩn hoá số/ngày/tiền/%/La Mã/viết tắt duy nhất (bảo vệ emotion tags).
   - Chặn & cảnh báo ký tự Hán/Kana/Pinyin có dấu còn sót trước TTS (`filter_foreign_text`), in tổng số cuối lần chạy.
4. **Smart chunk**: Chia text ≤280 ký tự/đoạn (`MAX_CHARS = 280`, trần cứng `TTS_MAX_CHARS = 320`), ưu tiên tách tại sentence-end (`.!?…。！？`), abbreviation-aware (`Mr.`, `Dr.`, `ks.`, `ts.`, `v.v.`, `TS.`, `PGS.`), CJK-aware, merge unspeakable chunks.
5. **Generate**: `tts.infer` / `tts.infer_batch` (GPU dùng CUDA graph trên VieNeu 3.8.6, truyền `phoneme_dict`). **Lưu ý**: VieNeu v3 Turbo đã deprecated tham số `style` — phong cách đọc phụ thuộc hoàn toàn vào giọng mẫu (`active.wav`). Checkpoint theo chunk (`_audio_cache_signature` gồm text, tham số sampling, `ref_denoise`, `ref_sha256`, `vieneu_version`, `phoneme_dict`), retry 3 lần.
6. **Tự kiểm ASR QA & quét lại MP3**: Cờ `--asr-check` (mặc định TẮT), `--asr-cer-max 0.15`, `--asr-retries 2`, `--spk-sim-min 0.70`. Dùng `faster-whisper` (`large-v3` GPU / `small` CPU) + cosine `speaker_emb` kiểm từng chunk sau batch; bắt thêm lặp n-gram 3–6 từ (`lặp cụm từ`). Chế độ `--scan` / `--scan-all` **ưu tiên dùng sidecar `chXX.chunks.json`** nếu có (dùng văn bản & timestamp thật, bỏ qua căn chỉnh toàn cục); với MP3 cũ không có sidecar thì quét cửa sổ 30s chồng lấn 4s + `SequenceMatcher`, tự động phân biệt:
   - **`text_mismatch`** (tỷ lệ độ dài ngoài `0.7–1.4`, độ giống < 0.6, hoặc > 20% đoạn rỗng — loại khỏi CER/gợi ý tạo lại; thử tìm `mapped_to=chYY` nếu lệch mục lục),
   - **`text_changed`** (`vi.md` mới hơn MP3 với `similarity` trong `[0.55, 0.80)` — đổi văn phong cùng nguyên tác; loại khỏi CER đọc thật, vẫn giữ cảnh báo `lặp cụm từ` đã xác nhận),
   - **`alignment_collapse`** (một đoạn bị dồn > 5× thời lượng kỳ vọng hoặc > 120s — tách riêng khoảng thời gian để nghe kiểm, không gán CER nghìn % hay lặp cụm từ),
   - **`scan_artifact`** (đoạn trước đó bị báo nặng do cửa sổ 30s, khi nghe xác nhận cục bộ `[prev_start-2s, next_end+2s]` với `vad_filter=False` đã đọc đúng bình thường; loại khỏi CER và gợi ý tạo lại — lượt xác nhận mặc định BẬT trong `--scan`, tắt bằng `--no-confirm`),
   - **`asr_gap`** (ASR bỏ sót vùng có năng lượng giọng nói — không tính vào CER đọc thật),
   - **lỗi đọc thật** (`lặp` / `nuốt chữ` / `sai chữ`; phân mức `nặng` đã xác nhận `confirmed=True` / `nhẹ` / `chỉ nghe kiểm`; chỉ chương có lỗi nặng `confirmed=True` mới tính vào `Chương gợi ý tạo lại`).
   Xuất `working/qa_audio/<slug>/chXX.json`, `summary.md` và `_all_books.md`. Có thể chạy bù lượt xác nhận trên JSON sẵn có bằng `--confirm-only` / `--confirm-all`.
7. **LoRA fine-tune (đang chờ xác nhận nguồn audio từ người dùng)**: Quy trình tham khảo `working/lora/VieNeu-TTS/finetune/README.md` (`working/venv-lora` riêng → `build_lora_dataset.py` → `prepare_dataset.py` → `train_lora.py --merge` → `make_voice.py` → `--model-dir` trong `audiobook_long.py`, hiện chưa chạy train vì chờ chọn file nguồn).
8. **Join, MP3 & Sidecar**: `np.concatenate` + micro edge fade + khoảng nghỉ theo loại ranh giới (`gap_after_chunk`: tiêu đề 1.2s > hết đoạn 0.9s > hết câu 0.5s > cắt giữa câu 0.3s; tiêu đề luôn là chunk riêng kết bằng dấu chấm, không gộp chunk qua ranh giới đoạn — `smart_chunk(paragraph_aware=True)`) + chuẩn hoá độ to MP3 bằng ffmpeg `loudnorm` hai lượt (mục tiêu -19 LUFS, trần -1.5 dBTP, tắt bằng `--no-loudnorm`) → ghi đồng thời sidecar **`chXX.chunks.json`** (`vi_md_sha256`, `chapter_title`, `{chunk_id, text_after_prepare, start_s, end_s}`, `vieneu_version`, `voice`, `ref_sha256`) → master normalize (0.92) + fade → trộn nhạc nền (`--music-auto --music-volume 0.15`) → MP3 128kbps kèm ID3/cover.

### Scripts
- `scripts/audiobook/manage_voice.py` — Quản lý reference audio: `extract` (`--auto`, `--separate`, `--auto-best N`, `--gpu`), `list`/`info`/`delete`/`set-active`/`active`, `preview` (`--ref-denoise`), `validate_reference` (3–8s sau trim, SNR/clipping/silence/nhạc nền), cache enrollment (`enroll_or_load_voice`).
- `scripts/audiobook/audiobook_long.py` — Tạo audio từ `vi.md`: `--first`/`--chapter N`/`--sample`/`--force`/`--voice NAME`/`--ref-denoise {auto,on,off}`/`--asr-check`/`--asr-cer-max`/`--asr-retries`/`--spk-sim-min`/`--temperature`/`--top-k`/`--bitrate`/`--no-read-titles`/`--keep-wav`/`--merge`/`--out-dir`. Xuất kèm sidecar `chXX.chunks.json`. **Chuẩn GPU (3.8.6 CUDA graph)**: `--gpu --batch-size 32 --music-auto --music-volume 0.15 --temperature 0.3 --top-k 10` (RTF ~0.028, VRAM đỉnh 1.43 GB trên RTX 3060; default `--batch-size` = 32).
- `scripts/audiobook/asr_check.py` — ASR QA dùng `faster-whisper`: `check_chunk()`, `detect_phrase_repetition()`, `merge_window_words()`, `load_chapter_sidecar()`, `confirm_chunk_window()`, `detect_chapter_text_mismatch()`, quét MP3 (`--slug <slug> --scan [--audio-dir ...] [--no-confirm]`, `--scan-all [--has-audio-only] [--force-rescan]`, `--confirm-only`, `--confirm-all`, `--fix-metadata [--yes]`) xuất `working/qa_audio/<slug>/chXX.json`, `summary.md` và `working/qa_audio/_all_books.md`.
- `scripts/qa/find_duplicate_passages.py` — Phát hiện khối lặp dài ≥ 300 ký tự trong `final/vi.md`/`tamngu.md` (`--book <slug> | --all [--draft-dedup]`), xuất `working/qa/duplicate_passages.md`.
- `scripts/audiobook/build_pronunciation.py` — Đọc `glossary/master.csv` qua `filter_for_book()` sinh nháp `working/profile/<slug>-pronunciation.json` (merge an toàn, không ghi đè mục người dùng đã sửa).
- `scripts/audiobook/ab_pronounce.py` — A/B test so sánh `DEFAULT_PRONOUNCE` với En–Vi tự động của VieNeu 3.8.6, xuất mẫu MP3 + `report.md` vào `output/samples/ab_pronounce/`.
- `scripts/audiobook/text_normalize.py` — Text normalization trước TTS (pure function, idempotent).
- `scripts/audiobook/pronunciation.py` — Quản lý `DEFAULT_PRONOUNCE`, `apply_pronunciation`, `load_phoneme_overrides`, CLI `--show-phonemes`.

### Env
- venv: `working/venv-vieneu/` (Python 3.11, `vieneu 3.8.7` (nâng 08/12/2026; rollback bằng `working/tmp/venv-vieneu-freeze-before-3.8.7.txt`), `torch 2.13.0+cu126`, `transformers 5.15.0`, `sea-g2p`, `demucs`, `faster-whisper`, `pytest`; cài bằng `pip install -U "vieneu==3.8.6"` không kèm `[cuda]` để tránh hạ `torch==2.8.0`; rollback bằng `working/tmp/venv-vieneu-freeze-before.txt`).
- Chạy GPU: `--gpu --batch-size 32` (RTF ~0.028). CPU (ONNX Runtime) chỉ dùng khi không có GPU (không chạy được LoRA merge).
- 14 preset voices, emotion tags (`[cười]`/`[thở dài]`/`[hắng giọng]`); phong cách đọc đi theo giọng mẫu (`style` đã deprecated trên v3 Turbo).
- Voice clone cần 3–8s reference audio sạch.

### Output
- `output/books/<slug>/audiobook/ch01.mp3` — audio chapter (MP3 128kbps, ~10MB/chapter, kèm metadata title/album)
- `output/books/<slug>/final/vi.md` — bản dịch thuần Việt (từ bước 9 Merge)
- `output/books/<slug>/final/tamngu.md` — bản tam ngữ
- `output/books/<slug>/final/raw.md` — bản gốc nguyên tác (sao chép từ working/extracted/<slug>/raw.md)
- `output/books/<slug>/<tên-sách-input>.epub` — **1 file EPUB duy nhất ở gốc** (tên theo file input, sách ZH nhúng font Noto Serif SC). KHÔNG tạo `final/*.epub` / `trilingual.epub`.
- `output/books/<slug>/images/` — ảnh từ EPUB
- Progress: `working/progress_audio/<slug>.json`
- Chunk cache để resume: `working/progress_audio/chunks/<slug>/` (tự xóa sau khi chapter xong)

## CẤU TRÚC THƯ MỤC QUAN TRỌNG
- `input/` — file gốc PDF/EPUB, **KHÔNG commit**. Chia 3 thư mục con theo trạng thái (tự động bởi `scripts/manage_input.py`): `chua-lam/` (chưa làm — **bỏ sách mới vào đây**), `da-dich/` (đã dịch, chưa audio), `da-audio/` (đã dịch + audio). Có `README.md` giải thích.
- `output/books/` — sản phẩm, **KHÔNG commit**. Thư mục đặt tên theo **tên sách gốc** (tên file input); mỗi thư mục có `metadata.json` ghi `{"slug": "<slug-nội-bộ>", "title": "...", "source_file": "..."}`. Slug nội bộ dùng cho `working/progress`, `working/chunks`, `glossary`, `progress_audio`. **Rule EPUB: mỗi cuốn CHỈ 1 file `.epub` ở gốc, tên = tên file input** (`<tên-sách-input>.epub`) — KHÔNG tạo `final/*.epub` hay `trilingual.epub` (tamngu/vi chỉ cần `.md` trong `final/`). Sách ZH phải nhúng font Noto Serif SC.
- `working/extracted/`, `working/chunks/`, `working/qa/` — **KHÔNG commit**
- `working/profile/<slug>.md` — hồ sơ văn chương per-book (giọng văn, xưng hô, đoạn mẫu "láng"), tạo ở bước F2 và ĐỌC khi dịch mỗi chunk — **KHÔNG commit** (sản phẩm)
- `working/progress/<slug>/` — chunk đã dịch, **KHÔNG commit** (sản phẩm trung gian)
- `working/progress_audio/` — progress + cache audiobook, **KHÔNG commit** (sản phẩm)
- `working/tmp/` — nơi duy nhất để file nháp/thử nghiệm tạm thời, **KHÔNG commit**
- `working/_archive/` — nơi lưu trữ tạm các file/thư mục dọn dẹp (kèm `MANIFEST.md` để `--restore` trước khi xoá hẳn), **KHÔNG commit**
- `working/venv-vieneu/` — venv VieNeu-TTS, **KHÔNG commit**
- Định kỳ chạy `.venv\Scripts\python.exe scripts\tidy_workspace.py --plan` để kiểm kê và gom file nháp vào `working/_archive/` (không xoá vĩnh viễn).
- `glossary/` — glossary cuốn, **KHÔNG commit** (sản phẩm)
- `output/` — toàn bộ sản phẩm (final/*.md, ảnh, audiobook, epub), **KHÔNG commit**; giữ local/Drive
- `output/samples/` — test samples, **KHÔNG commit**
- `core/` — audio mẫu + reference voices dùng chung, **KHÔNG commit**
- `core/voices/` — reference audio đã extract (WAV + JSON metadata), **KHÔNG commit**
- Scripts và unit test chính (`pytest tests --ignore=tests/audiobook`, gồm `test_epub_extract_dedup.py`, `test_make_epub.py`, ...) chạy bằng `.venv\Scripts\python.exe` (Python 3.11)
- Audiobook scripts và `pytest tests/audiobook` chạy bằng `working/venv-vieneu\Scripts\python.exe`

## MÔI TRƯỜNG
- Windows / PowerShell 5.1. Không dùng `&&`; dùng `;` và `if ($?)`.
- Console mặc định cp1252 — khi in ký tự không-ASCII từ Python cần `sys.stdout.reconfigure(encoding='utf-8')`.
- pandoc tại `C:\Users\Admin\AppData\Local\Pandoc\pandoc.exe`.

## GIAO DIỆN DESKTOP (`desktop/`, WPF `net8.0-windows`)
- **Cấu trúc trang**:
  - `BooksPage` (Sách): quản lý `input/` và `output/books/`, dịch toàn bộ / dịch test chương / dịch bù chunk thiếu, xem preview EPUB/MD, hiển thị chip cảnh báo (`Văn bản mới hơn audio`, `Có đoạn lặp`, `Metadata lệch` + nút Sửa).
  - `AudioPage` (Audiobook): cấu hình VieNeu-TTS v3 Turbo (mặc định `--gpu --batch-size 32 --ref-denoise auto`, hỗ trợ `--asr-check`, `--asr-cer-max`, `--asr-retries`, `--out-dir`, tự phát hiện `--model-dir`), quản lý giọng đọc theo `core/voices/active.json`.
  - `QualityPage` (Chất lượng): đọc báo cáo ASR QA (`working/qa_audio/<slug>/chXX.json`) và `working/qa/duplicate_passages.md`, phát MP3 tại mốc giây lỗi, tạo lại chương (`--chapter N --force`), chạy `--scan --gpu`, `--confirm-only --gpu` và `find_duplicate_passages.py` (chỉ đọc + gọi script có sẵn).
  - `ApiPage` (Cài đặt): cấu hình provider API dịch thuật & kiểm tra kết nối (gửi key qua header `x-goog-api-key`, che key trong log/lỗi).
  - Bảng Realtime Console (`MainWindow`): gom lô 100ms, lọc từ khóa & mức (`Tất cả`/`Info`/`Cảnh báo`/`Lỗi`), `Chép lỗi`, `Lưu log` (giữ 20 file gần nhất trong `%LOCALAPPDATA%\TranslateBook\logs\`), tạm dừng tự cuộn + nút `Xuống cuối`.
- **Build & Test**:
  - Build Debug/Release: `dotnet build desktop/TranslateBook.csproj -c Debug` (hoặc `-c Release`) — yêu cầu 0 lỗi, 0 cảnh báo mới.
  - Unit tests (`desktop.Tests/`): `dotnet test desktop.Tests/TranslateBook.Tests.csproj`.
- **Xác định gốc dự án (`ProjectHelper`)**: đi ngược lên tìm thư mục chứa đồng thời `AGENTS.md` và `scripts/`, hoặc đặt biến môi trường `TRANSLATE_BOOK_ROOT=<đường-dẫn-repo>`.
- **Lưu ý bảo mật `config.json`**: `ConfigService` hỗ trợ giải mã DPAPI (`dpapi:...`) và ghi file nguyên tử, nhưng hiện mặc định vẫn ghi `ApiKey` plaintext vào `~/.translate_book/config.json` vì `scripts/audiobook/suggest_music.py` đang đọc trực tiếp file này khi chạy `--music-auto`.
