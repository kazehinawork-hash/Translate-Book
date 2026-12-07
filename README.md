# Translate Book — Dự án dịch tài liệu EN/ZH → VI

> Hệ thống dịch tài liệu tiếng Anh và tiếng Trung sang tiếng Việt, tích hợp AI (qua chat) làm engine dịch chính.

---

## 🚀 Cách nhanh nhất cho người mới

1. **Cài đặt 1 lần**: Cài [Python](https://www.python.org/downloads/) (tick ✅ *Add to PATH*) và [Git](https://git-scm.com/download/win), rồi chạy `.git\setup.bat` — chờ script tự tạo venv + cài packages.
2. **Copy file PDF/EPUB vào `input\`**.
3. **Mở Command Code (hoặc opencode), gõ `/dich`** và chọn file → pipeline (extract → QC → detect ngôn ngữ → chunk → glossary → dịch → QA → merge → EPUB) tự chạy hoàn toàn, kết quả ở `output/books/<slug>/`. Sách dịch dở thì chạy lại `/dich` để dịch tiếp phần còn thiếu.

Không cần nhớ lệnh, không cần biết PowerShell. (*Sách scan cần thêm `pip install -U mineru; mineru-models-download`.*)

---

## 📚 Tài liệu

- **[AGENTS.md](./AGENTS.md)** — Quy tắc làm việc cho AI (pipeline đầy đủ, quy tắc git, **bộ nhớ phiên**, cấu trúc thư mục, bước audiobook)
- **[docs/STATE.md](./docs/STATE.md)** — Trạng thái sống của dự án (cuốn sách, việc đang làm, còn nợ, quyết định) — agent đọc/ghi mỗi phiên
- **[docs/session_log.md](./docs/session_log.md)** — Nhật ký phiên (append-only) — xem việc gần nhất đã làm/còn dở

---

## 🛠 Cách dùng cho người quen tech (Workflow mới)

### Setup

```bash
cd <PROJECT_ROOT>
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

**Yêu cầu ngoài:** Cài [pandoc](https://pandoc.org/installing.html) (dùng để tạo EPUB tự động).
Không bắt buộc nếu bạn không cần EPUB — script vẫn chạy bình thường, file .md vẫn được tạo.

### Interactive mode (KHUYẾN NGHỊ) — tự động lặp

```bash
# Một lệnh duy nhất: prompt → đợi dịch → save → commit → next
python scripts/translate/translate_helper.py --interactive \
    --chunks-dir "working/chunks/mybook" \
    --progress-dir "working/progress/mybook" \
    --glossary "glossary/mybook.csv" \
    --source-lang English --target-lang Vietnamese \
    --auto-commit
```

### Hoặc dùng pipeline scripts riêng:

```bash
# Pipeline đầy đủ (tự động extract → chunk → glossary prompt)
python scripts/pipeline/run_pipeline.py --book "MyBook" --input "input/mybook.pdf" --lang en

# Agent dịch từng chunk:
python scripts/translate/translate_helper.py --interactive --chunks-dir "working/chunks/mybook" --progress-dir "working/progress/mybook" --glossary "glossary/mybook.csv"

# QA và Merge tự động:
python scripts/pipeline/run_pipeline.py --book "MyBook" --from-step 5
```

> Dùng `run_pipeline.py` cho trải nghiệm tốt nhất để tự động hóa toàn bộ quá trình.

**Chạy pipeline đầy đủ — tự động chọn định dạng theo ngôn ngữ:**

```bash
# Một lệnh duy nhất — không cần nhớ thêm flag nào
python scripts/pipeline/run_pipeline.py --input "input/sach.pdf" --book "Ten Sach" --lang auto

# Kết quả:
#   - Sách ZH → output/books/ten-sach/final/tamngu.md (tam ngữ ZH/Pinyin/VI)
#              → output/books/ten-sach/trilingual.epub (tự động, nếu có pandoc)
#   - Sách EN → output/books/ten-sach/final/vi.md (thuần Việt)
#              → output/books/ten-sach/final/vi.epub (tự động, nếu có pandoc)
```

**Workflow tổng quan:**

```
Bước 1: Extract   → scripts/extract/mineru_extract.py (PDF/ảnh) hoặc scripts/extract/epub_extract.py (EPUB, khử lặp mức câu + chốt an toàn)
Bước 2: Chunk     → scripts/process/chunk_text.py (smart chunking, JSON output)
Bước 3: Glossary  → scripts/process/generate_glossary.py → hợp nhất vào glossary/master.csv qua merge_glossary.py
Bước 4: Translate → Agent đọc batch manifest + master glossary → ghi từng chunk vào working/progress/
Bước 5: QA        → scripts/qa/glossary_qa.py & scripts/qa/find_duplicate_passages.py (chặn lặp >= 300 ký tự)
Bước 6: Merge     → scripts/output/merge_chunks.py (gộp + chặn trùng/gối đầu → output/books/<tên-sách>/final/)
Bước 7: EPUB      → scripts/output/make_epub.py (xử lý qua file tạm, pandoc → 1 file <tên-sách>.epub duy nhất)
Bước 8: Audiobook → scripts/audiobook/manage_voice.py + audiobook_long.py (VieNeu 3.8.6 GPU + sidecar) + asr_check.py (ASR QA)

Khi dịch bằng AI Agent, `batch_manifest.py` tạo batch 2–4 chunk theo chương tại `working/progress/<slug>/batches/`. Agent claim batch riêng, chạy `batch_qa.py`, rồi ghi từng progress JSON trước khi đánh dấu hoàn tất. Audiobook lưu checkpoint nguyên tử, fingerprint cả `vi.md` và chỉ dùng lại cache WAV khi fingerprint text/voice/tham số khớp. Sau khi tạo audio, chạy `audio_qa.py` để kiểm tra đủ chapter và chất lượng file.
```

---

## 🎧 Tạo Audiobook (VieNeu-TTS v3 Turbo 3.8.6)

Sau khi có bản dịch thuần Việt `output/books/<tên-sách-gốc>/final/vi.md`, có thể tạo audiobook bằng giọng clone:

```powershell
# 1. Clone giọng từ audiobook mẫu (3-8s sạch sau trim; hỗ trợ --separate Demucs & --auto-best)
working\venv-vieneu\Scripts\python.exe scripts\audiobook\manage_voice.py extract --name my_voice --source "<file.mp3>" --auto --separate
working\venv-vieneu\Scripts\python.exe scripts\audiobook\manage_voice.py set-active --name my_voice

# 2. Tạo audio trên GPU (CUDA graph 3.8.6, mặc định --batch-size 32, xuất kèm sidecar chXX.chunks.json)
working\venv-vieneu\Scripts\python.exe scripts\audiobook\audiobook_long.py --slug <slug> --first
working\venv-vieneu\Scripts\python.exe scripts\audiobook\audiobook_long.py --slug <slug> --gpu --batch-size 32 --music-auto --music-volume 0.15 --temperature 0.3 --top-k 10

# 3. Kiểm tra chất lượng bằng Whisper ASR QA + xác nhận cục bộ (không sửa MP3 gốc)
working\venv-vieneu\Scripts\python.exe scripts\audiobook\asr_check.py --slug <slug> --scan --gpu
working\venv-vieneu\Scripts\python.exe scripts\audiobook\asr_check.py --confirm-all --gpu
```

- **Môi trường audio**: `working/venv-vieneu/` (Python 3.11, `vieneu 3.8.6`, CUDA PyTorch, `sea-g2p`, `demucs`, `faster-whisper`).
- **Tính năng chính**: Hỗ trợ `phoneme_dict` mức âm vị (`working/profile/<slug>-pronunciation.json`), `ab_pronounce.py` thử phát âm, cache enrollment gắn `vieneu_version`, sidecar `chXX.chunks.json` để ASR QA đối chiếu từng đoạn (`text_mismatch`, `text_changed`, `alignment_collapse`, `scan_artifact`).

Xem hướng dẫn đầy đủ trong **[AGENTS.md](./AGENTS.md)** (Bước 11).

---

## 🖥 App desktop (C# WPF)

Thư mục `desktop/` chứa app Windows (C# WPF, .NET 8, giao diện **WPF-UI Fluent**) để duyệt/xem bản dịch:

- `Views/MainWindow.xaml` — cửa sổ chính: NavigationView trái (Sách / Audio / Cài đặt), **Realtime Log** dock bên phải (RichTextBox màu theo level, ô lọc, nút `</>` thu/mở)
- `Views/BooksPage.xaml` — danh sách sách tab Input (chưa dịch) / Output (đã dịch): card sách có avatar, stat tiles, progress; tab Output chỉ còn nút **Đọc thử**
- `Views/EpubPreviewWindow.xaml` — xem trước EPUB qua WebView2 (đọc tam ngữ / thuần Việt, kèm audio player nếu có audiobook), nút Đọc thử tự tìm file: `trilingual.epub` (ZH) → `final/vi.epub` (EN)
- `Views/AudioPage.xaml` — quản lý giọng VieNeu + tạo audiobook
- `Views/ApiPage.xaml` — cấu hình API dịch (provider/key/model)

Theme theo hệ thống (Dark/Light) qua WPF-UI `ThemesDictionary`. Chạy bằng Visual Studio / `dotnet run` từ `desktop/` (xem `desktop/TranslateBook.csproj`).

---

## ✅ Thành tựu — các cuốn sách đã hoàn thành

| STT | Slug | Tên sách | Ngôn ngữ gốc | Định dạng |
|-----|------|----------|:------------:|:---------:|
| 1 | `zuo-yi-ge-gang-gang-hao-de-nu-zi` | *Trở thành người phụ nữ vừa vặn* (做一个刚刚好的女子) — Khang Tĩnh Văn | ZH | EPUB + audiobook |
| 2 | `zuo-yi-ge-gang-gang-hao-de-nu-zi-3` | *Trở thành người phụ nữ vừa vặn — Tập 3* (做一个刚刚好的女子·第三卷) — Vi Dương | ZH | EPUB + audiobook |
| 3 | `zuo-yi-ge-you-feng-gu-de-nu-zi` | *Trở thành người phụ nữ có phong thái* (做一个有风骨的女子) — Vi Dương | ZH | EPUB + audiobook |
| 4 | `ban-co-nam-cho-ngoi` | *Bạn Có Năm Chỗ Ngồi* — Nguyễn Nhật Ánh | VI | audiobook |
| 5 | `la-nam-trong-la` | *Lá Nằm Trong Lá* — Nguyễn Nhật Ánh | VI | audiobook |
| 6 | `eu-bim-task-group-handbook-v2-1` | *EU BIM Task Group Handbook* (BIM/Twin Transition) — EU | EN | vi.md + vi.epub (audiobook tùy chọn) |

Mỗi cuốn gồm bản dịch Markdown (`output/books/<slug>/final/`), EPUB (tam ngữ sách ZH / thuần Việt sách EN), ảnh và audiobook MP3 — **giữ local/Drive, không đẩy lên git**.

---

## 🗂 Cấu trúc thư mục

```
Translate Book\
├── input\                    # Sách gốc PDF/EPUB (chua-lam\, da-dich\, da-audio\ — KHÔNG commit)
├── output\
│   ├── books\<tên-sách>\     # final\ (vi.md, tamngu.md, raw.md), <tên-sách>.epub, images\, audiobook\
│   └── samples\              # Mẫu nghe / benchmark / A-B phát âm (KHÔNG commit)
├── working\                  # Dữ liệu trung gian (KHÔNG commit)
│   ├── extracted\            # Markdown trích từ PDF/EPUB
│   ├── chunks\               # Chunk JSON
│   ├── profile\              # Hồ sơ văn chương & từ điển phát âm per-book
│   ├── progress\             # Chunk đã dịch + batches
│   ├── progress_audio\       # Tiến độ & chunk cache audiobook
│   ├── qa\                   # Báo cáo QA bản dịch & duplicate_passages.md
│   ├── qa_audio\             # Báo cáo ASR QA (_all_books.md, chXX.json)
│   ├── voices_cache\         # Cache speaker embedding VieNeu 3.8.6
│   ├── tmp\                  # File nháp / thử nghiệm tạm thời
│   ├── _archive\             # Lưu trữ file cũ khi dọn workspace (kèm MANIFEST.md)
│   ├── venv-vieneu\          # venv audiobook (VieNeu 3.8.6)
│   └── venv-ocr\             # venv OCR (nếu dùng)
├── glossary\                 # master.csv trung tâm (KHÔNG commit)
├── core\                     # Audio mẫu, nhạc nền, reference voices (KHÔNG commit)
├── desktop\                  # App desktop C# WPF (CÓ commit)
├── scripts\                  # Python scripts + tidy_workspace.py (CÓ commit)
├── tests\                    # Unit & integration tests (CÓ commit)
├── docs\                     # STATE.md + session_log.md (CÓ commit)
├── .commandcode\             # Lệnh /dich, /audio, /start, /done (CÓ commit)
├── .gitignore
├── README.md
└── AGENTS.md                 # Quy ước & quy trình chi tiết cho Agent
```

> **Chính sách git & dọn dẹp**: Repo chỉ lưu **code** (`scripts/`, `tests/`, `desktop/`, `docs/`, config). File nháp chỉ đặt trong `working/tmp/`; định kỳ chạy `.venv\Scripts\python.exe scripts\tidy_workspace.py --plan` để gom vào `working/_archive/`. Chi tiết xem **[AGENTS.md](./AGENTS.md)**.

---

## 📝 Ví dụ output tam ngữ

> Khi dịch sách tiếng Trung với `--trilingual`, Agent output 3-line blocks:

```
今天天气很好。
jīn tiān tiān qì hěn hǎo。
Hôm nay thời tiết rất đẹp。

我们去公园散步。
wǒ men qù gōng yuán sàn bù。
Chúng tôi đi dạo trong công viên。

我明天也要去。
wǒ míng tiān yě yào qù。
Ngày mai tôi cũng sẽ đi。
```

Dùng `scripts/output/merge_chunks.py --format trilingual` để gộp → `output/{book}_trilingual.md`.
Pipeline tự động chuyển sang `.epub` (có cấu trúc HTML + CSS riêng cho từng dòng) nếu có pandoc.

---

## 🛠 Công cụ chính

| Công cụ | Vai trò | Ghi chú |
|---------|---------|---------|
| **AI (chat)** | Engine dịch chính | Hỗ trợ EN→VI và ZH→VI trực tiếp |
| **MinerU** | Trích xuất/OCR PDF, DOCX, ảnh → Markdown | Tự loại header/footer, xử lý layout (KHÔNG hỗ trợ EPUB - dùng `epub_extract.py`) |
| **OpenCC** | Chuẩn hóa Phồn ↔ Giản thể | Deterministic, chính xác |
| **pysrt** | Xử lý SRT giữ timestamp/index | |
| **PaddleOCR** | OCR backup | Khi MinerU không đủ |
| **chunk_text.py** | Chunking với 4 strategy (smart/paragraph/line/fixed) | JSON output + neighbor context |
| **generate_glossary.py** | Tạo prompt để Agent sinh glossary CSV | Không gọi API |
| **translate_helper.py** | Hỗ trợ Agent dịch (interactive/prepare/save/status/next/auto-commit) | Interactive mode tự động lặp |
| **batch_manifest.py** | Điều phối batch Agent, claim/complete/fail/verify chunk | Ngăn trùng/sót khi dịch theo batch |
| **epub_extract.py** | Trích xuất EPUB sang Markdown | Lọc lặp mức câu `>= 300` ký tự giữ câu mới, chốt an toàn rollback |
| **merge_chunks.py** | Gộp chunk đã dịch → file hoàn chỉnh | Tự chặn chunk trùng/gối đầu, kiểm coverage |
| **find_duplicate_passages.py** | Kiểm lặp dài trước EPUB/Audio | Rà khối lặp `>= 300` ký tự trong `final/{vi,tamngu}.md` |
| **make_epub.py** | Đóng gói `.md` → `.epub` (pandoc) | Xử lý trên bộ nhớ + file tạm, không sửa file đầu vào |
| **asr_check.py** | Kiểm thử ASR audiobook (`faster-whisper`) | Dùng sidecar `chXX.chunks.json`, `--scan` + `--confirm-all` |
| **tidy_workspace.py** | Dọn gọn workspace có `--plan`/`--apply`/`--restore` | Lưu trữ vào `working/_archive/` kèm `MANIFEST.md` |
| **run_pipeline.py** | Orchestrator chính (--from-step/--to-step/--auto) | Script chạy toàn bộ pipeline tự động |
| **pandoc** | Chuyển .md → .epub với CSS tùy chỉnh | Cài từ https://pandoc.org/installing.html |
| **VieNeu-TTS v3 Turbo** | Tạo audiobook — clone giọng từ reference audio | CPU/ONNX, 48kHz, 14 giọng preset, voice cloning 3-8s |
| **manage_voice.py** | Quản lý reference voice: extract (VAD auto), list/info/delete/set-active | `scripts/audiobook/` |
| **audiobook_long.py** | Tạo audiobook toàn cuốn từ `final/vi.md`: detect chương, smart chunk, resume, cache fingerprint, auto MP3 | `scripts/audiobook/` |
| **batch_qa.py** | QA nhanh progress theo batch: rỗng, marker lỗi, alignment tam ngữ | `scripts/qa/` |
| **audio_qa.py** | QA coverage audiobook, WAV/MP3, duration, sample rate và clipping | Báo cáo `working/qa/<slug>/audio-report.json` |
| **add_pinyin.py** | Sinh pinyin từ Hán tự (cấp câu) | JSON output, xử lý text pha Latin |
| **generate_trilingual.py** | Backfill pinyin vào chunk đã dịch | Thêm original+pinyin field, giữ translated |
| **git** | Version control | OneDrive không thay thế được |

---

## Dùng GPU (tùy chọn)

Mặc định `mineru_extract.py` và `ocr_paddle.py` tự động phát hiện GPU và dùng CPU nếu không có.
Nếu bạn có GPU NVIDIA và muốn chạy bằng GPU để tăng tốc:

- **MinerU** (`mineru_extract.py`): Cần cài **torch bản CUDA** (không phải bản CPU mặc định).
  Tra bảng lệnh cài tại: https://pytorch.org/get-started/locally/

- **PaddleOCR** (`ocr_paddle.py`): Cần cài **paddlepaddle-gpu** thay vì paddlepaddle CPU.
  Xem hướng dẫn tại: https://www.paddlepaddle.org.cn/en/install/quick

Sau khi cài đúng bản GPU, script `--device auto` sẽ tự dùng GPU. Có thể ép bằng
`--device cuda` (minerU) hoặc `--device gpu` (PaddleOCR).

---

## 🔑 Nguyên tắc quan trọng

- **Dịch trực tiếp ZH → VI** (KHÔNG qua Pinyin) — Pinyin mất ngữ nghĩa
- **Glossary có 2 dạng**: Markdown (người đọc) + CSV (script QA)
- **Glossary theo thể loại** (`glossary\genres\`) — tích lũy giữa các cuốn
- **Chunk theo ranh giới** (chương, scene) — không cắt cứng theo số từ
- **UTF-8 cho mọi file text** — tránh mojibake trên Windows
- **Slug cho tên sách** — không dấu, không khoảng trắng
- **QA tự động sau mỗi chunk** — bắt lỗi nhất quán glossary
- **Git chỉ giữ code** — sản phẩm (bản dịch, audiobook, EPUB, glossary, progress) để local/Drive, không đẩy binary nặng lên GitHub

---

## 🩹 Troubleshooting nhanh

| Lỗi | Fix |
|-----|-----|
| `ModuleNotFoundError: No module named 'X'` | `pip install -r requirements.txt` (chạy lại `setup.bat`) |
| PowerShell in ra `?\u1ebf?` | Thêm UTF-8 vào `$PROFILE`: `[Console]::OutputEncoding=[System.Text.Encoding]::UTF8` |
| EPUB lỗi "không tìm thấy ebooklib" | `pip install ebooklib beautifulsoup4 markdownify` |
| QA báo nhiều Hán tự sót | Dịch chưa xong / glossary thiếu → bổ sung glossary |
| `pandoc: command not found` | Cài pandoc: https://pandoc.org/installing.html |
| Audiobook không tìm thấy giọng | `manage_voice.py set-active --name <giọng>` (giọng nằm `core\voices\`) |

> Merge báo thiếu/empty chunk → dịch hết hoặc dùng `--allow-partial`/`--skip-missing`.

---

## ❓ FAQ

**Hỏi: Tôi có cần cài hết tất cả tools không?**
Đáp: Không. Bắt buộc chỉ có Python + git. MinerU chỉ cần khi có sách scan/PDF. OpenCC chỉ cần khi có sách tiếng Trung Phồn thể. Bạn có thể bắt đầu với việc paste text vào chat cho tôi dịch trước, cài tool dần khi cần.

**Hỏi: Sách của tôi là PDF scan, bắt đầu từ đâu?**
Đáp: Cài MinerU → chạy `python scripts\mineru_extract.py` → file Markdown → chia chunk → dịch. Hoặc upload ảnh từng trang cho tôi qua chat.

**Hỏi: Tôi dịch tiếng Trung, có cần Pinyin không?**
Đáp: Không. Pinyin không phải bước dịch. Chỉ dùng làm phụ chú nếu muốn (vd: bảng 3 cột cho SRT).

**Hỏi: Glossary CSV dùng để làm gì?**
Đáp: Script `glossary_qa.py` đọc CSV để tự động phát hiện thuật ngữ bị dịch sai, ký tự Hán/EN còn sót, v.v. Markdown cho người, CSV cho máy.

**Hỏi: Tại sao dùng OneDrive + git mà không chỉ OneDrive?**
Đáp: OneDrive sync tốt nhưng không hiểu version control, dễ conflict khi nhiều máy, khó diff/xem lịch sử. Git giải quyết các vấn đề đó.

---

## 📞 Khi cần hỗ trợ

Mở chat với tôi, mô tả:
- Bạn muốn làm gì
- Lỗi gặp phải (nếu có)
- Paste error message nếu có

Tôi sẽ hướng dẫn tiếp.
