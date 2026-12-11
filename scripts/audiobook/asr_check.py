"""
ASR QA cho audiobook TTS — kiểm tra độ chính xác đọc bằng faster-whisper.

Chức năng:
  1. API `check_chunk(audio_np, sr, expected_text)` cho vòng tự kiểm trong audiobook_long.py (B1/B2).
  2. CLI `--slug <slug> --scan` quét MP3 có sẵn trong output/books/<tên>/audiobook/
     và xuất báo cáo working/qa_audio/<slug>/chXX.json + summary.md (B3).
  3. Tuỳ chọn `--fix` sinh lại chương vượt ngưỡng CER qua audiobook_long.py.

Usage:
    python scripts/audiobook/asr_check.py --slug zuo-yi-ge-you-jing-jie-de-nu-zi --scan
    python scripts/audiobook/asr_check.py --slug zuo-yi-ge-you-jing-jie-de-nu-zi --scan --chapters 1 2
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import unicodedata
from typing import Any, Optional

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AUDIOBOOK_DIR = os.path.dirname(os.path.abspath(__file__))
if AUDIOBOOK_DIR not in sys.path:
    sys.path.insert(0, AUDIOBOOK_DIR)

# Ngưỡng mặc định (hiệu chỉnh từ dữ liệu VieNeu-TTS v3 Turbo giọng van_tinh)
DEFAULT_CER_MAX = 0.15
DEFAULT_SEC_PER_SYLLABLE = 0.27   # hiệu chỉnh từ mẫu thật (~0.27-0.28 s/âm tiết)
DEFAULT_LEAD_OVERHEAD_S = 0.25    # chi phí mở/kết câu mỗi chunk
DEFAULT_DUR_RATIO_MIN = 0.48
DEFAULT_DUR_RATIO_MAX = 2.10
# Ngưỡng phân loại text_changed (đo trên dữ liệu thật: gang-gang-hao-wan-qing 0.550–0.688 vs sách sạch >= 0.878)
TEXT_CHANGED_SIM_MIN = 0.55
TEXT_CHANGED_SIM_MAX = 0.80
SKIP_FULL_MISMATCH_SLUGS = {
    "qie-yi-qing-shen-gong-bai-tou",
    "rung-na-uy",
    "wo-zai-hao-men-de-ri-ri-ye-ye",
    "zuo-yi-ge-gang-gang-hao-de-nu-zi-2",
}

_TTS_MARKUP_RE = re.compile(
    r"\[(?:cười|cuoi|thở dài|tho dai|hắng giọng|hang giong|chuckle|sigh|clear throat)\]"
    r"|<\|emotion_\d+\|>|</?en>",
    re.IGNORECASE,
)
_PUNCT_SPACE_RE = re.compile(r"[^\w\s]", re.UNICODE)

# Các câu ảo giác phổ biến của Whisper tiếng Việt khi gặp nhạc nền / khoảng nghỉ
_HALLUCINATION_RE = re.compile(
    r"(?:"
    r"subscribe|subcribe|ghiền\s*mì\s*gõ|đăng\s*ký\s*kênh|hãy\s*đăng\s*ký|"
    r"cảm\s*ơn\s*các\s*bạn\s*đã\s*(?:xem|theo\s*dõi|lắng\s*nghe)|"
    r"like\s*và\s*share|bấm\s*chuông|theo\s*dõi\s*kênh|"
    r"hẹn\s*gặp\s*lại\s*các\s*bạn\s*trong\s*(?:những\s*)?video"
    r")",
    re.IGNORECASE,
)

# Singleton WhisperModel (load 1 lần)
_asr_model = None
_asr_model_info: tuple[str, str] = ("", "")


def _ensure_cuda_dll_paths() -> None:
    """Bổ sung DLL CUDA/cuDNN của torch trong venv vào PATH/DLL search trên Windows."""
    if os.name != "nt":
        return
    try:
        import torch
        torch_lib = os.path.join(os.path.dirname(torch.__file__), "lib")
        if os.path.isdir(torch_lib):
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(torch_lib)
            if torch_lib not in os.environ.get("PATH", ""):
                os.environ["PATH"] = torch_lib + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


def get_asr_model(model_name: Optional[str] = None, force_cpu: bool = False):
    """Nạp WhisperModel đúng 1 lần (ưu tiên GPU large-v3, fallback CPU small)."""
    global _asr_model, _asr_model_info
    if _asr_model is not None and not force_cpu:
        if model_name is None or _asr_model_info[0] == model_name:
            return _asr_model

    from faster_whisper import WhisperModel

    _ensure_cuda_dll_paths()
    use_cuda = False
    if not force_cpu:
        try:
            import torch
            use_cuda = bool(torch.cuda.is_available())
        except Exception:
            use_cuda = False

    if use_cuda:
        target = model_name or "large-v3"
        for compute in ("float16", "int8_float16"):
            try:
                print(f"   🎧 Loading ASR model '{target}' on CUDA ({compute})...")
                _asr_model = WhisperModel(target, device="cuda", compute_type=compute)
                _asr_model_info = (target, f"cuda/{compute}")
                return _asr_model
            except Exception as e:
                print(f"   ⚠️  CUDA ASR ({target}, {compute}) lỗi: {e}")

    cpu_model = model_name if (model_name and force_cpu) else "small"
    print(f"   🎧 Loading ASR model '{cpu_model}' on CPU (int8)...")
    _asr_model = WhisperModel(cpu_model, device="cpu", compute_type="int8")
    _asr_model_info = (cpu_model, "cpu/int8")
    return _asr_model


def strip_tts_markup(text: str) -> str:
    """Loại bỏ tag điều khiển TTS ([cười], <en>...) trước khi chấm CER."""
    return _TTS_MARKUP_RE.sub(" ", text or "")


def normalize_for_cer(text: str) -> str:
    """Chuẩn hoá văn bản để tính CER/WER: lowercase, bỏ dấu câu, gộp khoảng trắng, GIỮ dấu thanh."""
    if not text:
        return ""
    out = unicodedata.normalize("NFC", strip_tts_markup(text))
    out = out.lower()
    out = _PUNCT_SPACE_RE.sub(" ", out)
    out = out.replace("_", " ")
    return " ".join(out.split())


def _levenshtein(seq1, seq2) -> int:
    """Khoảng cách Levenshtein chính xác, O(min(m,n)) bộ nhớ."""
    if len(seq1) < len(seq2):
        seq1, seq2 = seq2, seq1
    if not seq2:
        return len(seq1)
    prev = list(range(len(seq2) + 1))
    for i, a in enumerate(seq1, 1):
        curr = [i]
        for j, b in enumerate(seq2, 1):
            cost = 0 if a == b else 1
            curr.append(min(
                curr[j - 1] + 1,      # insert
                prev[j] + 1,          # delete
                prev[j - 1] + cost,   # substitute
            ))
        prev = curr
    return prev[-1]


def compute_cer(expected_text: str, transcript: str) -> float:
    """CER trên chuỗi đã chuẩn hoá (giữ dấu thanh)."""
    ref = normalize_for_cer(expected_text)
    hyp = normalize_for_cer(transcript)
    if not ref:
        return 0.0 if not hyp else 1.0
    return _levenshtein(ref, hyp) / len(ref)


def compute_wer(expected_text: str, transcript: str) -> float:
    """WER (tỷ lệ lỗi âm tiết/từ) trên chuỗi đã chuẩn hoá."""
    ref_words = normalize_for_cer(expected_text).split()
    hyp_words = normalize_for_cer(transcript).split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0
    return _levenshtein(ref_words, hyp_words) / len(ref_words)


def estimate_expected_duration(
    expected_text: str,
    sec_per_syllable: float = DEFAULT_SEC_PER_SYLLABLE,
    lead_overhead_s: float = DEFAULT_LEAD_OVERHEAD_S,
) -> float:
    """Ước lượng thời lượng đọc kỳ vọng (giây) theo số âm tiết."""
    words = normalize_for_cer(expected_text).split()
    if not words:
        return 0.0
    return max(0.3, len(words) * sec_per_syllable + lead_overhead_s)


def _to_16k_mono(audio_np: np.ndarray, sr: int) -> np.ndarray:
    """Chuyển waveform bất kỳ về mono float32 @ 16kHz cho Whisper."""
    wav = np.asarray(audio_np, dtype=np.float32)
    if wav.ndim > 1:
        wav = wav.mean(axis=0 if wav.shape[0] <= wav.shape[1] else 1)
    wav = wav.reshape(-1)
    if wav.size == 0 or sr == 16000:
        return wav
    try:
        import soxr
        return soxr.resample(wav, sr, 16000).astype(np.float32)
    except Exception:
        n = max(1, int(len(wav) * 16000 / sr))
        return np.interp(
            np.linspace(0, len(wav) - 1, n), np.arange(len(wav)), wav
        ).astype(np.float32)


def transcribe_audio(
    audio_np: np.ndarray,
    sr: int,
    *,
    language: str = "vi",
    model=None,
    vad_filter: bool = False,
    word_timestamps: bool = False,
    hallucination_silence_threshold: Optional[float] = 1.5,
):
    """Chạy faster-whisper trên waveform. Trả về (text, segments_list)."""
    asr = model or get_asr_model()
    wav16 = _to_16k_mono(audio_np, sr)
    if wav16.size == 0:
        return "", []
    kwargs: dict[str, Any] = {
        "language": language,
        "beam_size": 5,
        "vad_filter": vad_filter,
        "word_timestamps": word_timestamps,
        "condition_on_previous_text": False,
    }
    if vad_filter and hallucination_silence_threshold is not None:
        kwargs["hallucination_silence_threshold"] = hallucination_silence_threshold
    segs_iter, _ = asr.transcribe(wav16, **kwargs)
    segs = [s for s in list(segs_iter) if not _is_hallucination_segment(s)]
    text = " ".join(s.text.strip() for s in segs if s.text and s.text.strip()).strip()
    return text, segs


def _is_hallucination_segment(seg) -> bool:
    """Lọc segment ảo giác điển hình hoặc độ tin cậy thấp của Whisper."""
    txt = (getattr(seg, "text", "") or "").strip()
    if not txt:
        return True
    nsp = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
    lp = float(getattr(seg, "avg_logprob", 0.0) or 0.0)
    dur = float(getattr(seg, "end", 0.0) or 0.0) - float(getattr(seg, "start", 0.0) or 0.0)
    if _HALLUCINATION_RE.search(txt):
        # Chỉ loại khi khớp mẫu câu bịa VÀ có tín hiệu độ tin cậy kém / biên ngắn / meme YouTube
        if (
            nsp > 0.35
            or lp < -0.50
            or dur < 0.6
            or re.search(r"subscribe|subcribe|ghiền\s*mì\s*gõ", txt, re.IGNORECASE)
        ):
            return True
    if nsp > 0.80:
        return True
    if nsp > 0.60 and lp < -1.20:
        return True
    if lp < -1.55:
        return True
    n_words = len(txt.split())
    if dur > 15.0 and n_words / max(dur, 1.0) < 0.8:
        return True
    return False


def _max_consecutive_ngram(words: list[str], gram: list[str]) -> int:
    """Đếm số lần tối đa cụm `gram` xuất hiện liên tiếp trong `words`."""
    n = len(gram)
    if n == 0 or len(words) < n:
        return 0
    best = 0
    i = 0
    while i <= len(words) - n:
        if words[i : i + n] == gram:
            k = 1
            while i + (k + 1) * n <= len(words) and words[i + k * n : i + (k + 1) * n] == gram:
                k += 1
            if k > best:
                best = k
            i += k * n
        else:
            i += 1
    return best


def detect_phrase_repetition(
    transcript: str,
    expected_text: str = "",
    *,
    min_n: int = 3,
    max_n: int = 6,
    min_consecutive: int = 2,
) -> list[dict[str, Any]]:
    """Phát hiện n-gram (3–6 từ) lặp ≥2 lần liên tiếp trong transcript mà văn bản kỳ vọng không có."""
    hyp_words = normalize_for_cer(transcript).split()
    if len(hyp_words) < min_n * min_consecutive:
        return []
    ref_words = normalize_for_cer(expected_text).split() if expected_text else []

    # Đánh dấu vị trí có dấu ngắt câu trong transcript gốc để ưu tiên chọn đúng ranh giới cụm khi quay vòng
    raw_tokens = (transcript or "").split()
    after_punct_words: set[int] = set()
    before_punct_words: set[int] = set()
    w_cursor = 0
    for rtok in raw_tokens:
        cleaned = normalize_for_cer(rtok).split()
        if not cleaned:
            continue
        first_idx = w_cursor
        last_idx = w_cursor + len(cleaned) - 1
        if re.match(r"^[(\[\"'“‘]", rtok):
            after_punct_words.add(first_idx)
        if re.search(r"[,.;:!?…)\"'”’]$", rtok):
            before_punct_words.add(last_idx)
            after_punct_words.add(last_idx + 1)
        w_cursor += len(cleaned)

    candidates: list[dict[str, Any]] = []
    for n in range(min_n, max_n + 1):
        i = 0
        while i <= len(hyp_words) - n * min_consecutive:
            gram = hyp_words[i : i + n]
            k = 1
            while i + (k + 1) * n <= len(hyp_words) and hyp_words[i + k * n : i + (k + 1) * n] == gram:
                k += 1
            if k >= min_consecutive:
                ref_consec = _max_consecutive_ngram(ref_words, gram)
                if ref_consec < min_consecutive or k > ref_consec:
                    span_end = i + k * n - 1
                    b_score = int(i == 0 or i in after_punct_words) + int(
                        span_end == len(hyp_words) - 1 or span_end in before_punct_words
                    )
                    candidates.append({
                        "phrase": " ".join(gram),
                        "n": n,
                        "count": k,
                        "index": i,
                        "_span": k * n,
                        "_bscore": b_score,
                    })
            i += 1

    # Ưu tiên cụm lặp bao phủ nhiều từ nhất (k*n), nhiều lần lặp nhất (k), khớp ranh giới dấu câu, rồi cụm dài hơn (n)
    candidates.sort(key=lambda c: (c["_span"], c["count"], c["_bscore"], c["n"]), reverse=True)
    found: list[dict[str, Any]] = []
    used: set[int] = set()
    for c in candidates:
        span_range = range(c["index"], c["index"] + c["_span"])
        if any(pos in used for pos in span_range):
            continue
        for pos in span_range:
            used.add(pos)
        c.pop("_span", None)
        c.pop("_bscore", None)
        found.append(c)
    found.sort(key=lambda c: c["index"])
    return found


def evaluate_transcript(
    expected_text: str,
    transcript: str,
    duration_s: float,
    *,
    cer_max: float = DEFAULT_CER_MAX,
    sec_per_syllable: float = DEFAULT_SEC_PER_SYLLABLE,
    dur_ratio_min: float = DEFAULT_DUR_RATIO_MIN,
    dur_ratio_max: float = DEFAULT_DUR_RATIO_MAX,
) -> dict[str, Any]:
    """Đánh giá cặp (expected_text, transcript, duration) thành dict QA chuẩn."""
    # Nếu Whisper ghi số/ngày/% bằng chữ số (vd "280", "80%"), chuẩn hoá qua sea_g2p
    # để khớp với expected_text đã đọc thành chữ ("hai trăm tám mươi", "tám mươi phần trăm").
    transcript_cmp = transcript
    if transcript and re.search(r"\d", transcript):
        try:
            from audiobook_long import normalize_by_sea_g2p
            transcript_cmp = normalize_by_sea_g2p(transcript)
        except Exception:
            transcript_cmp = transcript

    ref_norm = normalize_for_cer(expected_text)
    hyp_norm = normalize_for_cer(transcript_cmp)
    n_syllables = len(ref_norm.split())
    cer = compute_cer(expected_text, transcript_cmp)
    wer = compute_wer(expected_text, transcript_cmp)
    exp_dur = estimate_expected_duration(expected_text, sec_per_syllable=sec_per_syllable)
    dur_ratio = (duration_s / exp_dur) if exp_dur > 0 else 1.0
    reps = detect_phrase_repetition(transcript_cmp, expected_text)

    reasons: list[str] = []
    if n_syllables >= 2 and not hyp_norm:
        reasons.append("ASR không nghe thấy lời")
    if reps:
        reasons.append("lặp cụm từ")
    if cer > cer_max:
        reasons.append(f"CER={cer:.3f} > {cer_max:.2f}")
    if n_syllables >= 3 and dur_ratio < dur_ratio_min:
        reasons.append(f"quá ngắn (dur_ratio={dur_ratio:.2f}, nghi nuốt chữ)")
    if n_syllables >= 3 and dur_ratio > dur_ratio_max:
        reasons.append(f"quá dài (dur_ratio={dur_ratio:.2f}, nghi lặp/bịa chữ)")

    error_type = "real_error" if reasons else "ok"
    return {
        "transcript": transcript,
        "expected_norm": ref_norm,
        "transcript_norm": hyp_norm,
        "cer": round(cer, 4),
        "wer": round(wer, 4),
        "duration": round(duration_s, 3),
        "expected_duration": round(exp_dur, 3),
        "dur_ratio": round(dur_ratio, 3),
        "syllables": n_syllables,
        "repetitions": reps,
        "suspect": bool(reasons),
        "error_type": error_type,
        "reason": "; ".join(reasons),
    }


def check_chunk(
    audio_np: np.ndarray,
    sr: int,
    expected_text: str,
    *,
    cer_max: float = DEFAULT_CER_MAX,
    sec_per_syllable: float = DEFAULT_SEC_PER_SYLLABLE,
    language: str = "vi",
    model=None,
) -> dict[str, Any]:
    """Kiểm tra 1 chunk audio bằng ASR và trả về dict chẩn đoán."""
    wav = np.asarray(audio_np, dtype=np.float32).reshape(-1)
    duration_s = (len(wav) / sr) if sr > 0 else 0.0
    if len(wav) == 0:
        res = evaluate_transcript(
            expected_text, "", 0.0,
            cer_max=cer_max, sec_per_syllable=sec_per_syllable,
        )
        res["suspect"] = True
        res["reason"] = res["reason"] or "audio rỗng"
        return res

    transcript, _ = transcribe_audio(
        wav, sr, language=language, model=model, vad_filter=False, word_timestamps=False
    )
    return evaluate_transcript(
        expected_text, transcript, duration_s,
        cer_max=cer_max, sec_per_syllable=sec_per_syllable,
    )


# ── Báo cáo QA (dùng chung cho B2 và B3) ──────────────────────────────────────

def format_timestamp(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    m, sec = divmod(s, 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:d}:{m:02d}:{sec:02d}"
    return f"{m:02d}:{sec:02d}"


def _classify_error_severity(chunk_rec: dict[str, Any]) -> str:
    """Phân mức lỗi đọc thật: 'heavy' (nặng) hay 'light' (nhẹ)."""
    reason = str(chunk_rec.get("reason") or "")
    cer = float(chunk_rec.get("cer") or 0.0)
    dur_ratio = float(chunk_rec.get("dur_ratio") or 1.0)
    if (
        chunk_rec.get("repetitions")
        or "lặp cụm từ" in reason
        or (("nuốt chữ" in reason or "ASR không nghe thấy lời" in reason) and dur_ratio < 0.5)
        or cer > 0.5
    ):
        return "heavy"
    return "light"


def resolve_qa_dir(
    slug: str,
    audio_dir_override: Optional[str] = None,
    default_audio_dir: Optional[str] = None,
    qa_dir_override: Optional[str] = None,
) -> str:
    """Xác định thư mục ghi báo cáo QA:
    - Nếu qa_dir_override được truyền -> dùng trực tiếp.
    - Nếu audio_dir_override khác thư mục audiobook mặc định -> ghi vào <audio_dir_override>/qa/.
    - Mặc định -> working/qa_audio/<slug>/.
    """
    if qa_dir_override:
        return os.path.abspath(qa_dir_override)
    if audio_dir_override:
        custom_abs = os.path.normcase(os.path.abspath(audio_dir_override))
        default_abs = os.path.normcase(os.path.abspath(default_audio_dir)) if default_audio_dir else None
        if default_abs is None or custom_abs != default_abs:
            return os.path.join(os.path.abspath(audio_dir_override), "qa")
    return os.path.join(PROJECT_ROOT, "working", "qa_audio", slug)


def qa_dir_for_slug(slug: str, qa_dir_override: Optional[str] = None) -> str:
    d = os.path.abspath(qa_dir_override) if qa_dir_override else os.path.join(PROJECT_ROOT, "working", "qa_audio", slug)
    os.makedirs(d, exist_ok=True)
    return d


def write_chapter_qa_report(
    slug: str,
    chapter_num: int,
    chapter_title: str,
    chunk_records: list[dict[str, Any]],
    *,
    file_name: Optional[str] = None,
    status: str = "ok",
    mismatch_info: Optional[dict[str, Any]] = None,
    sidecar_used: bool = False,
    mapped_to: Optional[str] = None,
    confirm_applied: Optional[bool] = None,
    qa_dir_override: Optional[str] = None,
) -> str:
    """Ghi working/qa_audio/<slug>/chXX.json (hoặc qa_dir_override/chXX.json nếu thử nghiệm với --out-dir)."""
    qa_dir = qa_dir_for_slug(slug, qa_dir_override=qa_dir_override)
    out_name = file_name or f"ch{chapter_num:02d}.json"
    out_path = os.path.join(qa_dir, out_name)

    collapse_n = sum(1 for r in chunk_records if r.get("error_type") == "alignment_collapse")
    asr_gap_n = sum(1 for r in chunk_records if r.get("error_type") == "asr_gap")
    scan_artifact_n = sum(1 for r in chunk_records if r.get("error_type") == "scan_artifact")
    if confirm_applied is None:
        confirm_applied = any(bool(r.get("confirm_checked")) for r in chunk_records)

    if status in ("text_mismatch", "mapped"):
        reading_chunks: list[dict[str, Any]] = []
        real_err_chunks: list[dict[str, Any]] = []
        heavy_n = 0
        confirmed_heavy_n = 0
        light_n = 0
        avg_cer = 0.0
        weighted_cer = 0.0
        avg_wer = 0.0
        regen_recommended = False
        regen_severity = "cần quét lại"
    elif status == "text_changed":
        # Chương đổi văn phong/câu chữ: không tính CER đọc thật; chỉ giữ đoạn lặp cụm từ đã xác nhận
        reading_chunks = []
        confirmed_reps = [
            r for r in chunk_records
            if r.get("confirmed")
            and (r.get("repetitions") or "lặp cụm từ" in str(r.get("reason") or ""))
        ]
        real_err_chunks = confirmed_reps
        heavy_n = len(confirmed_reps)
        confirmed_heavy_n = heavy_n
        light_n = 0
        avg_cer = 0.0
        weighted_cer = 0.0
        avg_wer = 0.0
        regen_recommended = bool(confirmed_heavy_n >= 1)
        regen_severity = "nặng (lặp cụm từ)" if confirmed_heavy_n >= 1 else "text_changed"
    else:
        # Loại asr_gap, alignment_collapse, scan_artifact, và đoạn rỗng hệ quả sau collapse
        reading_chunks = [
            r for r in chunk_records
            if r.get("error_type") not in ("asr_gap", "alignment_collapse", "scan_artifact")
            and not (status == "alignment_collapse" and not r.get("transcript_norm"))
        ]
        cers = [float(r.get("cer") or 0.0) for r in reading_chunks]
        wers = [float(r.get("wer") or 0.0) for r in reading_chunks]
        ref_lens = [max(1, len(r.get("expected_norm", ""))) for r in reading_chunks]
        avg_cer = (sum(cers) / len(cers)) if cers else 0.0
        weighted_cer = (
            sum(float(r.get("cer") or 0.0) * w for r, w in zip(reading_chunks, ref_lens)) / sum(ref_lens)
            if reading_chunks else 0.0
        )
        avg_wer = (sum(wers) / len(wers)) if wers else 0.0
        real_err_chunks = [
            r for r in reading_chunks
            if r.get("suspect") and r.get("error_type") == "real_error"
        ]
        heavy_chunks = [r for r in real_err_chunks if _classify_error_severity(r) == "heavy"]
        heavy_n = len(heavy_chunks)
        confirmed_heavy_n = sum(1 for r in heavy_chunks if r.get("confirmed"))
        light_n = len(real_err_chunks) - heavy_n
        if confirm_applied:
            regen_recommended = bool(confirmed_heavy_n >= 1)
            if confirmed_heavy_n >= 1:
                regen_severity = "nặng"
            elif light_n >= 1 or avg_cer > 0.05:
                regen_severity = "nhẹ"
            elif collapse_n > 0:
                regen_severity = "chỉ nghe kiểm"
            else:
                regen_severity = "đạt"
        else:
            regen_recommended = bool(heavy_n >= 1 or avg_cer > 0.05 or len(real_err_chunks) >= 3)
            if heavy_n >= 1 or avg_cer > 0.10:
                regen_severity = "nặng"
            elif regen_recommended:
                regen_severity = "nhẹ"
            elif real_err_chunks or collapse_n > 0:
                regen_severity = "chỉ nghe kiểm"
            else:
                regen_severity = "đạt"

    payload = {
        "schema_version": 3,
        "slug": slug,
        "chapter": chapter_num,
        "title": chapter_title,
        "status": status,
        "mapped_to": mapped_to,
        "sidecar_used": bool(sidecar_used),
        "confirm_applied": bool(confirm_applied),
        "mismatch_info": mismatch_info,
        "num_chunks": len(chunk_records),
        "reading_chunks": len(reading_chunks),
        "suspect_chunks": len(real_err_chunks),
        "real_error_chunks": len(real_err_chunks),
        "heavy_error_chunks": heavy_n,
        "confirmed_heavy_chunks": confirmed_heavy_n,
        "light_error_chunks": light_n,
        "scan_artifact_chunks": scan_artifact_n,
        "asr_gap_chunks": asr_gap_n,
        "alignment_collapse_chunks": collapse_n,
        "avg_cer": round(avg_cer, 4),
        "weighted_cer": round(weighted_cer, 4),
        "avg_wer": round(avg_wer, 4),
        "regen_recommended": regen_recommended,
        "regen_severity": regen_severity,
        "chunks": chunk_records,
    }
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, out_path)
    return out_path


def write_summary_md(slug: str, qa_dir_override: Optional[str] = None) -> str:
    """Tổng hợp toàn bộ ch*.json / sample.json trong working/qa_audio/<slug>/ (hoặc qa_dir_override) thành summary.md."""
    qa_dir = qa_dir_for_slug(slug, qa_dir_override=qa_dir_override)
    json_files = sorted(
        f for f in os.listdir(qa_dir)
        if f.endswith(".json") and (f.startswith("ch") or f == "sample.json")
    )
    chapters_data: list[dict[str, Any]] = []
    valid_reading_chunks: list[dict[str, Any]] = []
    collapse_chunks: list[dict[str, Any]] = []
    mismatch_count = 0
    changed_count = 0

    for jf in json_files:
        try:
            with open(os.path.join(qa_dir, jf), "r", encoding="utf-8") as f:
                d = json.load(f)
            chapters_data.append(d)
            st = d.get("status", "ok")
            ch_label = f"ch{d['chapter']:02d}" if isinstance(d.get("chapter"), int) else jf[:-5]
            if st in ("text_mismatch", "mapped"):
                mismatch_count += 1
                continue
            if st == "text_changed":
                changed_count += 1
                continue
            for c in d.get("chunks", []):
                item = dict(c)
                item["_ch_label"] = ch_label
                et = c.get("error_type", "ok")
                if et == "alignment_collapse":
                    collapse_chunks.append(item)
                elif et not in ("asr_gap", "scan_artifact") and not (st == "alignment_collapse" and not c.get("transcript_norm")):
                    valid_reading_chunks.append(item)
        except Exception:
            continue

    overall_cer = (
        sum(float(c.get("cer") or 0.0) for c in valid_reading_chunks) / len(valid_reading_chunks)
        if valid_reading_chunks else 0.0
    )
    total_real_err = sum(
        1 for c in valid_reading_chunks
        if c.get("suspect") and c.get("error_type") == "real_error"
    )
    total_asr_gap = sum(int(d.get("asr_gap_chunks", 0)) for d in chapters_data)
    total_scan_artifact = sum(int(d.get("scan_artifact_chunks", 0)) for d in chapters_data)

    lines = [
        f"# Báo cáo ASR QA — `{slug}`",
        "",
        f"- Số mục đã kiểm: **{len(chapters_data)}** (lệch văn bản `text_mismatch/mapped`: **{mismatch_count}**, đổi văn phong `text_changed`: **{changed_count}**, `alignment_collapse`: **{len(collapse_chunks)}**)",
        f"- CER trung bình đọc thật (chương hợp lệ, loại `asr_gap`/`alignment_collapse`/`scan_artifact`): **{overall_cer:.2%}**",
        f"- Lỗi đọc thật: **{total_real_err}/{len(valid_reading_chunks)}** | `scan_artifact`: **{total_scan_artifact}** | `asr_gap`: **{total_asr_gap}**",
        "",
        "## CER theo từng chương",
        "",
        "| Chương | Trạng thái | Tiêu đề | Chunks | Nặng/Nhẹ | Scan artifact | ASR gap | Collapse | CER TB | Mức |",
        "|---|---|---|---:|---|---:|---:|---:|---:|---|",
    ]
    for d in chapters_data:
        ch_num = d.get("chapter", "?")
        ch_str = f"ch{ch_num:02d}" if isinstance(ch_num, int) else str(ch_num)
        st = d.get("status", "ok")
        if d.get("mapped_to"):
            st = f"mapped→{d['mapped_to']}"
        title = (d.get("title") or "").replace("|", " ")
        hl = f"{d.get('heavy_error_chunks', 0)}/{d.get('light_error_chunks', 0)}"
        cer_s = "-" if d.get("status") in ("text_mismatch", "mapped", "text_changed") else f"{d.get('avg_cer', 0):.2%}"
        sev = d.get("regen_severity", "-")
        lines.append(
            f"| {ch_str} | {st} | {title} | {d.get('num_chunks', 0)} | "
            f"{hl} | {d.get('scan_artifact_chunks', 0)} | {d.get('asr_gap_chunks', 0)} | {d.get('alignment_collapse_chunks', 0)} | "
            f"{cer_s} | {sev} |"
        )

    if collapse_chunks:
        lines.extend([
            "",
            "## Đoạn dồn căn chỉnh (`alignment_collapse` — cần nghe kiểm / nghi lặp văn bản)",
            "",
            "| Chương | Chunk | Khoảng thời gian | Lý do | Kỳ vọng (trích) |",
            "|---|---:|---|---|---|",
        ])
        for c in collapse_chunks:
            span = f"`{format_timestamp(c.get('start_s', 0.0))}–{format_timestamp(c.get('end_s', 0.0))}`"
            lines.append(
                f"| {c.get('_ch_label', '?')} | {c.get('chunk_id', '?')} | {span} | "
                f"{(c.get('reason') or '-').replace('|', ' ')} | {(c.get('text') or '').replace('|', ' ')[:50]} |"
            )

    worst = sorted(valid_reading_chunks, key=lambda c: float(c.get("cer") or 0.0), reverse=True)[:20]
    lines.extend([
        "",
        "## Top 20 chunk lỗi đọc (chương hợp lệ)",
        "",
        "| Chương | Chunk | Timestamp MP3 | CER | WER | DurRatio | Lý do | Kỳ vọng (trích) | ASR đọc được (trích) |",
        "|---|---:|---|---:|---:|---:|---|---|---|",
    ])
    for c in worst:
        ts = format_timestamp(c.get("start_s", 0.0))
        exp_short = (c.get("text") or "").replace("|", " ")[:45]
        hyp_short = (c.get("transcript") or "").replace("|", " ")[:45]
        reason = (c.get("reason") or "-").replace("|", " ")
        lines.append(
            f"| {c.get('_ch_label', '?')} | {c.get('chunk_id', '?')} | `{ts}` | "
            f"{float(c.get('cer') or 0.0):.2%} | {float(c.get('wer') or 0.0):.2%} | {c.get('dur_ratio', 1):.2f} | "
            f"{reason} | {exp_short} | {hyp_short} |"
        )

    out_md = os.path.join(qa_dir, "summary.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return out_md


# ── --scan mode (B3): quét MP3 có sẵn ────────────────────────────────────────

def _decode_audio_ffmpeg_16k(audio_path: str) -> np.ndarray:
    """Decode MP3/WAV thành float32 mono 16kHz dùng ffmpeg hoặc soundfile."""
    from audiobook_long import _find_ffmpeg, _subprocess_kwargs

    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error",
            "-i", audio_path,
            "-f", "f32le", "-acodec", "pcm_f32le", "-ar", "16000", "-ac", "1", "pipe:1",
        ]
        kw = _subprocess_kwargs()
        kw["text"] = False
        proc = subprocess.run(cmd, timeout=600, **kw)
        if proc.returncode == 0 and proc.stdout:
            return np.frombuffer(proc.stdout, dtype=np.float32).copy()

    import soundfile as sf
    wav, sr = sf.read(audio_path, dtype="float32")
    return _to_16k_mono(wav, sr)


def _extract_words_from_segments(segs, offset_s: float) -> list[tuple[str, float, float]]:
    """Trích list (word, abs_start_s, abs_end_s) từ danh sách segment đã lọc."""
    words: list[tuple[str, float, float]] = []
    for seg in segs:
        if getattr(seg, "words", None):
            for w in seg.words:
                wt = (w.word or "").strip()
                if wt:
                    words.append((wt, offset_s + float(w.start), offset_s + float(w.end)))
        elif seg.text and seg.text.strip():
            toks = seg.text.strip().split()
            dt = (seg.end - seg.start) / max(1, len(toks))
            for idx, tok in enumerate(toks):
                words.append((
                    tok,
                    offset_s + float(seg.start + idx * dt),
                    offset_s + float(seg.start + (idx + 1) * dt),
                ))
    return words


def _dedup_adjacent_words_by_time(
    words: list[tuple[str, float, float]],
    *,
    time_tol_s: float = 0.30,
) -> list[tuple[str, float, float]]:
    """Khử trùng lặp theo THỜI GIAN: chỉ bỏ từ trùng nội dung khi timestamp gần nhau (±time_tol_s)."""
    deduped: list[tuple[str, float, float]] = []
    for wt, ws, we in words:
        w_norm = normalize_for_cer(wt)
        is_dup = False
        for pw, pws, _ in reversed(deduped):
            if abs(ws - pws) > time_tol_s:
                if pws < ws - time_tol_s:
                    break
                continue
            if normalize_for_cer(pw) == w_norm:
                is_dup = True
                break
        if not is_dup:
            deduped.append((wt, ws, we))
    return deduped


def merge_window_words(
    window_word_lists: list[list[tuple[str, float, float]]],
    window_bounds: list[tuple[float, float]],
    total_s: float,
    overlap_s: float = 4.0,
) -> list[tuple[str, float, float]]:
    """Ghép danh sách từ từ nhiều cửa sổ chồng lấn: ưu tiên tâm cửa sổ, cứu vùng biên bị sót và khử trùng lặp ±0.3s."""
    if not window_word_lists or not window_bounds:
        return []
    half_ov = max(0.0, overlap_s * 0.5)
    primary: list[tuple[str, float, float]] = []
    margin_pool: list[tuple[str, float, float]] = []

    n_win = len(window_bounds)
    for i, (win_words, (w_start, w_end)) in enumerate(zip(window_word_lists, window_bounds)):
        is_first = (i == 0)
        is_last = (i == n_win - 1)
        lo_cut = -1.0 if is_first else (w_start + half_ov)
        hi_cut = (total_s + 1.0) if is_last else (w_end - half_ov)
        for wt, ws, we in win_words:
            mid = 0.5 * (ws + we)
            if lo_cut <= mid < hi_cut:
                primary.append((wt, ws, we))
            else:
                margin_pool.append((wt, ws, we))

    primary = _dedup_adjacent_words_by_time(primary, time_tol_s=0.30)

    # Cứu từ ở vùng biên overlap nếu cửa sổ chính hoàn toàn không có từ nào trùng/chồng lên timestamp đó
    if margin_pool:
        rescued: list[tuple[str, float, float]] = []
        for wt, ws, we in margin_pool:
            mid_w = 0.5 * (ws + we)
            covered = any(
                ((min(pwe, we) - max(pws, ws)) > 0.04) or (pws - 0.02 <= mid_w <= pwe + 0.02)
                for _, pws, pwe in primary
            )
            if not covered:
                rescued.append((wt, ws, we))
        if rescued:
            primary.extend(_dedup_adjacent_words_by_time(rescued, time_tol_s=0.30))

    primary.sort(key=lambda item: (item[1], item[2]))
    return _dedup_adjacent_words_by_time(primary, time_tol_s=0.30)


def _append_missing_words(
    base_words: list[tuple[str, float, float]],
    candidate_words: list[tuple[str, float, float]],
    *,
    pad_s: float = 0.25,
) -> list[tuple[str, float, float]]:
    """Điền thêm `candidate_words` vào những khoảng trống chưa có từ nào trong snapshot `base_words`."""
    if not candidate_words:
        return base_words
    existing_spans = [(float(ews), float(ewe)) for _, ews, ewe in base_words]
    merged = list(base_words)
    for awt, aws, awe in candidate_words:
        has_existing = any(
            (ews <= awe + pad_s and ewe >= aws - pad_s)
            for ews, ewe in existing_spans
        )
        if not has_existing:
            merged.append((awt, aws, awe))
    merged.sort(key=lambda item: (item[1], item[2]))
    return _dedup_adjacent_words_by_time(merged, time_tol_s=0.30)


def _find_uncovered_speech_gaps(
    wav16: np.ndarray,
    win_words: list[tuple[str, float, float]],
    start_s: float,
    end_s: float,
    *,
    min_gap_s: float = 3.0,
) -> list[tuple[float, float]]:
    """Tìm các khoảng trống ≥ min_gap_s trong [start_s, end_s] nhưng vẫn có năng lượng giọng nói."""
    spans = sorted((max(start_s, ws), min(end_s, we)) for _, ws, we in win_words if we > start_s and ws < end_s)
    gaps: list[tuple[float, float]] = []
    cursor = start_s
    for s0, s1 in spans:
        if s0 - cursor >= min_gap_s:
            gaps.append((cursor, s0))
        cursor = max(cursor, s1)
    if end_s - cursor >= min_gap_s:
        gaps.append((cursor, end_s))

    speech_gaps: list[tuple[float, float]] = []
    for g0, g1 in gaps:
        p90_rms, active_ratio = _region_speech_stats(wav16, g0, g1)
        if p90_rms >= 0.020 and active_ratio >= 0.20:
            speech_gaps.append((g0, g1))
    return speech_gaps


def _transcribe_windowed(
    wav16: np.ndarray,
    asr,
    *,
    window_s: float = 30.0,
    overlap_s: float = 4.0,
    language: str = "vi",
) -> list[tuple[str, float, float]]:
    """Giải mã audio dài theo cửa sổ ~30s chồng lấn 4s, chống rơi lời ở biên và chống ảo giác."""
    sr = 16000
    total_s = len(wav16) / sr
    if total_s <= 0:
        return []
    step_s = max(5.0, window_s - overlap_s)

    def _run_slice(s0: float, s1: float, *, vad_filter: bool = True):
        i0 = max(0, int(s0 * sr))
        i1 = min(len(wav16), int(s1 * sr))
        sl = wav16[i0:i1]
        if sl.size == 0:
            return [], False
        kw: dict[str, Any] = {
            "language": language,
            "beam_size": 5,
            "vad_filter": vad_filter,
            "word_timestamps": True,
            "condition_on_previous_text": False,
        }
        if vad_filter:
            kw["hallucination_silence_threshold"] = 1.5
        segs_iter, _ = asr.transcribe(sl, **kw)
        raw_segs = list(segs_iter)
        kept = []
        had_halluc = False
        for seg in raw_segs:
            if _is_hallucination_segment(seg):
                had_halluc = True
            else:
                kept.append(seg)
        return kept, had_halluc

    window_word_lists: list[list[tuple[str, float, float]]] = []
    window_bounds: list[tuple[float, float]] = []
    start_s = 0.0
    while start_s < total_s:
        end_s = min(total_s, start_s + window_s)
        is_last = (end_s >= total_s - 1e-3)

        kept_segs, had_halluc = _run_slice(start_s, end_s, vad_filter=True)
        win_words = _extract_words_from_segments(kept_segs, start_s)
        covered_s = sum(max(0.0, float(seg.end) - float(seg.start)) for seg in kept_segs)
        sl_rms = float(np.sqrt(np.mean(wav16[int(start_s * sr):int(end_s * sr)] ** 2)))

        # Giải cứu khi cửa sổ mất lời hoặc bị VAD/lọc ảo giác cắt >35% thời lượng;
        # giữ snapshot existing_spans trước khi append để không tự xoá các từ mới cứu.
        if sl_rms > 0.015 and (len(win_words) == 0 or covered_s < 0.65 * (end_s - start_s)):
            alt_words: list[tuple[str, float, float]] = []
            if (end_s - start_s) > 16.0:
                mid_s = 0.5 * (start_s + end_s)
                sub1, _ = _run_slice(start_s, min(end_s, mid_s + 1.5), vad_filter=True)
                sub2, _ = _run_slice(max(start_s, mid_s - 1.5), end_s, vad_filter=True)
                alt_words = merge_window_words(
                    [_extract_words_from_segments(sub1, start_s),
                     _extract_words_from_segments(sub2, max(start_s, mid_s - 1.5))],
                    [(start_s, min(end_s, mid_s + 1.5)),
                     (max(start_s, mid_s - 1.5), end_s)],
                    end_s,
                    overlap_s=3.0,
                )
            if alt_words:
                win_words = _append_missing_words(win_words, alt_words, pad_s=0.25)

            # Nếu vẫn còn khoảng trống có tiếng nói >= 3s (vd VAD bỏ sót nửa sau hoặc khoảng nghỉ đầu kéo ảo giác),
            # thử chạy trực tiếp với vad_filter=False (và lùi biên đầu +0.6s nếu dính nhạc nghỉ).
            for g0, g1 in _find_uncovered_speech_gaps(wav16, win_words, start_s, end_s, min_gap_s=3.0):
                gap_segs, gap_hal = _run_slice(max(start_s, g0 - 0.3), min(end_s, g1 + 0.3), vad_filter=False)
                gap_words = _extract_words_from_segments(gap_segs, max(start_s, g0 - 0.3))
                if not gap_words and gap_hal and (g1 - g0) > 2.0:
                    for shift in (0.6, 1.2):
                        s_try = g0 + shift
                        if g1 - s_try < 1.5:
                            break
                        gap_segs2, _ = _run_slice(s_try, min(end_s, g1 + 0.5), vad_filter=False)
                        gap_words = _extract_words_from_segments(gap_segs2, s_try)
                        if gap_words:
                            break
                if gap_words:
                    win_words = _append_missing_words(win_words, gap_words, pad_s=0.25)

        window_word_lists.append(win_words)
        window_bounds.append((start_s, end_s))

        if is_last:
            break
        start_s += step_s

    return merge_window_words(window_word_lists, window_bounds, total_s, overlap_s=overlap_s)


def _region_speech_stats(wav16: np.ndarray, t0: float, t1: float, sr: int = 16000) -> tuple[float, float]:
    """Đo p90 frame RMS và tỷ lệ frame có năng lượng giọng nói trong đoạn [t0, t1]."""
    i0 = max(0, int(t0 * sr))
    i1 = min(len(wav16), int(t1 * sr))
    seg = wav16[i0:i1]
    win = max(1, int(sr * 0.05))
    hop = max(1, int(sr * 0.02))
    if seg.size < win:
        rms_val = float(np.sqrt(np.mean(seg ** 2))) if seg.size else 0.0
        return rms_val, (1.0 if rms_val > 0.02 else 0.0)
    n_frames = max(1, (seg.size - win) // hop)
    frm = np.empty(n_frames, dtype=np.float32)
    for idx in range(n_frames):
        s = seg[idx * hop : idx * hop + win]
        frm[idx] = float(np.sqrt(np.mean(s ** 2)))
    return float(np.percentile(frm, 90)), float(np.mean(frm > 0.02))


def _expand_asr_words_for_alignment(
    words: list[tuple[str, float, float]],
) -> tuple[list[str], list[tuple[str, float, float]]]:
    """Chuẩn hoá từ ASR (kể cả số/%) sang từng âm tiết để SequenceMatcher khớp 1:1 với ref."""
    norm_tokens: list[str] = []
    raw_items: list[tuple[str, float, float]] = []
    sea_fn = None
    try:
        from audiobook_long import normalize_by_sea_g2p
        sea_fn = normalize_by_sea_g2p
    except Exception:
        sea_fn = None

    for wt, ws, we in words:
        cmp_str = sea_fn(wt) if (sea_fn and re.search(r"\d", wt)) else wt
        toks = normalize_for_cer(cmp_str).split()
        if not toks:
            continue
        dt = max(0.0, we - ws) / len(toks)
        for idx, tok in enumerate(toks):
            norm_tokens.append(tok)
            raw_items.append((tok, ws + idx * dt, ws + (idx + 1) * dt))
    return norm_tokens, raw_items


def _align_words_to_chunks(
    words: list[tuple[str, float, float]],
    chunks: list[tuple[str, bool]],
    total_audio_dur: float,
    *,
    cer_max: float = DEFAULT_CER_MAX,
    sec_per_syllable: float = DEFAULT_SEC_PER_SYLLABLE,
    wav16: Optional[np.ndarray] = None,
) -> list[dict[str, Any]]:
    """Căn chỉnh TOÀN CỤC chuỗi từ ASR với chuỗi từ kỳ vọng cả chương (SequenceMatcher).

    Không chia đoạn theo thời lượng ước tính — căn chỉnh trực tiếp ở mức từ toàn chương
    rồi phân về từng chunk theo chỉ số từ kỳ vọng.
    """
    n_chunks = len(chunks)
    if n_chunks == 0:
        return []

    ref_words: list[str] = []
    ref_chunk_id: list[int] = []
    chunk_ref_spans: list[tuple[int, int]] = []
    for ci, (ctext, _) in enumerate(chunks):
        toks = normalize_for_cer(ctext).split()
        s_idx = len(ref_words)
        ref_words.extend(toks)
        ref_chunk_id.extend([ci] * len(toks))
        chunk_ref_spans.append((s_idx, len(ref_words)))

    hyp_words, hyp_items = _expand_asr_words_for_alignment(words)
    chunk_hyp_items: list[list[tuple[str, float, float]]] = [[] for _ in range(n_chunks)]

    if ref_words and hyp_words:
        use_autojunk = max(len(ref_words), len(hyp_words)) > 1500
        sm = difflib.SequenceMatcher(None, ref_words, hyp_words, autojunk=use_autojunk)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if j1 >= j2:
                continue
            if i1 >= i2:
                # insert: gắn vào chunk tại vị trí i1
                target_c = ref_chunk_id[min(i1, len(ref_chunk_id) - 1)]
                chunk_hyp_items[target_c].extend(hyp_items[j1:j2])
                continue

            # Đếm số từ ref thuộc mỗi chunk trong [i1, i2) rồi chia slice hyp tỷ lệ theo từ ref
            c_counts: list[tuple[int, int]] = []
            cur_c = ref_chunk_id[i1]
            cur_n = 0
            for idx in range(i1, i2):
                c = ref_chunk_id[idx]
                if c == cur_c:
                    cur_n += 1
                else:
                    c_counts.append((cur_c, cur_n))
                    cur_c, cur_n = c, 1
            c_counts.append((cur_c, cur_n))

            total_ref_span = i2 - i1
            total_hyp_span = j2 - j1
            acc_ref = 0
            prev_j = j1
            for k_idx, (c_id, cnt) in enumerate(c_counts):
                acc_ref += cnt
                if k_idx == len(c_counts) - 1:
                    next_j = j2
                else:
                    next_j = j1 + round(total_hyp_span * acc_ref / total_ref_span)
                chunk_hyp_items[c_id].extend(hyp_items[prev_j:next_j])
                prev_j = next_j
    elif hyp_items:
        chunk_hyp_items[0].extend(hyp_items)

    records: list[dict[str, Any]] = []
    last_t = 0.0
    for i, (chunk_text, _) in enumerate(chunks):
        slice_words = chunk_hyp_items[i]
        hyp_text = " ".join(w[0] for w in slice_words).strip()
        if slice_words:
            start_s = slice_words[0][1]
            end_s = slice_words[-1][2]
            dur_s = max(0.0, end_s - start_s)
            last_t = end_s
        else:
            start_s = last_t
            end_s = last_t
            dur_s = 0.0

        qa = evaluate_transcript(
            chunk_text, hyp_text, dur_s,
            cer_max=cer_max, sec_per_syllable=sec_per_syllable,
        )
        exp_dur = float(qa.get("expected_duration") or 0.0)
        is_collapse = bool(
            (dur_s > 120.0)
            or (exp_dur >= 1.5 and dur_s > 5.0 * exp_dur)
        )
        if is_collapse:
            qa["raw_cer"] = qa["cer"]
            qa["cer"] = 0.0
            qa["wer"] = 0.0
            qa["repetitions"] = []
            qa["error_type"] = "alignment_collapse"
            qa["alignment_collapse"] = True
            qa["suspect"] = True
            qa["reason"] = (
                f"alignment_collapse ({format_timestamp(start_s)}–{format_timestamp(end_s)}, "
                f"{dur_s:.0f}s vs dự kiến {exp_dur:.1f}s)"
            )
        qa.update({
            "chunk_id": i,
            "text": chunk_text,
            "attempts": 1,
            "start_s": round(start_s, 2),
            "end_s": round(end_s, 2),
        })
        records.append(qa)

    # Phân biệt asr_gap vs lỗi đọc thật cho các chunk không có transcript
    if wav16 is not None and records:
        i = 0
        while i < len(records):
            r = records[i]
            if not r.get("transcript_norm") and r.get("syllables", 0) >= 2:
                j = i + 1
                while j < len(records) and not records[j].get("transcript_norm") and records[j].get("syllables", 0) >= 2:
                    j += 1
                gap_start = records[i - 1]["end_s"] if i > 0 else 0.0
                gap_end = records[j]["start_s"] if j < len(records) else total_audio_dur
                gap_dur = max(0.0, float(gap_end) - float(gap_start))
                sum_exp = sum(float(records[k].get("expected_duration", 0.0)) for k in range(i, j))
                if gap_dur >= max(0.5, 0.45 * sum_exp):
                    p90_rms, active_ratio = _region_speech_stats(wav16, gap_start, gap_end)
                    if p90_rms >= 0.025 and active_ratio >= 0.25:
                        for k in range(i, j):
                            records[k]["error_type"] = "asr_gap"
                            records[k]["asr_gap"] = True
                            records[k]["suspect"] = True
                            records[k]["reason"] = (
                                f"asr_gap (ASR bỏ sót vùng có tiếng [{gap_start:.1f}s..{gap_end:.1f}s], "
                                f"p90_rms={p90_rms:.3f})"
                            )
                i = j
            else:
                i += 1
    return records


def load_chapter_sidecar(sidecar_path: str) -> Optional[dict[str, Any]]:
    """Đọc file sidecar `chXX.chunks.json` ghi lúc tạo audio. Trả về None nếu không hợp lệ."""
    if not sidecar_path or not os.path.exists(sidecar_path):
        return None
    try:
        with open(sidecar_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        chunks = data.get("chunks")
        if not isinstance(chunks, list) or not chunks:
            return None
        for item in chunks:
            if not isinstance(item, dict) or "text_after_prepare" not in item:
                return None
            if "start_s" not in item or "end_s" not in item:
                return None
        return data
    except Exception:
        return None


def _align_words_by_sidecar(
    words: list[tuple[str, float, float]],
    sidecar_chunks: list[dict[str, Any]],
    total_audio_dur: float,
    *,
    cer_max: float = DEFAULT_CER_MAX,
    sec_per_syllable: float = DEFAULT_SEC_PER_SYLLABLE,
    wav16: Optional[np.ndarray] = None,
) -> list[dict[str, Any]]:
    """Gán từ ASR trực tiếp vào từng chunk theo timestamp thật từ sidecar (không căn chỉnh toàn cục)."""
    n_chunks = len(sidecar_chunks)
    if n_chunks == 0:
        return []
    buckets: list[list[str]] = [[] for _ in range(n_chunks)]
    bounds = [
        (float(c.get("start_s", 0.0)), float(c.get("end_s", 0.0)))
        for c in sidecar_chunks
    ]
    for wt, ws, we in words:
        mid = 0.5 * (ws + we)
        best_i = 0
        best_dist = float("inf")
        inside = []
        for idx, (cs, ce) in enumerate(bounds):
            if (cs - 0.15) <= mid <= (ce + 0.15):
                center = 0.5 * (cs + ce)
                inside.append((abs(mid - center), idx))
            else:
                dist = min(abs(mid - cs), abs(mid - ce))
                if dist < best_dist:
                    best_dist = dist
                    best_i = idx
        target = min(inside)[1] if inside else best_i
        buckets[target].append(wt)

    records: list[dict[str, Any]] = []
    for i, item in enumerate(sidecar_chunks):
        chunk_text = str(item.get("text_after_prepare") or "")
        cs, ce = bounds[i]
        dur_s = max(0.0, ce - cs)
        hyp_text = " ".join(buckets[i]).strip()
        qa = evaluate_transcript(
            chunk_text, hyp_text, dur_s,
            cer_max=cer_max, sec_per_syllable=sec_per_syllable,
        )
        if wav16 is not None and not qa.get("transcript_norm") and qa.get("syllables", 0) >= 2:
            exp_dur = float(qa.get("expected_duration") or 0.0)
            if dur_s >= max(0.5, 0.45 * exp_dur):
                p90_rms, active_ratio = _region_speech_stats(wav16, cs, ce)
                if p90_rms >= 0.025 and active_ratio >= 0.25:
                    qa["error_type"] = "asr_gap"
                    qa["asr_gap"] = True
                    qa["suspect"] = True
                    qa["reason"] = (
                        f"asr_gap (ASR bỏ sót vùng có tiếng [{cs:.1f}s..{ce:.1f}s], "
                        f"p90_rms={p90_rms:.3f})"
                    )
        qa.update({
            "chunk_id": int(item.get("chunk_id", i)),
            "text": chunk_text,
            "attempts": 1,
            "start_s": round(cs, 2),
            "end_s": round(ce, 2),
        })
        records.append(qa)
    return records


def _extract_audio_slice_ffmpeg_16k(
    audio_path: str,
    start_s: float,
    end_s: float,
) -> np.ndarray:
    """Cắt nhanh đoạn audio [start_s, end_s] sang mono float32 @ 16kHz bằng ffmpeg (fallback soundfile)."""
    from audiobook_long import _find_ffmpeg, _subprocess_kwargs

    s0 = max(0.0, float(start_s))
    dur = max(0.2, float(end_s) - s0)
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error",
            "-ss", f"{s0:.3f}",
            "-t", f"{dur:.3f}",
            "-i", audio_path,
            "-f", "f32le", "-acodec", "pcm_f32le", "-ar", "16000", "-ac", "1", "pipe:1",
        ]
        kw = _subprocess_kwargs()
        kw["text"] = False
        proc = subprocess.run(cmd, timeout=120, **kw)
        if proc.returncode == 0 and proc.stdout:
            return np.frombuffer(proc.stdout, dtype=np.float32).copy()

    import soundfile as sf
    wav, sr = sf.read(audio_path, dtype="float32")
    wav16 = _to_16k_mono(wav, sr)
    i0 = max(0, int(s0 * 16000))
    i1 = min(len(wav16), int((s0 + dur) * 16000))
    return wav16[i0:i1]


def _compute_confirm_window(
    records: list[dict[str, Any]],
    idx: int,
    total_dur: Optional[float] = None,
) -> tuple[float, float]:
    """Tính cửa sổ `[start đoạn trước - 2s, end đoạn sau + 2s]` để nghe xác nhận cục bộ."""
    n = len(records)
    cur = records[idx]
    cur_s = float(cur.get("start_s") or 0.0)
    cur_e = float(cur.get("end_s") or cur_s)

    prev_start: Optional[float] = None
    for j in range(idx - 1, -1, -1):
        js = float(records[j].get("start_s") or 0.0)
        je = float(records[j].get("end_s") or js)
        if je > js or js < cur_s:
            prev_start = js
            break
    if prev_start is None:
        prev_start = cur_s

    next_end: Optional[float] = None
    for j in range(idx + 1, n):
        js = float(records[j].get("start_s") or 0.0)
        je = float(records[j].get("end_s") or js)
        if je > js or je > cur_e:
            next_end = max(js, je)
            break
    if next_end is None:
        next_end = max(cur_s, cur_e)

    win_start = max(0.0, min(prev_start, cur_s) - 2.0)
    win_end = max(next_end, cur_e, win_start + 1.0) + 2.0
    if (win_end - win_start) < 6.0:
        local_idx = [k for k in (idx - 1, idx, idx + 1) if 0 <= k < n]
        sum_exp = sum(estimate_expected_duration(records[k].get("text", "")) for k in local_idx)
        pad = max(6.0, sum_exp)
        center = 0.5 * (prev_start + max(next_end, cur_e))
        win_start = max(0.0, center - pad)
        win_end = max(win_start + 8.0, center + pad)
    if total_dur is not None and total_dur > 0:
        win_end = min(float(total_dur), win_end)
        if win_end <= win_start:
            win_start = max(0.0, float(total_dur) - 10.0)
            win_end = float(total_dur)
    return round(win_start, 3), round(win_end, 3)


def _phrase_occurs_consecutively_in_expected(expected_text: str, phrase: str, count: int) -> bool:
    """Kiểm tra cụm từ lặp có thực sự xuất hiện lặp liên tiếp trong văn bản kỳ vọng hay không."""
    gram = normalize_for_cer(phrase).split()
    ref_words = normalize_for_cer(expected_text).split()
    if not gram or not ref_words:
        return False
    return _max_consecutive_ngram(ref_words, gram) >= count


def confirm_chunk_window(
    audio_source: Any,
    records: list[dict[str, Any]],
    idx: int,
    *,
    asr_model=None,
    cer_max: float = DEFAULT_CER_MAX,
    sec_per_syllable: float = DEFAULT_SEC_PER_SYLLABLE,
    total_dur: Optional[float] = None,
    language: str = "vi",
) -> dict[str, Any]:
    """Cắt audio cửa sổ 3 đoạn [prev_start-2s, next_end+2s], nghe lại bằng Whisper vad_filter=False và căn chỉnh cục bộ."""
    rec = dict(records[idx])
    win_start, win_end = _compute_confirm_window(records, idx, total_dur=total_dur)
    if isinstance(audio_source, str):
        slice_wav = _extract_audio_slice_ffmpeg_16k(audio_source, win_start, win_end)
    else:
        arr = np.asarray(audio_source, dtype=np.float32).reshape(-1)
        i0 = max(0, int(win_start * 16000))
        i1 = min(len(arr), int(win_end * 16000))
        slice_wav = arr[i0:i1]

    asr = asr_model or get_asr_model()
    local_indices = [k for k in (idx - 1, idx, idx + 1) if 0 <= k < len(records)]
    local_chunks = [(str(records[k].get("text") or ""), False) for k in local_indices]
    pos_in_local = local_indices.index(idx)

    _, segs = transcribe_audio(
        slice_wav, 16000, language=language, model=asr,
        vad_filter=False, word_timestamps=True, hallucination_silence_threshold=None,
    )
    local_words = _extract_words_from_segments(segs, win_start)
    # Nếu khoảng nhạc nghỉ đầu lát cắt kích hoạt ảo giác duy nhất cho cả lát cắt -> nhích +0.6s thử lại
    if not local_words and slice_wav.size > 16000 * 4:
        sl_rms = float(np.sqrt(np.mean(slice_wav ** 2)))
        if sl_rms > 0.015:
            _, segs2 = transcribe_audio(
                slice_wav[int(0.6 * 16000):], 16000, language=language, model=asr,
                vad_filter=False, word_timestamps=True, hallucination_silence_threshold=None,
            )
            local_words = _extract_words_from_segments(segs2, win_start + 0.6)

    local_dur = max(0.2, len(slice_wav) / 16000.0)
    local_records = _align_words_to_chunks(
        local_words, local_chunks, local_dur,
        cer_max=cer_max, sec_per_syllable=sec_per_syllable, wav16=slice_wav,
    )
    new_rec = local_records[pos_in_local]

    orig_cer = float(rec.get("raw_cer") if rec.get("raw_cer") is not None else (rec.get("cer") or 0.0))
    orig_reason = str(rec.get("raw_reason") or rec.get("reason") or "")
    had_rep = bool(rec.get("repetitions") or "lặp cụm từ" in orig_reason)

    rec["raw_cer"] = round(orig_cer, 4)
    if orig_reason and "raw_reason" not in rec:
        rec["raw_reason"] = orig_reason
    rec["confirm_checked"] = True
    rec["confirm_window"] = [round(win_start, 2), round(win_end, 2)]
    rec["confirm_transcript"] = new_rec.get("transcript", "")
    rec["confirm_cer"] = round(float(new_rec.get("cer") or 0.0), 4)
    rec["confirm_dur_ratio"] = new_rec.get("dur_ratio", 1.0)
    rec["confirm_reason"] = new_rec.get("reason", "")

    new_reps = [
        rep for rep in detect_phrase_repetition(new_rec.get("transcript", ""), rec.get("text", ""))
        if not _phrase_occurs_consecutively_in_expected(rec.get("text", ""), rep["phrase"], rep["count"])
    ]

    if had_rep:
        if new_reps:
            rec["confirmed"] = True
            rec["error_type"] = "real_error"
            rec["suspect"] = True
            rec["repetitions"] = new_reps
            rec["transcript"] = new_rec.get("transcript", rec.get("transcript", ""))
            rec["transcript_norm"] = new_rec.get("transcript_norm", rec.get("transcript_norm", ""))
            rec["cer"] = new_rec.get("cer", orig_cer)
            rec["wer"] = new_rec.get("wer", rec.get("wer", 0.0))
            rec["dur_ratio"] = new_rec.get("dur_ratio", rec.get("dur_ratio", 1.0))
            if new_rec.get("start_s", 0.0) or new_rec.get("end_s", 0.0):
                rec["start_s"] = new_rec["start_s"]
                rec["end_s"] = new_rec["end_s"]
            rec["reason"] = new_rec.get("reason") or orig_reason or "lặp cụm từ"
        elif not new_rec.get("suspect"):
            rec["confirmed"] = False
            rec["error_type"] = "scan_artifact"
            rec["suspect"] = False
            rec["repetitions"] = []
            rec["transcript"] = new_rec.get("transcript", "")
            rec["transcript_norm"] = new_rec.get("transcript_norm", "")
            rec["cer"] = new_rec.get("cer", 0.0)
            rec["wer"] = new_rec.get("wer", 0.0)
            rec["dur_ratio"] = new_rec.get("dur_ratio", 1.0)
            rec["reason"] = f"scan_artifact (nghe lại không lặp, CER={float(new_rec.get('cer') or 0.0):.2%}; trước: {orig_reason})"
        elif _classify_error_severity(new_rec) == "heavy":
            rec["confirmed"] = True
            rec["error_type"] = "real_error"
            rec["suspect"] = True
            rec["repetitions"] = []
            rec.update({k: new_rec[k] for k in ("transcript", "transcript_norm", "cer", "wer", "duration", "dur_ratio", "reason") if k in new_rec})
        else:
            rec["confirmed"] = False
            rec["error_type"] = "real_error"
            rec["suspect"] = True
            rec["repetitions"] = []
            rec.update({k: new_rec[k] for k in ("transcript", "transcript_norm", "cer", "wer", "duration", "dur_ratio") if k in new_rec})
            rec["reason"] = f"{new_rec.get('reason', '')} (hạ từ nặng, trước: {orig_reason})".strip()
        return rec

    # Lỗi nặng không phải lặp cụm từ (nuốt chữ / sai chữ nặng / mất lời)
    if not new_rec.get("suspect") or new_rec.get("error_type") == "ok":
        rec["confirmed"] = False
        rec["error_type"] = "scan_artifact"
        rec["suspect"] = False
        rec["repetitions"] = []
        rec["transcript"] = new_rec.get("transcript", "")
        rec["transcript_norm"] = new_rec.get("transcript_norm", "")
        rec["cer"] = new_rec.get("cer", 0.0)
        rec["wer"] = new_rec.get("wer", 0.0)
        rec["dur_ratio"] = new_rec.get("dur_ratio", 1.0)
        rec["reason"] = f"scan_artifact (nghe lại CER={float(new_rec.get('cer') or 0.0):.2%}; trước: {orig_reason})"
    elif _classify_error_severity(new_rec) == "heavy":
        rec["confirmed"] = True
        rec["error_type"] = "real_error"
        rec["suspect"] = True
        rec["repetitions"] = new_reps
        for k in ("transcript", "transcript_norm", "cer", "wer", "duration", "dur_ratio", "reason"):
            if k in new_rec:
                rec[k] = new_rec[k]
        if new_rec.get("start_s", 0.0) or new_rec.get("end_s", 0.0):
            rec["start_s"] = new_rec["start_s"]
            rec["end_s"] = new_rec["end_s"]
    else:
        rec["confirmed"] = False
        rec["error_type"] = "real_error"
        rec["suspect"] = True
        rec["repetitions"] = []
        for k in ("transcript", "transcript_norm", "cer", "wer", "duration", "dur_ratio"):
            if k in new_rec:
                rec[k] = new_rec[k]
        rec["reason"] = f"{new_rec.get('reason', '')} (hạ từ nặng, trước CER={orig_cer:.1%})".strip()
    return rec


def select_confirm_target_indices(
    records: list[dict[str, Any]],
    *,
    chapter_status: str = "ok",
    include_checked: bool = False,
) -> list[int]:
    """Chọn các chunk mức nặng (và đoạn kề bị dồn chữ) cần chạy lượt xác nhận."""
    if chapter_status in ("text_mismatch", "mapped"):
        return []
    targets: set[int] = set()
    n = len(records)
    for i, r in enumerate(records):
        if not include_checked and r.get("confirm_checked"):
            continue
        et = r.get("error_type", "ok")
        reason = str(r.get("reason") or "")
        has_rep = bool(r.get("repetitions") or "lặp cụm từ" in reason)
        if chapter_status == "text_changed":
            if has_rep and et == "real_error":
                targets.add(i)
            continue
        if chapter_status == "alignment_collapse" and not r.get("transcript_norm"):
            continue
        if et == "real_error" and r.get("suspect") and _classify_error_severity(r) == "heavy":
            targets.add(i)
            # Đưa thêm đoạn kề đang bị dồn/lỗi đọc (nhưng không kéo đoạn collapse hàng chục phút hay đoạn rỗng sau collapse)
            for nb in (i - 1, i + 1):
                if 0 <= nb < n:
                    nr = records[nb]
                    if not include_checked and nr.get("confirm_checked"):
                        continue
                    if chapter_status == "alignment_collapse" and not nr.get("transcript_norm"):
                        continue
                    dur_nb = float(nr.get("end_s") or 0.0) - float(nr.get("start_s") or 0.0)
                    dr_nb = float(nr.get("dur_ratio") or 1.0)
                    if nr.get("error_type") == "real_error" and nr.get("suspect") and dur_nb <= 60.0 and (dr_nb > 1.8 or dr_nb < 0.5):
                        targets.add(nb)
    return sorted(targets)


def confirm_records_in_chapter(
    audio_source: Any,
    records: list[dict[str, Any]],
    *,
    chapter_status: str = "ok",
    asr_model=None,
    cer_max: float = DEFAULT_CER_MAX,
    total_dur: Optional[float] = None,
    include_checked: bool = False,
    language: str = "vi",
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Chạy lượt xác nhận cho các đoạn lỗi nặng trong danh sách records của 1 chương."""
    targets = select_confirm_target_indices(
        records, chapter_status=chapter_status, include_checked=include_checked
    )
    updated = [dict(r) for r in records]
    stats = {"targeted": len(targets), "confirmed": 0, "scan_artifact": 0, "downgraded": 0}
    if not targets:
        return updated, stats

    asr = asr_model or get_asr_model()
    for idx in targets:
        new_r = confirm_chunk_window(
            audio_source, updated, idx,
            asr_model=asr, cer_max=cer_max, total_dur=total_dur, language=language,
        )
        updated[idx] = new_r
        if new_r.get("confirmed"):
            stats["confirmed"] += 1
        elif new_r.get("error_type") == "scan_artifact":
            stats["scan_artifact"] += 1
        else:
            stats["downgraded"] += 1
    return updated, stats


