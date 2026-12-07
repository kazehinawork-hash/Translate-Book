"""
A/B test so sánh chất lượng đọc từ mượn tiếng Anh trên VieNeu-TTS 3.8.6:
  - Bản A (dict): dùng DEFAULT_PRONOUNCE trong pronunciation.py (ép phiên âm Việt)
  - Bản B (auto): bỏ DEFAULT_PRONOUNCE, để VieNeu 3.8.6 + sea-g2p tự xử lý xen Anh–Việt

Xuất mẫu nghe MP3 vào output/samples/ab_pronounce/ và báo cáo CER + transcript
để người dùng nghe và quyết định giữ/bỏ từng mục trong DEFAULT_PRONOUNCE.
Không tự ý sửa pronunciation.py.

Usage:
    working\\venv-vieneu\\Scripts\\python.exe scripts\\audiobook\\ab_pronounce.py --gpu
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

sys.stdout.reconfigure(encoding="utf-8")

AUDIOBOOK_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(AUDIOBOOK_DIR))
if AUDIOBOOK_DIR not in sys.path:
    sys.path.insert(0, AUDIOBOOK_DIR)

from text_normalize import normalize_for_tts
from pronunciation import DEFAULT_PRONOUNCE, apply_pronunciation
from audiobook_long import (
    SAMPLE_RATE,
    TTS_MAX_CHARS,
    NORM_MASTER,
    _normalize,
    _apply_fade,
    convert_to_mp3,
    normalize_by_sea_g2p,
    prepare_text_for_tts,
)
from manage_voice import (
    configure_vieneu_logging,
    enroll_or_load_voice,
    get_voice_path,
    resolve_voice,
    should_denoise_reference,
    _patch_torchaudio_load,
)
from asr_check import compute_cer, compute_wer, get_asr_model, transcribe_audio


TEST_CASES = [
    ("email, online", "Sáng nay tôi kiểm tra email công việc khi vừa mở kết nối online."),
    ("google", "Bạn hãy tìm kiếm thông tin cuốn sách này trên Google nhé."),
    ("youtube, video", "Cô ấy thường xem video hướng dẫn nấu ăn trên YouTube mỗi tối."),
    ("facebook, chat", "Nhắn tin chat với bạn bè qua Facebook rất tiện lợi."),
    ("wifi, internet", "Mạng wifi ở quán cà phê hôm nay kết nối internet rất nhanh."),
    ("ok, app", "Mọi thứ đều ok rồi, bạn chỉ cần mở app lên là dùng được."),
    ("AI, software", "Trí tuệ nhân tạo AI đang thay đổi hoàn toàn ngành software hiện đại."),
    ("laptop, windows", "Chiếc laptop mới của anh ấy cài sẵn hệ điều hành Windows bản quyền."),
    ("iphone, android", "Dù dùng iPhone hay điện thoại Android thì thao tác cũng khá giống nhau."),
    ("server, cloud, data", "Toàn bộ data khách hàng được sao lưu từ server lên hệ thống cloud."),
    ("camera, photo", "Ống kính camera của máy này chụp ảnh photo ban đêm rất sắc nét."),
    ("bluetooth, audio", "Tai nghe kết nối bluetooth giúp trải nghiệm nghe audio mượt mà hơn."),
    ("pdf, file", "Vui lòng tải file tài liệu định dạng pdf về máy để đọc."),
    ("docx, xlsx", "Báo cáo gửi kèm gồm một file docx và một bảng tính xlsx."),
    ("https, website, url", "Hãy kiểm tra địa chỉ url bắt đầu bằng https trên website chính thức."),
    ("api, vpn", "Lập trình viên cần kết nối vpn trước khi gọi thử api nội bộ."),
    ("html, css", "Trang web cơ bản được dựng từ mã nguồn html kết hợp với css."),
    ("sms, phone, gps", "Hệ thống gửi tin nhắn sms định vị gps trực tiếp về phone của bạn."),
    ("robot, hardware", "Con robot công nghiệp này đòi hỏi phần cứng hardware cực kỳ bền bỉ."),
    ("computer, tablet, offline", "Bạn có thể đọc sách offline trên tablet hoặc máy tính computer tại nhà."),
]


def prepare_auto_envi_text(raw: str) -> str:
    """Chuẩn hoá text KHÔNG qua DEFAULT_PRONOUNCE (chỉ normalize + sea_g2p)."""
    out = normalize_for_tts(raw)
    out = apply_pronunciation(out, include_default=False)
    out = normalize_by_sea_g2p(out)
    return re.sub(r"\s+", " ", out).strip()


def _save_mp3(wav: np.ndarray, mp3_path: str, title: str, keep_wav: bool = False) -> tuple[str, np.ndarray]:
    wav_path = mp3_path.rsplit(".", 1)[0] + ".wav"
    proc = _apply_fade(_normalize(np.asarray(wav, dtype=np.float32).squeeze(), NORM_MASTER))
    sf.write(wav_path, proc, SAMPLE_RATE)
    out = convert_to_mp3(wav_path, keep_wav=keep_wav, title=title, album="AB Pronounce Test")
    return (out or wav_path), proc


def _recommend(terms: str, row: dict) -> str:
    """Đề xuất giữ/bỏ mang tính tham khảo dựa trên ASR transcript + CER (nghe thật vẫn là quyết định cuối)."""
    cer_a_best = row["a_cer_best"]
    cer_b = row["b_cer_vs_raw"]
    # Viết tắt toàn chữ cái (docx, xlsx, https, pdf, api, vpn, html, css, sms, gps, url, AI)
    # nếu B ASR đọc sai nặng hoặc không nhận ra trong khi A nhận tốt → nên giữ / chuyển phoneme_dict
    if cer_b - cer_a_best >= 0.06:
        return "GIỮ dict (hoặc phoneme_dict)"
    if cer_a_best - cer_b >= 0.04:
        return "NÊN BỎ (En-Vi tự nhiên hơn)"
    return "NGHE THỬ (tương đương / khác chính tả ASR)"


def run_ab(
    out_dir: str,
    use_gpu: bool = True,
    voice: str | None = None,
    ref_denoise: str = "auto",
    temperature: float = 0.3,
    top_k: int = 10,
    repetition_penalty: float = 1.5,
    keep_wav: bool = False,
) -> dict:
    configure_vieneu_logging()
    _patch_torchaudio_load()
    os.makedirs(out_dir, exist_ok=True)

    if voice:
        ref_path = get_voice_path(voice)
        if not ref_path:
            raise FileNotFoundError(f"Không tìm thấy voice '{voice}'")
    else:
        ref_path = resolve_voice(non_interactive=True)
        if not ref_path:
            raise FileNotFoundError("Không tìm thấy active voice")

    use_denoise = should_denoise_reference(ref_path, ref_denoise)

    import vieneu
    if use_gpu:
        import torch
        if torch.cuda.is_available():
            dev = f"cuda:{torch.cuda.current_device()}"
            print(f"⚡ TTS GPU: {torch.cuda.get_device_name(torch.cuda.current_device())} ({dev})")
            tts = vieneu.Vieneu(device=dev)
        else:
            print("⚠️ CUDA không sẵn sàng, chạy CPU ONNX")
            tts = vieneu.Vieneu()
    else:
        tts = vieneu.Vieneu()

    voice_name = "active_voice"
    enroll_or_load_voice(tts, voice_name, ref_path, denoise=use_denoise)

    texts_a = [prepare_text_for_tts(raw) for _, raw in TEST_CASES]
    texts_b = [prepare_auto_envi_text(raw) for _, raw in TEST_CASES]

    print(f"🎙️ Sinh {len(TEST_CASES)} câu Bản A (DEFAULT_PRONOUNCE) + {len(TEST_CASES)} câu Bản B (En-Vi auto)...")
    t0 = time.time()
    infer_kw = dict(
        voice=voice_name,
        temperature=temperature,
        top_k=top_k,
        repetition_penalty=repetition_penalty,
        max_chars=TTS_MAX_CHARS,
        apply_watermark=False,
    )
    if getattr(tts, "backend", None) == "pytorch":
        wavs_a = tts.infer_batch(texts_a, batch_size=32, **infer_kw)
        wavs_b = tts.infer_batch(texts_b, batch_size=32, **infer_kw)
    else:
        wavs_a = [tts.infer(t, **infer_kw) for t in texts_a]
        wavs_b = [tts.infer(t, **infer_kw) for t in texts_b]
    tts_elapsed = time.time() - t0
    print(f"   ✅ TTS xong trong {tts_elapsed:.2f}s")

    print("🔍 Chạy faster-whisper ASR trên toàn bộ 40 file mẫu...")
    asr_model = get_asr_model()

    rows = []
    for idx, ((terms, raw), ta, tb, wa, wb) in enumerate(
        zip(TEST_CASES, texts_a, texts_b, wavs_a, wavs_b), start=1
    ):
        wa = np.asarray(wa, dtype=np.float32).squeeze()
        wb = np.asarray(wb, dtype=np.float32).squeeze()

        mp3_a, proc_a = _save_mp3(
            wa,
            os.path.join(out_dir, f"{idx:02d}_A_dict.mp3"),
            f"AB {idx:02d}A dict ({terms})",
            keep_wav=keep_wav,
        )
        mp3_b, proc_b = _save_mp3(
            wb,
            os.path.join(out_dir, f"{idx:02d}_B_auto.mp3"),
            f"AB {idx:02d}B auto ({terms})",
            keep_wav=keep_wav,
        )

        hyp_a, _ = transcribe_audio(proc_a, SAMPLE_RATE, model=asr_model, vad_filter=False)
        hyp_b, _ = transcribe_audio(proc_b, SAMPLE_RATE, model=asr_model, vad_filter=False)

        a_cer_raw = compute_cer(raw, hyp_a)
        a_cer_phon = compute_cer(ta, hyp_a)
        a_cer_best = min(a_cer_raw, a_cer_phon)
        b_cer_raw = compute_cer(raw, hyp_b)

        row = {
            "id": idx,
            "terms": terms,
            "raw": raw,
            "text_a_dict": ta,
            "text_b_auto": tb,
            "asr_a": hyp_a,
            "asr_b": hyp_b,
            "a_cer_vs_raw": round(a_cer_raw, 4),
            "a_cer_vs_dict": round(a_cer_phon, 4),
            "a_cer_best": round(a_cer_best, 4),
            "b_cer_vs_raw": round(b_cer_raw, 4),
            "a_wer_vs_raw": round(compute_wer(raw, hyp_a), 4),
            "b_wer_vs_raw": round(compute_wer(raw, hyp_b), 4),
            "dur_a_s": round(len(wa) / SAMPLE_RATE, 2),
            "dur_b_s": round(len(wb) / SAMPLE_RATE, 2),
            "mp3_a": os.path.basename(mp3_a),
            "mp3_b": os.path.basename(mp3_b),
        }
        row["recommendation"] = _recommend(terms, row)
        rows.append(row)

    avg_a_raw = float(np.mean([r["a_cer_vs_raw"] for r in rows]))
    avg_a_best = float(np.mean([r["a_cer_best"] for r in rows]))
    avg_b_raw = float(np.mean([r["b_cer_vs_raw"] for r in rows]))

    summary = {
        "n_cases": len(rows),
        "tts_elapsed_s": round(tts_elapsed, 2),
        "ref_path": os.path.relpath(ref_path, PROJECT_ROOT),
        "ref_denoise": use_denoise,
        "avg_a_cer_vs_raw": round(avg_a_raw, 4),
        "avg_a_cer_best": round(avg_a_best, 4),
        "avg_b_cer_vs_raw": round(avg_b_raw, 4),
        "rows": rows,
    }

    json_path = os.path.join(out_dir, "report.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    md_lines = [
        "# Báo cáo A/B: `DEFAULT_PRONOUNCE` vs VieNeu 3.8.6 En–Vi tự động",
        "",
        f"- **Giọng tham chiếu**: `{summary['ref_path']}` (denoise={use_denoise})",
        f"- **Số câu thử**: {len(rows)} câu ({len(DEFAULT_PRONOUNCE)} mục trong `DEFAULT_PRONOUNCE` hiện có)",
        f"- **CER trung bình A (`DEFAULT_PRONOUNCE` vs raw)**: `{avg_a_raw:.2%}` (vs best raw/respell: `{avg_a_best:.2%}`)",
        f"- **CER trung bình B (En–Vi auto vs raw)**: `{avg_b_raw:.2%}`",
        "",
        "> Lưu ý: Whisper (`language='vi'`) thường phiên âm từ ngoại lai theo chính tả Latin nếu phát âm chuẩn tiếng Anh (vd `email`), còn cách đọc Việt hoá (`i meo`, `gu gồ`) có thể bị viết ra chữ Việt → cần đọc cả cột **ASR A / ASR B** và nghe trực tiếp các file MP3 tương ứng trong thư mục này.",
        "",
        "| # | Từ khoá | CER A (best) | CER B (auto) | ASR A (`dict`) | ASR B (`auto`) | Gợi ý |",
        "|---:|---|---:|---:|---|---|---|",
    ]
    for r in rows:
        md_lines.append(
            f"| {r['id']:02d} | `{r['terms']}` | {r['a_cer_best']:.2%} | {r['b_cer_vs_raw']:.2%} | "
            f"{r['asr_a']} | {r['asr_b']} | {r['recommendation']} |"
        )
    md_path = os.path.join(out_dir, "report.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")

    print("\n" + "=" * 92)
    print(f"{'#':<3} {'Terms':<24} {'A_raw':>7} {'A_best':>7} {'B_raw':>7}  {'Gợi ý'}")
    print("-" * 92)
    for r in rows:
        print(
            f"{r['id']:<3} {r['terms']:<24} {r['a_cer_vs_raw']:>6.2%} "
            f"{r['a_cer_best']:>6.2%} {r['b_cer_vs_raw']:>6.2%}  {r['recommendation']}"
        )
    print("-" * 92)
    print(f"AVG  A_raw={avg_a_raw:.2%}  A_best={avg_a_best:.2%}  B_raw={avg_b_raw:.2%}")
    print(f"📄 Report: {md_path}")
    print(f"🎧 Samples: {out_dir}")
    return summary


def main():
    parser = argparse.ArgumentParser(description="A/B test DEFAULT_PRONOUNCE vs En-Vi auto")
    parser.add_argument("--out-dir", default=os.path.join(PROJECT_ROOT, "output", "samples", "ab_pronounce"))
    parser.add_argument("--gpu", action="store_true", default=True, help="Chạy trên GPU (default: True)")
    parser.add_argument("--cpu", action="store_false", dest="gpu", help="Chạy trên CPU/ONNX")
    parser.add_argument("--voice", default=None)
    parser.add_argument("--ref-denoise", choices=["auto", "on", "off"], default="auto")
    parser.add_argument("--keep-wav", action="store_true")
    args = parser.parse_args()

    run_ab(
        out_dir=args.out_dir,
        use_gpu=args.gpu,
        voice=args.voice,
        ref_denoise=args.ref_denoise,
        keep_wav=args.keep_wav,
    )


if __name__ == "__main__":
    main()