def detect_chapter_text_mismatch(
    chunks: list[tuple[str, bool]],
    words: list[tuple[str, float, float]],
    records: list[dict[str, Any]],
    *,
    vi_mtime: float = 0.0,
    mp3_mtime: float = 0.0,
) -> dict[str, Any]:
    """Phát hiện chương bị lệch văn bản (`text_mismatch`), đổi văn phong (`text_changed`) hoặc dồn căn chỉnh (`alignment_collapse`)."""
    ref_words = " ".join(normalize_for_cer(ctext) for ctext, _ in chunks).split()
    hyp_words, _ = _expand_asr_words_for_alignment(words)
    len_ratio = len(hyp_words) / max(1, len(ref_words))
    use_autojunk = max(len(ref_words), len(hyp_words)) > 800
    similarity = (
        difflib.SequenceMatcher(None, ref_words, hyp_words, autojunk=use_autojunk).ratio()
        if (ref_words or hyp_words) else 1.0
    )
    empty_count = sum(
        1 for r in records
        if not r.get("transcript_norm") or r.get("start_s") == r.get("end_s")
    )
    empty_ratio = empty_count / max(1, len(records))
    collapse_n = sum(1 for r in records if r.get("error_type") == "alignment_collapse")
    vi_newer = bool(vi_mtime > mp3_mtime and vi_mtime > 0 and mp3_mtime > 0)

    if vi_newer and 0.70 <= len_ratio <= 1.40 and empty_ratio <= 0.20 and TEXT_CHANGED_SIM_MIN <= similarity < TEXT_CHANGED_SIM_MAX:
        status = "text_changed"
    elif collapse_n > 0 and 0.70 <= len_ratio <= 1.40 and similarity >= 0.35:
        status = "alignment_collapse"
    elif len_ratio < 0.70 or len_ratio > 1.40 or similarity < 0.60 or empty_ratio > 0.20:
        status = "text_mismatch"
    else:
        status = "ok"

    return {
        "status": status,
        "len_ratio": round(len_ratio, 3),
        "similarity": round(similarity, 3),
        "empty_ratio": round(empty_ratio, 3),
        "ref_syllables": len(ref_words),
        "hyp_syllables": len(hyp_words),
        "vi_md_newer_than_mp3": vi_newer,
    }


def reclassify_chapter_report_from_json(
    report_data: dict[str, Any],
    *,
    vi_mtime: Optional[float] = None,
    mp3_mtime: Optional[float] = None,
) -> tuple[str, dict[str, Any], bool]:
    """Tính lại trạng thái `text_changed`/`text_mismatch`/`alignment_collapse`/`ok` từ JSON đã lưu (KHÔNG transcribe lại)."""
    chunks = report_data.get("chunks") or []
    mi = dict(report_data.get("mismatch_info") or {})
    old_status = str(report_data.get("status") or "ok")

    if vi_mtime is not None and mp3_mtime is not None and vi_mtime > 0 and mp3_mtime > 0:
        vi_newer = bool(vi_mtime > mp3_mtime)
    else:
        vi_newer = bool(mi.get("vi_md_newer_than_mp3"))

    if "similarity" not in mi or "len_ratio" not in mi or "empty_ratio" not in mi:
        ref_words = " ".join(
            normalize_for_cer(c.get("text") or c.get("expected_norm") or "") for c in chunks
        ).split()
        hyp_words = " ".join(
            str(c.get("transcript_norm") or normalize_for_cer(c.get("transcript") or "")) for c in chunks
        ).split()
        len_ratio = len(hyp_words) / max(1, len(ref_words))
        use_autojunk = max(len(ref_words), len(hyp_words)) > 800
        similarity = (
            difflib.SequenceMatcher(None, ref_words, hyp_words, autojunk=use_autojunk).ratio()
            if (ref_words or hyp_words) else 1.0
        )
        empty_ratio = sum(
            1 for c in chunks if not c.get("transcript_norm") or c.get("start_s") == c.get("end_s")
        ) / max(1, len(chunks))
    else:
        len_ratio = float(mi.get("len_ratio", 1.0))
        similarity = float(mi.get("similarity", 1.0))
        empty_ratio = float(mi.get("empty_ratio", 0.0))

    collapse_n = sum(1 for c in chunks if c.get("error_type") == "alignment_collapse")
    if old_status == "mapped":
        new_status = "mapped"
    elif report_data.get("sidecar_used"):
        new_status = "ok"
    elif vi_newer and 0.70 <= len_ratio <= 1.40 and empty_ratio <= 0.20 and TEXT_CHANGED_SIM_MIN <= similarity < TEXT_CHANGED_SIM_MAX:
        new_status = "text_changed"
    elif collapse_n > 0 and 0.70 <= len_ratio <= 1.40 and similarity >= 0.35:
        new_status = "alignment_collapse"
    elif len_ratio < 0.70 or len_ratio > 1.40 or similarity < 0.60 or empty_ratio > 0.20:
        new_status = "text_mismatch"
    else:
        new_status = "ok"

    mi.update({
        "status": new_status,
        "len_ratio": round(len_ratio, 3),
        "similarity": round(similarity, 3),
        "empty_ratio": round(empty_ratio, 3),
        "vi_md_newer_than_mp3": vi_newer,
    })
    return new_status, mi, (new_status != old_status)


def _find_best_matching_chapter(
    words: list[tuple[str, float, float]],
    all_chapters: list[dict[str, Any]],
    all_lines: list[str],
    current_ch_idx: int,
    resolved_slug: str,
    offset: int,
) -> Optional[tuple[str, float]]:
    """Thử tìm xem transcript của MP3 có khớp với một chương khác trong vi.md không (khi lệch mục lục)."""
    from audiobook_long import extract_chapter_text, smart_chunk

    hyp_words, _ = _expand_asr_words_for_alignment(words)
    if len(hyp_words) < 15:
        return None
    best_match: Optional[tuple[str, float]] = None
    best_sim = 0.0
    for idx, cand in enumerate(all_chapters):
        if idx == current_ch_idx:
            continue
        mp3_cand_num = idx + 1 - offset
        paras = extract_chapter_text(
            all_lines, cand["line_start"], cand["line_end"],
            include_title=True, slug=resolved_slug,
            chapter_num=(mp3_cand_num if mp3_cand_num > 0 else idx + 1),
        )
        c_chunks = smart_chunk(paras)
        if not c_chunks:
            continue
        c_ref_words = " ".join(normalize_for_cer(ct) for ct, _ in c_chunks).split()
        if not c_ref_words:
            continue
        lr = len(hyp_words) / len(c_ref_words)
        if lr < 0.70 or lr > 1.40:
            continue
        # So sánh 250 từ đầu trước cho nhanh (<1ms/chương), sau đó mới chấm toàn chương cho ứng viên tốt
        head_sim = difflib.SequenceMatcher(None, c_ref_words[:250], hyp_words[:250], autojunk=False).ratio()
        if head_sim < 0.45:
            continue
        sim = difflib.SequenceMatcher(None, c_ref_words[:1500], hyp_words[:1500], autojunk=True).ratio()
        if sim >= 0.60 and sim > best_sim:
            best_sim = sim
            label = f"ch{mp3_cand_num:02d}" if mp3_cand_num > 0 else f"idx{idx}"
            best_match = (label, round(sim, 3))
    return best_match


def _detect_chapter_offset(
    all_chapters: list[dict],
    audio_dir: str,
    resolved_slug: str,
    asr,
) -> int:
    """Phát hiện độ lệch chỉ số giữa chXX.mp3 và chapters trong vi.md (vd front-matter bị cắt).

    Thử đọc 15 giây đầu của ch01.mp3, so sánh với tiêu đề chapters[0] và chapters[1].
    Trả về offset (0 hoặc 1).
    """
    if len(all_chapters) < 2:
        return 0
    mp3_files = [
        fn for fn in os.listdir(audio_dir)
        if re.match(rf"^(?:{re.escape(resolved_slug)}-)?ch\d+\.mp3$", fn)
    ]
    if len(mp3_files) == len(all_chapters):
        return 0

    ch1_mp3 = os.path.join(audio_dir, "ch01.mp3")
    if not os.path.exists(ch1_mp3):
        ch1_mp3 = os.path.join(audio_dir, f"{resolved_slug}-ch01.mp3")
    if not os.path.exists(ch1_mp3):
        return 0

    try:
        wav16 = _decode_audio_ffmpeg_16k(ch1_mp3)[: 16000 * 15]
        head_txt, _ = transcribe_audio(wav16, 16000, language="vi", model=asr, vad_filter=False)
        head_norm = normalize_for_cer(head_txt)[:120]
        if not head_norm:
            return 0
        t0 = normalize_for_cer(all_chapters[0].get("title", ""))
        t1 = normalize_for_cer(all_chapters[1].get("title", ""))
        # Kiểm tra prefix khớp đầu file audio
        cer0 = compute_cer(t0, head_norm[: max(len(t0), 10)])
        cer1 = compute_cer(t1, head_norm[: max(len(t1), 10)])
        if cer1 + 0.15 < cer0:
            print(
                f"   ℹ️  Tự động căn chỉnh offset +1 cho MP3 ({len(mp3_files)} MP3 vs "
                f"{len(all_chapters)} heading): ch01.mp3 khớp '{all_chapters[1]['title']}'"
            )
            return 1
    except Exception:
        pass
    return 0


def _is_chapter_report_fresh(report_path: str, mp3_path: str) -> bool:
    """Kiểm tra file chXX.json đã tồn tại, đúng schema v3 (text_mismatch/alignment_collapse) và mới hơn MP3."""
    if not os.path.exists(report_path) or not os.path.exists(mp3_path):
        return False
    try:
        if os.path.getmtime(report_path) < os.path.getmtime(mp3_path):
            return False
        with open(report_path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return isinstance(d, dict) and int(d.get("schema_version") or 0) >= 3
    except Exception:
        return False


def discover_audiobook_books(*, has_audio_only: bool = False) -> list[dict[str, Any]]:
    """Tìm danh sách sách đã có audiobook trong output/books/*/metadata.json.

    Mặc định lấy các sách có `has_audio=true` (ưu tiên trước) HOẶC có file `ch*.mp3`
    trong `audiobook/` (phòng trường hợp metadata bị app ghi đè `has_audio=false`).
    Truyền `has_audio_only=True` để chỉ lấy sách có `has_audio=true`.
    """
    books_root = os.path.join(PROJECT_ROOT, "output", "books")
    if not os.path.isdir(books_root):
        return []
    found: list[dict[str, Any]] = []
    for name in sorted(os.listdir(books_root)):
        bdir = os.path.join(books_root, name)
        mpath = os.path.join(bdir, "metadata.json")
        if not os.path.isdir(bdir) or not os.path.exists(mpath):
            continue
        try:
            with open(mpath, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            continue
        has_audio_flag = bool(meta.get("has_audio"))
        if has_audio_only and not has_audio_flag:
            continue
        adir = os.path.join(bdir, "audiobook")
        mp3s = (
            sorted(fn for fn in os.listdir(adir) if fn.lower().endswith(".mp3"))
            if os.path.isdir(adir)
            else []
        )
        if not has_audio_flag and not mp3s:
            continue
        slug = str(meta.get("slug") or name).strip()
        found.append({
            "slug": slug,
            "title": str(meta.get("title") or name).strip(),
            "book_dir": bdir,
            "has_audio_flag": has_audio_flag,
            "mp3_count": len(mp3s),
        })
    # Sắp xếp sách có has_audio=true lên trước để hoàn tất sớm nhất
    found.sort(key=lambda b: (not b["has_audio_flag"], b["slug"]))
    return found


def _classify_real_error_kind(chunk_rec: dict[str, Any]) -> str:
    """Phân loại lỗi đọc thật: lặp / nuốt chữ / sai chữ."""
    reason = str(chunk_rec.get("reason") or "")
    if chunk_rec.get("repetitions") or "lặp cụm từ" in reason or "lặp" in reason:
        return "lặp"
    if "nuốt chữ" in reason or "ASR không nghe thấy lời" in reason:
        return "nuốt chữ"
    return "sai chữ"


def write_all_books_summary_md(
    books: Optional[list[dict[str, Any]]] = None,
    *,
    cer_max: float = DEFAULT_CER_MAX,
    out_path: Optional[str] = None,
) -> str:
    """Tổng hợp báo cáo tất cả sách đã quét ASR vào working/qa_audio/_all_books.md."""
    qa_root = os.path.join(PROJECT_ROOT, "working", "qa_audio")
    os.makedirs(qa_root, exist_ok=True)
    if out_path is None:
        out_path = os.path.join(qa_root, "_all_books.md")
    if books is None:
        books = discover_audiobook_books(has_audio_only=False)

    book_summaries: list[dict[str, Any]] = []
    for b in books:
        slug = b["slug"]
        qdir = os.path.join(qa_root, slug)
        ch_files = (
            sorted(
                fn for fn in os.listdir(qdir)
                if re.match(r"^ch\d+\.json$", fn)
            )
            if os.path.isdir(qdir)
            else []
        )
        ch_records: list[dict[str, Any]] = []
        valid_reading_chunks: list[dict[str, Any]] = []
        collapse_chunks: list[dict[str, Any]] = []
        mismatch_chapters: list[dict[str, Any]] = []
        changed_chapters: list[dict[str, Any]] = []
        changed_rep_chunks: list[dict[str, Any]] = []
        collapse_chapter_n = 0

        for fn in ch_files:
            try:
                with open(os.path.join(qdir, fn), "r", encoding="utf-8") as f:
                    cd = json.load(f)
                ch_records.append(cd)
                st = cd.get("status", "ok")
                ch_num = cd.get("chapter", fn[:-5])
                ch_label = f"ch{ch_num:02d}" if isinstance(ch_num, int) else str(ch_num)
                if st in ("text_mismatch", "mapped"):
                    mismatch_chapters.append(cd)
                    continue
                if st == "text_changed":
                    changed_chapters.append(cd)
                    for c in cd.get("chunks", []):
                        if c.get("confirmed") and (c.get("repetitions") or "lặp cụm từ" in str(c.get("reason") or "")):
                            item = dict(c)
                            item["_ch_num"] = ch_num
                            item["_ch_label"] = ch_label
                            changed_rep_chunks.append(item)
                    continue
                if st == "alignment_collapse" or int(cd.get("alignment_collapse_chunks", 0)) > 0:
                    collapse_chapter_n += 1
                for c in cd.get("chunks", []):
                    item = dict(c)
                    item["_ch_num"] = ch_num
                    item["_ch_label"] = ch_label
                    et = c.get("error_type", "ok")
                    if et == "alignment_collapse":
                        collapse_chunks.append(item)
                    elif et not in ("asr_gap", "scan_artifact") and not (st == "alignment_collapse" and not c.get("transcript_norm")):
                        valid_reading_chunks.append(item)
            except Exception:
                continue

        avg_cer = (
            sum(float(c.get("cer") or 0.0) for c in valid_reading_chunks) / len(valid_reading_chunks)
            if valid_reading_chunks else 0.0
        )
        asr_gap_n = sum(int(cd.get("asr_gap_chunks", 0)) for cd in ch_records)
        scan_artifact_n = sum(int(cd.get("scan_artifact_chunks", 0)) for cd in ch_records)
        real_errs = [
            c for c in valid_reading_chunks
            if c.get("suspect") and c.get("error_type") == "real_error"
        ]
        heavy_errs = [c for c in real_errs if _classify_error_severity(c) == "heavy"] + changed_rep_chunks
        confirmed_heavy_n = sum(1 for c in heavy_errs if c.get("confirmed"))
        heavy_n = len(heavy_errs)
        light_n = sum(1 for c in real_errs if _classify_error_severity(c) == "light")
        has_any_confirm = any(bool(cd.get("confirm_applied")) for cd in ch_records)

        # Chương gợi ý tạo lại: chỉ tính lỗi nặng confirmed=True khi đã qua lượt xác nhận
        regen_chapters = []
        for cd in ch_records:
            st = cd.get("status", "ok")
            if st in ("text_mismatch", "mapped"):
                continue
            ch_num = cd.get("chapter")
            if cd.get("confirm_applied"):
                ch_conf_heavy = sum(
                    1 for c in cd.get("chunks", [])
                    if c.get("confirmed")
                    and (
                        c.get("error_type") == "real_error"
                        or (st == "text_changed" and (c.get("repetitions") or "lặp cụm từ" in str(c.get("reason") or "")))
                    )
                )
                rec = ch_conf_heavy >= 1
                h_n = ch_conf_heavy
                l_n = int(cd.get("light_error_chunks", 0))
                sev = "nặng" if rec else cd.get("regen_severity", "-")
            elif st == "text_changed":
                rec = False
                h_n = 0
                l_n = 0
                sev = "text_changed"
            elif "regen_recommended" in cd:
                rec = bool(cd.get("regen_recommended"))
                h_n = int(cd.get("heavy_error_chunks", 0))
                l_n = int(cd.get("light_error_chunks", 0))
                sev = cd.get("regen_severity", "-")
            else:
                h_n = int(cd.get("real_error_chunks", 0))
                l_n = 0
                rec = bool(h_n >= 3 or cd.get("avg_cer", 0.0) > 0.05)
                sev = "nặng" if cd.get("avg_cer", 0.0) > 0.10 else ("nhẹ" if rec else "đạt")
            if rec:
                regen_chapters.append((ch_num, h_n, l_n, float(cd.get("avg_cer", 0.0)), sev))

        regen_chapters.sort(key=lambda x: (0 if str(x[4]).startswith("nặng") else 1, -x[3]))
        worst10 = sorted(
            (real_errs + changed_rep_chunks) or valid_reading_chunks,
            key=lambda c: float(c.get("cer") or 0.0),
            reverse=True,
        )[:10]
        high_cer_reason = ""
        if valid_reading_chunks and avg_cer > 0.10:
            if collapse_chapter_n > 0:
                high_cer_reason = f"có {collapse_chapter_n} chương alignment_collapse / lặp bản dịch chưa khử"
            else:
                high_cer_reason = "nhiều lỗi đọc thật trên chương hợp lệ cần tạo lại"

        book_summaries.append({
            **b,
            "scanned_chapters": len(ch_records),
            "valid_chapters": len(ch_records) - len(mismatch_chapters) - len(changed_chapters),
            "mismatch_chapters": mismatch_chapters,
            "changed_chapters": changed_chapters,
            "collapse_chapter_n": collapse_chapter_n,
            "collapse_chunks": collapse_chunks,
            "valid_chunks": len(valid_reading_chunks),
            "avg_cer": avg_cer,
            "heavy_n": confirmed_heavy_n if has_any_confirm else heavy_n,
            "raw_heavy_n": heavy_n,
            "confirmed_heavy_n": confirmed_heavy_n,
            "has_any_confirm": has_any_confirm,
            "light_n": light_n,
            "scan_artifact_n": scan_artifact_n,
            "asr_gap_n": asr_gap_n,
            "regen_chapters": regen_chapters,
            "worst10": worst10,
            "high_cer_reason": high_cer_reason,
        })

    lines = [
        "# Tổng hợp ASR QA toàn bộ audiobook (`--scan` + lượt xác nhận, chỉ báo cáo — KHÔNG `--fix`)",
        "",
        f"- Tổng số sách phát hiện có audio: **{len(book_summaries)}** "
        f"(`has_audio=true` trong metadata: {sum(1 for b in book_summaries if b['has_audio_flag'])})",
        "",
        "## Bảng tổng quan từng sách",
        "",
        "| Slug | `has_audio` | Quét / MP3 | CER đọc thật | `text_mismatch` | `text_changed` | `alignment_collapse` | `scan_artifact` | Lỗi nặng / nhẹ | `asr_gap` | Chương gợi ý tạo lại |",
        "|---|:---:|---:|---:|---:|---:|---:|---:|---|---:|---:|",
    ]
    for bs in book_summaries:
        ha = "true" if bs["has_audio_flag"] else "false*"
        cer_str = f"{bs['avg_cer']:.2%}" if bs["valid_chunks"] else "-"
        err_hl = (
            f"**{bs['confirmed_heavy_n']}** / {bs['light_n']}"
            if bs["has_any_confirm"]
            else f"**{bs['heavy_n']}** / {bs['light_n']}"
        )
        lines.append(
            f"| `{bs['slug']}` | {ha} | {bs['scanned_chapters']}/{bs['mp3_count']} | "
            f"{cer_str} | {len(bs['mismatch_chapters'])} | {len(bs['changed_chapters'])} | {bs['collapse_chapter_n']} | "
            f"{bs['scan_artifact_n']} | {err_hl} | {bs['asr_gap_n']} | {len(bs['regen_chapters'])} |"
        )
    lines.extend([
        "",
        "### Chú thích phân loại",
        "- `*`: metadata `has_audio=false` nhưng thư mục `audiobook/` đã có MP3 thực tế.",
        "- **`text_mismatch`**: MP3 lệch hoàn toàn hoặc lệch mục lục với `vi.md` hiện tại (`similarity < 0.60`, `len_ratio` ngoài `0.70–1.40` hoặc `empty_ratio > 0.20`); loại khỏi `CER đọc thật` và gợi ý tạo lại.",
        "- **`text_changed`**: `vi.md` mới hơn MP3 (`vi_md_newer_than_mp3=True`) với `similarity` trong `[0.55, 0.80)` (bản dịch mới diễn đạt lại câu chữ trên cùng nguyên tác); loại khỏi `CER đọc thật`, nhưng **vẫn giữ báo** các đoạn `lặp cụm từ` đã xác nhận (`confirmed=True`).",
        "- **`alignment_collapse`**: một đoạn bị căn chỉnh dồn quá dài (`> 120s` hoặc `> 5×` dự kiến, thường do trùng lặp trong bản dịch); tách riêng khỏi CER từng câu.",
        "- **`scan_artifact`**: đoạn trước đó bị báo nặng do cắt/lọc/căn chỉnh cửa sổ 30s, khi nghe xác nhận cục bộ (`[prev-2s..next+2s]`, `vad_filter=False`) đã đọc đúng bình thường; loại khỏi CER và gợi ý tạo lại.",
        "- **`asr_gap`**: Whisper bỏ sót vùng có năng lượng giọng nói; loại khỏi CER đọc thật.",
        "- **Chương gợi ý tạo lại**: chỉ tính các chương có lỗi đọc nặng **đã xác nhận (`confirmed=True`)** khi đã chạy lượt xác nhận.",
        "",
    ])

    for bs in book_summaries:
        if not bs["scanned_chapters"]:
            continue
        cer_s = f"{bs['avg_cer']:.2%}" if bs["valid_chunks"] else "-"
        hl_label = (
            f"Lỗi nặng (xác nhận)/nhẹ: **{bs['confirmed_heavy_n']}/{bs['light_n']}**"
            if bs["has_any_confirm"]
            else f"Lỗi nặng/nhẹ: **{bs['heavy_n']}/{bs['light_n']}**"
        )
        lines.extend([
            f"## `{bs['slug']}` — {bs['title']}",
            "",
            f"- Đã quét: **{bs['scanned_chapters']}/{bs['mp3_count']}** chương "
            f"(hợp lệ: {bs['valid_chapters']}, `text_mismatch`: {len(bs['mismatch_chapters'])}, `text_changed`: {len(bs['changed_chapters'])}, `alignment_collapse`: {bs['collapse_chapter_n']}) | "
            f"CER đọc thật: **{cer_s}** | {hl_label} | `scan_artifact`: **{bs['scan_artifact_n']}** | `asr_gap`: **{bs['asr_gap_n']}**",
            "",
        ])
        if bs["high_cer_reason"]:
            lines.append(f"- **Giải thích CER > 10%**: {bs['high_cer_reason']}.")
        if bs["changed_chapters"]:
            ch_nums = [
                f"ch{cd['chapter']:02d}" if isinstance(cd.get("chapter"), int) else str(cd.get("chapter", "?"))
                for cd in bs["changed_chapters"][:12]
            ]
            more_ch = f" (+{len(bs['changed_chapters']) - 12} chương nữa)" if len(bs["changed_chapters"]) > 12 else ""
            lines.append(
                f"- **Chương đổi văn phong (`text_changed`, {len(bs['changed_chapters'])})**: "
                f"{', '.join(ch_nums)}{more_ch} *(`vi.md` mới hơn MP3 cũ, loại khỏi CER đọc thật; vẫn giữ kiểm lặp cụm từ)*"
            )
        if bs["mismatch_chapters"]:
            mm_strs = []
            for cd in bs["mismatch_chapters"][:12]:
                cn = cd.get("chapter", "?")
                cs = f"ch{cn:02d}" if isinstance(cn, int) else str(cn)
                mp = f"→{cd['mapped_to']}" if cd.get("mapped_to") else ""
                mm_strs.append(f"{cs}{mp}")
            more_mm = f" (+{len(bs['mismatch_chapters']) - 12} chương nữa)" if len(bs["mismatch_chapters"]) > 12 else ""
            lines.append(
                f"- **Chương lệch văn bản (`text_mismatch`, {len(bs['mismatch_chapters'])})**: "
                f"{', '.join(mm_strs)}{more_mm} *(cần quét lại sau khi có sidecar / văn bản đã đổi)*"
            )

        if bs["collapse_chunks"]:
            col_strs = [
                f"{c['_ch_label']}#{c.get('chunk_id')} (`{format_timestamp(c.get('start_s', 0.0))}–{format_timestamp(c.get('end_s', 0.0))}`)"
                for c in bs["collapse_chunks"][:10]
            ]
            lines.append(
                f"- **Dồn căn chỉnh (`alignment_collapse`, {len(bs['collapse_chunks'])} đoạn — cần nghe kiểm / nghi lặp bản dịch)**: "
                f"{', '.join(col_strs)}"
            )

        if bs["regen_chapters"]:
            ch_list = ", ".join(
                f"ch{c[0]:02d} [{c[4]}] ({c[1]} nặng/{c[2]} nhẹ, CER {c[3]:.2%})"
                for c in bs["regen_chapters"][:25]
                if isinstance(c[0], int)
            )
            more = f" (+{len(bs['regen_chapters']) - 25} chương nữa)" if len(bs["regen_chapters"]) > 25 else ""
            lines.append(f"- **Chương gợi ý tạo lại ({len(bs['regen_chapters'])})**: {ch_list}{more}")
        else:
            lines.append("- **Chương gợi ý tạo lại**: Không có.")

        if bs["worst10"]:
            lines.extend([
                "",
                "### Top 10 chỗ tệ nhất (chương hợp lệ)",
                "",
                "| Chương | Timestamp | CER | Mức | Loại | Lý do | Kỳ vọng (trích) |",
                "|---|---|---:|:---:|---|---|---|",
            ])
            for c in bs["worst10"]:
                ts = format_timestamp(c.get("start_s", 0.0))
                sev = "nặng" if (c.get("suspect") and _classify_error_severity(c) == "heavy") else ("nhẹ" if c.get("suspect") else "ok")
                kind = _classify_real_error_kind(c) if c.get("suspect") else "ok"
                reason = (c.get("reason") or "-").replace("|", " ")
                txt = (c.get("text") or "").replace("|", " ")[:60]
                lines.append(
                    f"| {c.get('_ch_label', '?')} | `{ts}` | {float(c.get('cer') or 0.0):.2%} | {sev} | {kind} | {reason} | {txt} |"
                )
        lines.append("")

    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, out_path)
    return out_path


def scan_book(
    slug: str,
    *,
    chapters_filter: Optional[list[int]] = None,
    cer_max: float = DEFAULT_CER_MAX,
    fix: bool = False,
    gpu: bool = False,
    model_name: Optional[str] = None,
    resume: bool = True,
    asr_model=None,
    on_chapter_done=None,
    audio_dir_override: Optional[str] = None,
    confirm: bool = True,
) -> dict[str, Any]:
    """Quét audiobook MP3 có sẵn (ưu tiên sidecar `chXX.chunks.json` nếu có)."""
    from audiobook_long import (
        find_book_dir, find_vi_md, detect_chapters, extract_chapter_text, smart_chunk, _file_sha256,
    )

    vi_md, resolved_slug = find_vi_md(slug)
    book_dir = find_book_dir(resolved_slug)
    default_audio_dir = os.path.join(book_dir, "audiobook") if book_dir else None
    audio_dir = os.path.abspath(audio_dir_override) if audio_dir_override else default_audio_dir
    if not audio_dir or not os.path.isdir(audio_dir):
        raise FileNotFoundError(f"Không tìm thấy thư mục audiobook cho '{slug}'")

    qa_dir_override: Optional[str] = None
    if audio_dir_override:
        resolved_custom_qa = resolve_qa_dir(
            resolved_slug,
            audio_dir_override=audio_dir_override,
            default_audio_dir=default_audio_dir,
        )
        default_qa = os.path.join(PROJECT_ROOT, "working", "qa_audio", resolved_slug)
        if os.path.normcase(os.path.abspath(resolved_custom_qa)) != os.path.normcase(os.path.abspath(default_qa)):
            qa_dir_override = resolved_custom_qa

    vi_mtime = os.path.getmtime(vi_md) if os.path.exists(vi_md) else 0.0
    vi_sha256 = _file_sha256(vi_md) if os.path.exists(vi_md) else ""
    all_chapters, all_lines = detect_chapters(vi_md)
    asr = asr_model or get_asr_model(model_name=model_name, force_cpu=not gpu and False)
    offset = _detect_chapter_offset(all_chapters, audio_dir, resolved_slug, asr)

    target_nums = chapters_filter if chapters_filter else [
        i + 1 for i in range(max(len(all_chapters) - offset, 1))
    ]
    bad_chapters: list[int] = []
    scanned = 0
    skipped = 0
    qa_dir = qa_dir_for_slug(resolved_slug, qa_dir_override=qa_dir_override)

    for mp3_num in target_nums:
        mp3_path = os.path.join(audio_dir, f"ch{mp3_num:02d}.mp3")
        if not os.path.exists(mp3_path):
            alt = os.path.join(audio_dir, f"{resolved_slug}-ch{mp3_num:02d}.mp3")
            if os.path.exists(alt):
                mp3_path = alt
        if not os.path.exists(mp3_path):
            continue

        sidecar_path = os.path.join(audio_dir, f"ch{mp3_num:02d}.chunks.json")
        if not os.path.exists(sidecar_path):
            alt_sc = os.path.join(audio_dir, f"{resolved_slug}-ch{mp3_num:02d}.chunks.json")
            if os.path.exists(alt_sc):
                sidecar_path = alt_sc
        sidecar = load_chapter_sidecar(sidecar_path)

        report_path = os.path.join(qa_dir, f"ch{mp3_num:02d}.json")
        if resume and chapters_filter is None and _is_chapter_report_fresh(report_path, mp3_path):
            try:
                prev = json.load(open(report_path, "r", encoding="utf-8"))
                if prev.get("regen_recommended"):
                    bad_chapters.append(mp3_num)
            except Exception:
                pass
            skipped += 1
            continue

        ch_idx = mp3_num - 1 + offset
        ch_title = all_chapters[ch_idx]["title"] if (0 <= ch_idx < len(all_chapters)) else f"Chương {mp3_num}"
        if sidecar and sidecar.get("chapter_title"):
            ch_title = sidecar["chapter_title"]

        if sidecar:
            sc_chunks = sidecar["chunks"]
            print(f"🔍 Scan ch{mp3_num:02d} 📌 sidecar ({len(sc_chunks)} chunks, '{ch_title[:40]}'): {os.path.basename(mp3_path)}")
            wav16 = _decode_audio_ffmpeg_16k(mp3_path)
            total_dur = len(wav16) / 16000.0
            words = _transcribe_windowed(wav16, asr, window_s=30.0, overlap_s=4.0, language="vi")
            records = _align_words_by_sidecar(words, sc_chunks, total_dur, cer_max=cer_max, wav16=wav16)
            mismatch_info = {
                "status": "ok",
                "sidecar_vi_md_changed": bool(sidecar.get("vi_md_sha256") and vi_sha256 and sidecar.get("vi_md_sha256") != vi_sha256),
            }
            status = "ok"
            mapped_to = None
        else:
            if ch_idx < 0 or ch_idx >= len(all_chapters):
                continue
            ch = all_chapters[ch_idx]
            paragraphs = extract_chapter_text(all_lines, ch["line_start"], ch["line_end"],
                                              include_title=True, slug=resolved_slug,
                                              chapter_num=mp3_num)
            chunks = smart_chunk(paragraphs)
            if not chunks:
                continue

            print(f"🔍 Scan ch{mp3_num:02d} ({len(chunks)} chunks, '{ch_title[:40]}'): {os.path.basename(mp3_path)}")
            wav16 = _decode_audio_ffmpeg_16k(mp3_path)
            total_dur = len(wav16) / 16000.0
            words = _transcribe_windowed(wav16, asr, window_s=30.0, overlap_s=4.0, language="vi")
            records = _align_words_to_chunks(words, chunks, total_dur, cer_max=cer_max, wav16=wav16)

            mp3_mtime = os.path.getmtime(mp3_path)
            mismatch_info = detect_chapter_text_mismatch(
                chunks, words, records, vi_mtime=vi_mtime, mp3_mtime=mp3_mtime,
            )
            status = mismatch_info["status"]
            mapped_to = None
            if status == "text_mismatch":
                m = _find_best_matching_chapter(words, all_chapters, all_lines, ch_idx, resolved_slug, offset)
                if m is not None:
                    mapped_to, mapped_sim = m
                    mismatch_info["mapped_to"] = mapped_to
                    mismatch_info["mapped_similarity"] = mapped_sim

        if confirm and status not in ("text_mismatch", "mapped"):
            records, cstats = confirm_records_in_chapter(
                mp3_path, records,
                chapter_status=status, asr_model=asr, cer_max=cer_max,
                total_dur=total_dur, include_checked=True,
            )
            if cstats["targeted"] > 0:
                print(
                    f"   🔎 Xác nhận {cstats['targeted']} đoạn nặng: "
                    f"confirmed={cstats['confirmed']}, scan_artifact={cstats['scan_artifact']}, hạ nhẹ={cstats['downgraded']}"
                )

        report_path = write_chapter_qa_report(
            resolved_slug, mp3_num, ch_title, records,
            status=status, mismatch_info=mismatch_info,
            sidecar_used=bool(sidecar), mapped_to=mapped_to,
            confirm_applied=bool(confirm),
            qa_dir_override=qa_dir_override,
        )
        rep_data = json.load(open(report_path, "r", encoding="utf-8"))
        if status in ("text_mismatch", "mapped"):
            map_msg = f" | mapped_to={mapped_to}" if mapped_to else ""
            print(
                f"   ⚠️  text_mismatch (len_r={mismatch_info['len_ratio']}, sim={mismatch_info['similarity']}, "
                f"empty={mismatch_info['empty_ratio']:.0%}, vi_newer={mismatch_info['vi_md_newer_than_mp3']}{map_msg}) → {report_path}"
            )
        elif status == "text_changed":
            print(
                f"   📝 text_changed (sim={mismatch_info['similarity']}, lặp xác nhận={rep_data['confirmed_heavy_chunks']}) → {report_path}"
            )
        else:
            print(
                f"   → [{status}] CER TB={rep_data['avg_cer']:.2%} | nặng(xn)/nhẹ={rep_data['confirmed_heavy_chunks']}/{rep_data['light_error_chunks']} | "
                f"artifact={rep_data['scan_artifact_chunks']} | asr_gap={rep_data['asr_gap_chunks']} | collapse={rep_data['alignment_collapse_chunks']} | mức={rep_data['regen_severity']} | {report_path}"
            )
        if rep_data.get("regen_recommended"):
            bad_chapters.append(mp3_num)
        scanned += 1
        if on_chapter_done is not None:
            on_chapter_done(resolved_slug, mp3_num)

    summary_path = write_summary_md(resolved_slug, qa_dir_override=qa_dir_override)
    print(f"\n📊 Đã quét {scanned} chương (skip checkpoint {skipped}) → {summary_path}")

    if fix and bad_chapters:
        print(f"🔧 --fix: sinh lại các chương gợi ý tạo lại: {bad_chapters}")
        cmd = [
            sys.executable,
            os.path.join(AUDIOBOOK_DIR, "audiobook_long.py"),
            "--slug", resolved_slug,
            "--chapter", *[str(n) for n in bad_chapters],
            "--force",
            "--asr-check",
            "--asr-cer-max", str(cer_max),
        ]
        # Dùng lại đúng tham số lúc tạo sách (nếu có) để chương tạo lại đồng nhất với phần còn lại
        try:
            pj = os.path.join(PROJECT_ROOT, "working", "progress_audio", f"{resolved_slug}.json")
            meta = (json.load(open(pj, "r", encoding="utf-8")).get("audio_metadata") or {}) if os.path.exists(pj) else {}
        except Exception:
            meta = {}
        if meta.get("voice"):
            cmd += ["--voice", str(meta["voice"])]
        for key, flag in (("temperature", "--temperature"), ("top_k", "--top-k"),
                          ("repetition_penalty", "--repetition-penalty"), ("top_p", "--top-p"),
                          ("bitrate", "--bitrate")):
            if meta.get(key) is not None:
                cmd += [flag, str(meta[key])]
        try:
            mm = os.path.join(PROJECT_ROOT, "working", "progress_audio", "music_map.json")
            if os.path.exists(mm) and resolved_slug in json.load(open(mm, "r", encoding="utf-8")):
                cmd += ["--music-auto"]
                if meta.get("music_volume") is not None:
                    cmd += ["--music-volume", str(meta["music_volume"])]
        except Exception:
            pass
        if gpu:
            cmd.append("--gpu")
        subprocess.run(cmd, check=False)

    return {"slug": resolved_slug, "scanned": scanned, "skipped": skipped, "bad_chapters": bad_chapters, "summary": summary_path}


def fix_metadata_has_audio(*, yes: bool = False) -> list[dict[str, Any]]:
    """Kiểm tra và đồng bộ trường `has_audio` trong `output/books/*/metadata.json` theo MP3 thực tế."""
    books_root = os.path.join(PROJECT_ROOT, "output", "books")
    if not os.path.isdir(books_root):
        return []
    mismatches: list[dict[str, Any]] = []
    for name in sorted(os.listdir(books_root)):
        bdir = os.path.join(books_root, name)
        mpath = os.path.join(bdir, "metadata.json")
        if not os.path.isdir(bdir) or not os.path.exists(mpath):
            continue
        try:
            meta = json.load(open(mpath, "r", encoding="utf-8"))
        except Exception:
            continue
        adir = os.path.join(bdir, "audiobook")
        mp3s = [fn for fn in os.listdir(adir) if fn.lower().endswith(".mp3")] if os.path.isdir(adir) else []
        actual_has_audio = len(mp3s) > 0
        old_has_audio = bool(meta.get("has_audio"))
        if old_has_audio != actual_has_audio:
            mismatches.append({
                "dir": name,
                "slug": meta.get("slug", name),
                "metadata_path": mpath,
                "old_has_audio": old_has_audio,
                "actual_has_audio": actual_has_audio,
                "mp3_count": len(mp3s),
            })

    if not mismatches:
        print("✅ Toàn bộ metadata.json đã khớp trạng thái MP3 thực tế.")
        return []

    print(f"📋 Phát hiện {len(mismatches)} sách có `has_audio` lệch với MP3 thực tế:")
    for item in mismatches:
        print(f"   - {item['slug']} ({item['dir']}): {item['old_has_audio']} → {item['actual_has_audio']} ({item['mp3_count']} MP3)")

    if not yes:
        try:
            ans = input(f"Cập nhật `has_audio` trong {len(mismatches)} file metadata.json? (y/N): ").strip().lower()
        except EOFError:
            ans = ""
        if ans != "y":
            print("⏭ Đã huỷ ghi metadata.json (không sửa file).")
            return mismatches

    for item in mismatches:
        mpath = item["metadata_path"]
        meta = json.load(open(mpath, "r", encoding="utf-8"))
        meta["has_audio"] = item["actual_has_audio"]
        tmp = mpath + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        os.replace(tmp, mpath)
    print(f"✅ Đã cập nhật `has_audio` cho {len(mismatches)} sách.")
    return mismatches


def _resolve_mp3_for_chapter(audio_dir: Optional[str], slug: str, ch_num: Any) -> Optional[str]:
    if not audio_dir or not os.path.isdir(audio_dir) or not isinstance(ch_num, int):
        return None
    p1 = os.path.join(audio_dir, f"ch{ch_num:02d}.mp3")
    if os.path.exists(p1):
        return p1
    p2 = os.path.join(audio_dir, f"{slug}-ch{ch_num:02d}.mp3")
    return p2 if os.path.exists(p2) else None


def confirm_existing_reports(
    slugs: Optional[list[str]] = None,
    *,
    cer_max: float = DEFAULT_CER_MAX,
    gpu: bool = False,
    model_name: Optional[str] = None,
    force_reconfirm: bool = False,
    chapters_filter: Optional[list[int]] = None,
    dry_run: bool = False,
    audio_dir_override: Optional[str] = None,
) -> dict[str, Any]:
    """Chế độ `--confirm-only` / `--confirm-all`: đọc báo cáo `chXX.json` có sẵn, chỉ xác nhận các đoạn lỗi nặng + phân loại `text_changed`."""
    import time
    from audiobook_long import find_book_dir, find_vi_md

    t_start = time.monotonic()
    all_books = discover_audiobook_books(has_audio_only=False)
    if slugs:
        req = {s.strip() for s in slugs if s and s.strip()}
        target_books = [b for b in all_books if b["slug"] in req]
        for s in req:
            if not any(b["slug"] == s for b in target_books):
                bdir = find_book_dir(s)
                target_books.append({
                    "slug": s,
                    "title": s,
                    "book_dir": bdir or "",
                    "has_audio_flag": False,
                    "mp3_count": 0,
                })
    else:
        target_books = all_books

    plan_items: list[dict[str, Any]] = []
    skipped_mismatch_books: list[str] = []
    total_targets = 0
    total_win_s = 0.0

    for b in target_books:
        slug = b["slug"]
        if not slugs and slug in SKIP_FULL_MISMATCH_SLUGS:
            skipped_mismatch_books.append(slug)
            continue
        qdir = os.path.join(PROJECT_ROOT, "working", "qa_audio", slug)
        if not os.path.isdir(qdir):
            continue
        ch_files = sorted(fn for fn in os.listdir(qdir) if re.match(r"^ch\d+\.json$", fn))
        if not ch_files:
            continue

        vi_mtime = 0.0
        try:
            vi_md, _ = find_vi_md(slug)
            if os.path.exists(vi_md):
                vi_mtime = os.path.getmtime(vi_md)
        except Exception:
            pass
        audio_dir = os.path.abspath(audio_dir_override) if audio_dir_override else (
            os.path.join(b["book_dir"], "audiobook") if b.get("book_dir") else None
        )

        raw_heavy_before = 0
        regen_before = 0
        book_ch_plans: list[dict[str, Any]] = []
        non_mismatch_count = 0
        for fn in ch_files:
            jpath = os.path.join(qdir, fn)
            try:
                cd = json.load(open(jpath, "r", encoding="utf-8"))
            except Exception:
                continue
            ch_num = cd.get("chapter")
            if chapters_filter is not None and ch_num not in chapters_filter:
                continue
            raw_heavy_before += int(cd.get("heavy_error_chunks", 0))
            if cd.get("regen_recommended"):
                regen_before += 1

            mp3_path = _resolve_mp3_for_chapter(audio_dir, slug, ch_num)
            mp3_mtime = os.path.getmtime(mp3_path) if (mp3_path and os.path.exists(mp3_path)) else None
            new_status, new_mi, status_changed = reclassify_chapter_report_from_json(
                cd, vi_mtime=(vi_mtime or None), mp3_mtime=mp3_mtime,
            )
            if new_status not in ("text_mismatch", "mapped"):
                non_mismatch_count += 1
            records = cd.get("chunks") or []
            targets = (
                select_confirm_target_indices(records, chapter_status=new_status, include_checked=force_reconfirm)
                if mp3_path else []
            )
            win_s = 0.0
            for idx in targets:
                ws, we = _compute_confirm_window(records, idx)
                win_s += max(0.0, we - ws)
            total_targets += len(targets)
            total_win_s += win_s
            book_ch_plans.append({
                "fn": fn,
                "jpath": jpath,
                "mp3_path": mp3_path,
                "data": cd,
                "new_status": new_status,
                "new_mi": new_mi,
                "status_changed": status_changed,
                "targets": targets,
            })

        if not slugs and non_mismatch_count == 0 and ch_files:
            skipped_mismatch_books.append(slug)
            continue

        plan_items.append({
            "book": b,
            "slug": slug,
            "chapters": book_ch_plans,
            "heavy_before": raw_heavy_before,
            "regen_before": regen_before,
        })

    est_s = max(total_win_s * (0.12 if gpu else 0.70), total_targets * (1.2 if gpu else 3.0))
    print(
        f"📋 Kế hoạch xác nhận ({'GPU' if gpu else 'CPU'}): "
        f"{len(plan_items)} sách | {total_targets} đoạn cần nghe lại | "
        f"tổng cửa sổ audio ~{total_win_s:.1f}s ({total_win_s / 60:.1f} phút) | "
        f"dự kiến chạy ~{est_s:.0f}s ({est_s / 60:.1f} phút)"
    )
    if skipped_mismatch_books:
        print(f"   ⏭ Bỏ qua sách 100% text_mismatch: {', '.join(skipped_mismatch_books)}")
    if dry_run:
        return {
            "books": len(plan_items),
            "targets": total_targets,
            "total_window_s": round(total_win_s, 1),
            "estimated_s": round(est_s, 1),
            "skipped": skipped_mismatch_books,
        }

    asr = get_asr_model(model_name=model_name, force_cpu=not gpu and False) if total_targets > 0 else None
    per_book_stats: list[dict[str, Any]] = []

    for item in plan_items:
        slug = item["slug"]
        print(f"\n=== Xác nhận `{slug}` ({len(item['chapters'])} chương) ===")
        confirmed_sum = 0
        artifact_sum = 0
        downgraded_sum = 0
        touched_chapters = 0

        for chp in item["chapters"]:
            cd = chp["data"]
            records = cd.get("chunks") or []
            targets = chp["targets"]
            cstats = {"targeted": 0, "confirmed": 0, "scan_artifact": 0, "downgraded": 0}
            if targets and chp["mp3_path"]:
                records, cstats = confirm_records_in_chapter(
                    chp["mp3_path"], records,
                    chapter_status=chp["new_status"],
                    asr_model=asr,
                    cer_max=cer_max,
                    include_checked=force_reconfirm,
                )
                confirmed_sum += cstats["confirmed"]
                artifact_sum += cstats["scan_artifact"]
                downgraded_sum += cstats["downgraded"]

            need_write = bool(
                targets
                or chp["status_changed"]
                or not cd.get("confirm_applied")
                or ("confirmed_heavy_chunks" not in cd)
            )
            if need_write:
                write_chapter_qa_report(
                    slug,
                    int(cd.get("chapter", 0)),
                    str(cd.get("title") or ""),
                    records,
                    file_name=chp["fn"],
                    status=chp["new_status"],
                    mismatch_info=chp["new_mi"],
                    sidecar_used=bool(cd.get("sidecar_used")),
                    mapped_to=cd.get("mapped_to"),
                    confirm_applied=True,
                )
                touched_chapters += 1

        heavy_after = 0
        regen_after = 0
        artifact_total = 0
        for chp in item["chapters"]:
            nd = json.load(open(chp["jpath"], "r", encoding="utf-8"))
            heavy_after += int(nd.get("confirmed_heavy_chunks", 0))
            artifact_total += int(nd.get("scan_artifact_chunks", 0))
            if nd.get("regen_recommended"):
                regen_after += 1

        write_summary_md(slug)
        print(
            f"   ✅ {slug}: nặng trước={item['heavy_before']} → xác nhận={heavy_after} "
            f"(lượt này: +{confirmed_sum} confirmed, +{artifact_sum} artifact, +{downgraded_sum} hạ nhẹ) | "
            f"chương tạo lại: {item['regen_before']} → {regen_after}"
        )
        per_book_stats.append({
            "slug": slug,
            "heavy_before": item["heavy_before"],
            "confirmed_after": heavy_after,
            "scan_artifact": artifact_total,
            "regen_before": item["regen_before"],
            "regen_after": regen_after,
            "touched": touched_chapters,
        })

    out_md = write_all_books_summary_md(all_books, cer_max=cer_max)
    wall_s = time.monotonic() - t_start
    print(f"\n⏱️ Hoàn tất xác nhận trong {wall_s:.1f}s → {out_md}")
    return {
        "wall_s": round(wall_s, 1),
        "targets": total_targets,
        "total_window_s": round(total_win_s, 1),
        "per_book": per_book_stats,
        "summary_all": out_md,
    }


def scan_all_books(
    *,
    has_audio_only: bool = False,
    cer_max: float = DEFAULT_CER_MAX,
    gpu: bool = False,
    model_name: Optional[str] = None,
    resume: bool = True,
) -> str:
    """Quét toàn bộ sách đã có audiobook (có checkpoint, KHÔNG --fix), xuất _all_books.md."""
    books = discover_audiobook_books(has_audio_only=has_audio_only)
    if not books:
        print("⚠️ Không tìm thấy sách nào có audiobook.")
        return write_all_books_summary_md([], cer_max=cer_max)

    print(f"📚 Tìm thấy {len(books)} sách có audiobook (has_audio_only={has_audio_only}, resume={resume}):")
    for idx, b in enumerate(books, 1):
        print(f"   {idx:2d}. {b['slug']} (has_audio={b['has_audio_flag']}, mp3={b['mp3_count']})")

    asr = get_asr_model(model_name=model_name, force_cpu=not gpu and False)
    ckpt_path = os.path.join(PROJECT_ROOT, "working", "qa_audio", "_scan_checkpoint.json")
    os.makedirs(os.path.dirname(ckpt_path), exist_ok=True)

    def _save_progress(cur_slug: str, cur_ch: int) -> None:
        try:
            with open(ckpt_path, "w", encoding="utf-8") as f:
                json.dump(
                    {"last_slug": cur_slug, "last_chapter": cur_ch, "updated_at": os.path.getmtime(ckpt_path) if os.path.exists(ckpt_path) else 0},
                    f, ensure_ascii=False, indent=2,
                )
        except Exception:
            pass
        write_all_books_summary_md(books, cer_max=cer_max)

    for b in books:
        slug = b["slug"]
        print(f"\n==================== {slug} ====================")
        try:
            scan_book(
                slug,
                cer_max=cer_max,
                fix=False,
                gpu=gpu,
                model_name=model_name,
                resume=resume,
                asr_model=asr,
                on_chapter_done=_save_progress,
                confirm=True,
            )
            write_all_books_summary_md(books, cer_max=cer_max)
        except Exception as e:
            print(f"   ⚠️ Bỏ qua '{slug}' do lỗi: {e}")

    out_md = write_all_books_summary_md(books, cer_max=cer_max)
    print(f"\n✅ Hoàn tất tổng hợp toàn bộ sách → {out_md}")
    return out_md


def main():
    parser = argparse.ArgumentParser(description="ASR QA cho audiobook (faster-whisper)")
    parser.add_argument("--slug", default=None, help="Slug sách (bỏ trống nếu dùng --scan-all)")
    parser.add_argument("--scan", action="store_true", help="Quét MP3 đã có trong output/books/")
    parser.add_argument("--scan-all", action="store_true", help="Quét toàn bộ sách đã có audiobook và xuất _all_books.md (không --fix)")
    parser.add_argument("--confirm-only", action="store_true", help="Chỉ chạy lượt xác nhận các đoạn lỗi nặng dựa trên chXX.json cũ (không quét lại cả chương)")
    parser.add_argument("--confirm-all", action="store_true", help="Chạy --confirm-only trên toàn bộ sách (bỏ qua sách 100%% text_mismatch) và cập nhật _all_books.md")
    parser.add_argument("--no-confirm", action="store_true", help="Tắt lượt xác nhận tự động trong --scan")
    parser.add_argument("--force-reconfirm", action="store_true", help="Xác nhận lại cả các đoạn đã có confirm_checked=True")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ ước tính khối lượng xác nhận, không chạy Whisper")
    parser.add_argument("--has-audio-only", action="store_true", help="Chỉ lấy sách có metadata has_audio=true khi chạy --scan-all")
    parser.add_argument("--force-rescan", action="store_true", help="Quét lại cả chương đã có checkpoint JSON")
    parser.add_argument("--chapters", type=int, nargs="+", default=None, help="Chỉ quét các chương chỉ định")
    parser.add_argument("--cer-max", type=float, default=DEFAULT_CER_MAX, help="Ngưỡng CER cảnh báo (default: 0.15)")
    parser.add_argument("--fix", action="store_true", help="Tự động sinh lại chương vượt ngưỡng (mặc định TẮT)")
    parser.add_argument("--gpu", action="store_true", help="Truyền --gpu khi --fix")
    parser.add_argument("--asr-model", default=None, help="Tên model faster-whisper (default: large-v3 trên GPU / small trên CPU)")
    parser.add_argument("--audio-dir", default=None, help="Override thư mục MP3/sidecar khi --scan (dùng test sample)")
    parser.add_argument("--fix-metadata", action="store_true", help="Kiểm tra & đồng bộ `has_audio` trong metadata.json theo MP3 thực tế")
    parser.add_argument("--yes", action="store_true", help="Xác nhận ghi thẳng khi dùng --fix-metadata")
    args = parser.parse_args()

    if args.fix_metadata:
        fix_metadata_has_audio(yes=args.yes)
    elif args.confirm_all:
        confirm_existing_reports(
            slugs=([args.slug] if args.slug else None),
            cer_max=args.cer_max,
            gpu=args.gpu,
            model_name=args.asr_model,
            force_reconfirm=args.force_reconfirm,
            chapters_filter=args.chapters,
            dry_run=args.dry_run,
            audio_dir_override=args.audio_dir,
        )
    elif args.confirm_only:
        if not args.slug:
            parser.error("--confirm-only yêu cầu --slug")
        confirm_existing_reports(
            slugs=[args.slug],
            cer_max=args.cer_max,
            gpu=args.gpu,
            model_name=args.asr_model,
            force_reconfirm=args.force_reconfirm,
            chapters_filter=args.chapters,
            dry_run=args.dry_run,
            audio_dir_override=args.audio_dir,
        )
    elif args.scan_all:
        scan_all_books(
            has_audio_only=args.has_audio_only,
            cer_max=args.cer_max,
            gpu=args.gpu,
            model_name=args.asr_model,
            resume=not args.force_rescan,
        )
    elif args.scan:
        if not args.slug:
            parser.error("--scan yêu cầu --slug")
        scan_book(
            args.slug,
            chapters_filter=args.chapters,
            cer_max=args.cer_max,
            fix=args.fix,
            gpu=args.gpu,
            model_name=args.asr_model,
            resume=not args.force_rescan,
            audio_dir_override=args.audio_dir,
            confirm=not args.no_confirm,
        )
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
