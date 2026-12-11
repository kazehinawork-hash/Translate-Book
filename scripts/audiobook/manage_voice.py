"""
Quản lý reference audio cho voice cloning (VieNeu-TTS).

Lưu reference 1 lần, tái sử dụng cho tất cả scripts audiobook.

Usage:
    # Extract + save reference từ MP3 (chỉ định thời điểm)
    python scripts/manage_voice.py extract --name van_tinh --source "core/file.mp3" --start 120 --duration 8

    # Tự động tìm đoạn giọng sạch nhất (energy VAD, không cần --start)
    python scripts/manage_voice.py extract --name van_tinh --source "core/file.mp3" --auto --duration 8

    # Chọn voice đang dùng (copy → active.wav)
    python scripts/manage_voice.py set-active van_tinh

    # Xem voice đang dùng
    python scripts/manage_voice.py active

    # List tất cả voices đã lưu
    python scripts/manage_voice.py list

    # Xem chi tiết 1 voice
    python scripts/manage_voice.py info van_tinh

    # Preview voice (tạo audio test 5s)
    python scripts/manage_voice.py preview van_tinh
    python scripts/manage_voice.py preview van_tinh --text "Xin chào, đây là giọng đọc test"
    python scripts/manage_voice.py preview active

    # Xóa voice
    python scripts/manage_voice.py delete van_tinh
"""
import sys
import os
import re
import json
import time
import argparse
import logging
import numpy as np
import soundfile as sf

sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VOICES_DIR = os.path.join(PROJECT_ROOT, "core", "voices")
ACTIVE_WAV = os.path.join(VOICES_DIR, "active.wav")
ACTIVE_JSON = os.path.join(VOICES_DIR, "active.json")
os.makedirs(VOICES_DIR, exist_ok=True)

# TTS cache (lazy load)
_tts_instance = None
VOICE_CACHE_DIR = os.path.join(PROJECT_ROOT, "working", "voices_cache")
AUTO_BEST_TEST_TEXT = (
    "Chào bạn, hôm nay ngày 15 tháng 8 năm 2026, tôi và Minh đang đọc cuốn sách mới "
    "tại Hà Nội. Bạn đã nghe thử 3 chương đầu tiên chưa?"
)


def _source_for_metadata(source: str) -> str:
    """Đường dẫn nguồn ghi vào metadata: tương đối nếu cùng ổ đĩa, ngược lại giữ tuyệt đối."""
    try:
        return os.path.relpath(source, PROJECT_ROOT)
    except ValueError:  # khác ổ đĩa (vd nguồn ở C:, dự án ở E:)
        return os.path.abspath(source)


def _patch_torchaudio_load() -> None:
    """Fallback torchaudio.load sang soundfile khi torchcodec thiếu FFmpeg shared DLL trên Windows."""
    try:
        import torch
        import torchaudio
        if getattr(torchaudio.load, "_is_sf_patched", False):
            return
        _orig_load = torchaudio.load

        def _safe_load(uri, frame_offset=0, num_frames=-1, normalize=True, channels_first=True, **kwargs):
            try:
                return _orig_load(
                    uri, frame_offset=frame_offset, num_frames=num_frames,
                    normalize=normalize, channels_first=channels_first, **kwargs,
                )
            except Exception:
                data, sr = sf.read(str(uri), dtype="float32", always_2d=True)
                if frame_offset > 0:
                    data = data[frame_offset:]
                if num_frames is not None and num_frames >= 0:
                    data = data[:num_frames]
                t = torch.from_numpy(data.T.copy() if channels_first else data.copy())
                return t, int(sr)

        _safe_load._is_sf_patched = True
        torchaudio.load = _safe_load
    except Exception:
        pass


def configure_vieneu_logging(level: int = logging.WARNING) -> logging.Logger:
    """Cấu hình logger 'Vieneu' để hiển thị cảnh báo (vd warn_ref_duration) ra CLI."""
    v_logger = logging.getLogger("Vieneu")
    if not any(getattr(h, "_tb_vieneu_handler", False) for h in v_logger.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("   ⚠️  [%(name)s] %(message)s"))
        handler._tb_vieneu_handler = True
        v_logger.addHandler(handler)
    v_logger.setLevel(level)
    v_logger.propagate = False
    return v_logger


def _get_tts(use_gpu: bool = False):
    """Get or create cached TTS instance."""
    global _tts_instance
    configure_vieneu_logging()
    _patch_torchaudio_load()
    if _tts_instance is None:
        import vieneu
        if use_gpu:
            try:
                import torch
                if torch.cuda.is_available():
                    dev = f"cuda:{torch.cuda.current_device()}"
                    _tts_instance = vieneu.Vieneu(device=dev)
                    return _tts_instance
            except Exception:
                pass
        _tts_instance = vieneu.Vieneu()
    return _tts_instance


def file_sha256(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity giữa hai vector embedding 192-d."""
    va = np.asarray(a, dtype=np.float32).reshape(-1)
    vb = np.asarray(b, dtype=np.float32).reshape(-1)
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na <= 1e-9 or nb <= 1e-9:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


def get_vieneu_version() -> str:
    """Lấy phiên bản gói vieneu đã cài (fallback 'unknown')."""
    try:
        import importlib.metadata
        import vieneu
        return getattr(vieneu, "__version__", None) or importlib.metadata.version("vieneu")
    except Exception:
        return "unknown"


def enroll_or_load_voice(
    tts,
    voice_name: str,
    ref_path: str,
    *,
    denoise: bool = True,
    description: str = "",
    gender: str = "",
) -> tuple[str, str]:
    """Enroll giọng mẫu có cache theo hash WAV + cờ denoise + phiên bản vieneu (C4 + #198).

    Dùng ``tts.add_voice`` + ``tts.save_voices(cache_path)`` để lưu speaker_emb &
    ref_codes vào ``working/voices_cache/``. Khoá cache có gắn ``vieneu_version``
    để tự tạo lại sau nâng cấp (ví dụ fix encoder #198 từ 3.4.0 → 3.8.6).

    Trả về ``(ref_sha256, cache_path)``.
    """
    os.makedirs(VOICE_CACHE_DIR, exist_ok=True)
    ref_sha = file_sha256(ref_path)
    ver_tag = re.sub(r"[^a-zA-Z0-9._-]", "_", get_vieneu_version())
    cache_key = f"cached_{ref_sha[:16]}_dn{int(bool(denoise))}_v{ver_tag}"
    cache_path = os.path.join(VOICE_CACHE_DIR, f"{cache_key}.json")

    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            preset = data.get("presets", {}).get(cache_key)
            if preset and preset.get("speaker_emb") is not None:
                tts._preset_voices[voice_name] = {
                    "description": description or preset.get("description", ""),
                    "gender": gender or preset.get("gender", ""),
                    "style": preset.get("style", getattr(tts, "default_style", "tu_nhien")),
                    "speaker_emb": np.asarray(preset["speaker_emb"], dtype=np.float32),
                    "codes": (
                        np.asarray(preset["codes"], dtype=np.int64)
                        if preset.get("codes") is not None else None
                    ),
                }
                print(f"   ♻️  Nạp cache enrollment: {os.path.basename(cache_path)}")
                return ref_sha, cache_path
        except Exception as e:
            print(f"   ⚠️  Cache enrollment hỏng ({e}) — encode lại.")

    tts.add_voice(
        cache_key,
        ref_path,
        denoise=denoise,
        description=description,
        gender=gender,
        save=False,
    )
    # Lưu cache qua API save_voices của VieNeu (chỉ giữ entry hiện tại để file gọn)
    saved_preset = tts._preset_voices[cache_key]
    tts._preset_voices[voice_name] = saved_preset
    orig_presets = tts._preset_voices
    orig_default = tts._default_voice
    try:
        tts._preset_voices = {cache_key: saved_preset}
        tts._default_voice = cache_key
        tts.save_voices(cache_path)
    finally:
        tts._preset_voices = orig_presets
        tts._default_voice = orig_default
    print(f"   💾 Đã cache enrollment → {os.path.basename(cache_path)}")
    return ref_sha, cache_path


def _sanitize_name(name: str) -> str:
    """Chname thành identifier an toàn: lowercase, bỏ ký tự đặc biệt."""
    import unicodedata
    name = name.lower().strip().replace("đ", "d")
    # Bỏ dấu tiếng Việt: "Văn Tình" → "van_tinh" (thay vì "v_n_t_nh")
    name = "".join(c for c in unicodedata.normalize("NFD", name) if unicodedata.category(c) != "Mn")
    name = re.sub(r"[^a-z0-9_-]", "_", name)
    name = re.sub(r"_+", "_", name).strip("_")
    return name


def _voice_path(name: str) -> tuple:
    """Trả về (wav_path, json_path) cho voice name."""
    return (
        os.path.join(VOICES_DIR, f"{name}.wav"),
        os.path.join(VOICES_DIR, f"{name}.json"),
    )


def get_voice_path(name: str) -> str | None:
    """Trả về path WAV của voice theo tên. None nếu không tồn tại."""
    name = _sanitize_name(name)
    wav_path, _ = _voice_path(name)
    if os.path.exists(wav_path):
        return wav_path
    return None


def _to_mono(data):
    """Convert stereo → mono, tránh triệt tiêu phase (downmix bằng mean)."""
    if len(data.shape) == 1:
        return data
    mean = data.mean(axis=1)
    peak_mean = np.max(np.abs(mean))
    peak_ch1 = np.max(np.abs(data[:, 0]))
    # Nếu mean bị triệt tiêu nặng (>50%), dùng channel 1 thay thế
    if peak_mean < 0.3 * peak_ch1:
        return data[:, 0]
    return mean


def _find_auto_candidates(data, sr, duration=8.0, top_n=1):
    """Tìm top N đoạn 'giọng đọc sạch' nhất bằng energy VAD heuristic (không chồng lấn).

    Trả về list of (score, start_time_s) sắp giảm dần theo score.
    """
    hop = int(sr * 0.02)      # 20ms step
    window = int(sr * 0.05)   # 50ms window
    n = len(data)
    if n < window:
        return [(0.0, 0.0)]

    n_frames = (n - window) // hop
    rms = np.empty(n_frames, dtype=np.float32)
    for i in range(n_frames):
        seg = data[i * hop:i * hop + window]
        rms[i] = np.sqrt(np.mean(seg ** 2))

    # Ngưỡng: 5x noise floor (percentile 15) → tách sạch speech khỏi im lặng
    noise_floor = np.percentile(rms, 15)
    thr = max(noise_floor * 5.0, 1e-4)
    active = rms > thr

    frames_per_win = int(duration * sr / hop)
    if frames_per_win <= 0:
        return [(0.0, 0.0)]

    step_frames = max(1, frames_per_win // 2) if top_n > 1 else frames_per_win
    candidates = []
    fallback = []
    for i in range(0, max(1, len(active) - frames_per_win), step_frames):
        seg_active = active[i:i + frames_per_win]
        seg_rms = rms[i:i + frames_per_win]
        speech_ratio = float(np.mean(seg_active))
        start_s = i * hop / sr
        fallback.append((speech_ratio, start_s))
        if speech_ratio < 0.45:
            continue
        dynamics = float(np.std(seg_rms) / (np.mean(seg_rms) + 1e-9))
        local_floor = float(np.percentile(seg_rms, 15))
        local_speech = float(np.percentile(seg_rms, 90))
        local_snr = float(20.0 * np.log10(max(local_speech, 1e-7) / max(local_floor, 1e-7)))
        clip_penalty = 1.0 if np.max(seg_rms) < 0.6 else 0.4
        score = min(dynamics, 1.2) * clip_penalty + min(max(local_snr, 0.0), 40.0) * 0.02
        candidates.append((score, start_s))

    pool = sorted(candidates if candidates else fallback, key=lambda c: c[0], reverse=True)
    picked = []
    for sc, st in pool:
        if all(abs(st - prev_st) >= duration for _, prev_st in picked):
            picked.append((sc, st))
            if len(picked) >= top_n:
                break
    return picked or [(0.0, 0.0)]


def _find_auto_segment(data, sr, duration=8.0):
    """Tìm đoạn 'giọng đọc sạch' nhất bằng energy VAD heuristic."""
    return _find_auto_candidates(data, sr, duration=duration, top_n=1)[0][1]


def should_denoise_reference(ref_path: str, mode: str = "auto") -> bool:
    """Xác định có bật khử nhiễu (denoiser) khi enroll giọng mẫu hay không.

    - mode="on"  → luôn bật
    - mode="off" → luôn tắt
    - mode="auto" → bật nếu metadata JSON của voice không có ``"clean": true``
    """
    m = (mode or "auto").lower().strip()
    if m == "on":
        return True
    if m == "off":
        return False
    if ref_path:
        json_path = ref_path.rsplit(".", 1)[0] + ".json"
        if os.path.exists(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                if meta.get("clean") is True:
                    return False
            except Exception:
                pass
    return True


def _separate_vocals_demucs(source: str) -> str | None:
    """Tách stem vocals bằng Demucs (htdemucs) trước khi cắt giọng mẫu.

    Có cache trong working/tmp/demucs_cache/ theo sha256 file nguồn.
    Nếu chưa cài demucs → in hướng dẫn cài đặt và trả về None (không crash).
    """
    try:
        import torch
        from demucs.api import Separator, save_audio
    except ImportError:
        print("❌ Chưa cài đặt Demucs để tách giọng (--separate).")
        print("   Cài vào venv-vieneu bằng lệnh:")
        print("   working\\venv-vieneu\\Scripts\\python.exe -m pip install demucs")
        return None

    import hashlib
    h = hashlib.sha256()
    with open(source, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    cache_dir = os.path.join(PROJECT_ROOT, "working", "tmp", "demucs_cache")
    os.makedirs(cache_dir, exist_ok=True)
    out_wav = os.path.join(cache_dir, f"{h.hexdigest()[:16]}_htdemucs_vocals.wav")
    if os.path.exists(out_wav) and os.path.getsize(out_wav) > 1000:
        print(f"   ♻️  Dùng cache Demucs vocals: {out_wav}")
        return out_wav

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"   🎛️  Đang tách giọng bằng Demucs (htdemucs, device={device})...")
    try:
        separator = Separator(model="htdemucs", device=device, progress=True)
        try:
            _, stems = separator.separate_audio_file(source)
        except Exception:
            # Fallback đọc bằng soundfile rồi truyền tensor
            wav_np, sr_in = sf.read(source, dtype="float32", always_2d=True)
            wav_t = torch.from_numpy(wav_np.T.copy())
            _, stems = separator.separate_tensor(wav_t, sr=sr_in)
        vocals = stems.get("vocals")
        if vocals is None:
            print("❌ Demucs không trả về stem 'vocals'.")
            return None
        tmp_wav = out_wav + ".tmp.wav"
        save_audio(vocals, tmp_wav, samplerate=separator.samplerate, clip="rescale", bits_per_sample=16)
        os.replace(tmp_wav, out_wav)
        print(f"   ✅ Đã tách vocals: {out_wav}")
        return out_wav
    except Exception as e:
        print(f"❌ Lỗi khi chạy Demucs: {e}")
        return None


def _save_candidate_sample_mp3(audio_48k: np.ndarray, out_mp3: str, title: str) -> str:
    """Lưu mẫu nghe ứng viên sang MP3 (fallback WAV nếu thiếu ffmpeg)."""
    from audiobook_long import convert_to_mp3, _normalize, _apply_fade, NORM_MASTER
    os.makedirs(os.path.dirname(out_mp3), exist_ok=True)
    wav_tmp = out_mp3.rsplit(".", 1)[0] + ".wav"
    proc_audio = _apply_fade(_normalize(np.asarray(audio_48k, dtype=np.float32).squeeze(), NORM_MASTER))
    sf.write(wav_tmp, proc_audio, 48000)
    mp3 = convert_to_mp3(wav_tmp, keep_wav=False, title=title, album="Voice Candidates")
    return mp3 if mp3 else wav_tmp


def extract_voice(name: str, source: str, start: float, duration: float,
                  description: str = "", gender: str = "", auto: bool = False,
                  separate: bool = False, auto_best: int = 0,
                  use_gpu: bool = False) -> str | None:
    """
    Trích xuất reference audio từ file MP3/WAV → save vào core/voices/.

    - separate=True: tách stem vocals bằng Demucs (htdemucs) trước khi cắt.
    - auto=True: tự tìm đoạn giọng sạch nhất (energy VAD).
    - auto_best > 0: chấm N đoạn ứng viên bằng độ giống giọng (speaker_emb cosine)
      + (1 - CER) trên câu test chuẩn, lưu mẫu nghe vào output/samples/voice_candidates/,
      và lưu đoạn điểm cao nhất (KHÔNG set active).
    """
    name = _sanitize_name(name)
    wav_path, json_path = _voice_path(name)

    if duration > 8.0:
        print(f"⚠️  Cảnh báo: --duration {duration:.1f}s > 8.0s — VieNeu 3.8.6 sẽ chỉ dùng 8s đầu để clone (khuyến nghị 3–8s).")
    elif duration < 3.0:
        print(f"⚠️  Cảnh báo: --duration {duration:.1f}s < 3.0s — chất lượng clone có thể giảm (khuyến nghị 3–8s).")

    # Resolve source path
    if not os.path.isabs(source):
        source = os.path.join(PROJECT_ROOT, source)
    if not os.path.exists(source):
        raise FileNotFoundError(f"Source audio not found: {source}")

    read_path = source
    separated_by = None
    if separate:
        vocals_path = _separate_vocals_demucs(source)
        if vocals_path is None:
            return None
        read_path = vocals_path
        separated_by = "demucs"

    print(f"📂 Reading: {os.path.basename(read_path)}")
    data, sr = sf.read(read_path)
    total_duration = data.shape[0] / sr
    print(f"   {sr} Hz, {'stereo' if len(data.shape) > 1 else 'mono'}, {total_duration:.0f}s ({total_duration/60:.1f} min)")

    # Convert to mono (tránh triệt tiêu phase)
    data = _to_mono(data)

    extra_meta = {}
    if auto_best and auto_best > 0:
        audio_dir = os.path.dirname(os.path.abspath(__file__))
        if audio_dir not in sys.path:
            sys.path.insert(0, audio_dir)
        from audiobook_long import prepare_text_for_tts, TTS_MAX_CHARS
        from asr_check import check_chunk, get_asr_model

        cands = _find_auto_candidates(data, sr, duration=duration, top_n=auto_best)
        print(f"   🔎 Đã chọn {len(cands)} đoạn ứng viên — bắt đầu chấm điểm TTS + ASR...")
        tts = _get_tts(use_gpu=use_gpu)
        asr_model = get_asr_model()
        norm_test = prepare_text_for_tts(AUTO_BEST_TEST_TEXT)

        cand_tmp_dir = os.path.join(PROJECT_ROOT, "working", "tmp", "voice_candidates")
        cand_out_dir = os.path.join(PROJECT_ROOT, "output", "samples", "voice_candidates")
        os.makedirs(cand_tmp_dir, exist_ok=True)
        os.makedirs(cand_out_dir, exist_ok=True)

        denoise_cand = not separate
        results = []
        print(f"\n   {'#':<3} {'Start':>7} {'SNR(dB)':>8} {'SpkSim':>7} {'CER':>7} {'Score':>7}  {'Mẫu nghe'}")
        print("   " + "-" * 72)

        for idx, (vad_sc, st) in enumerate(cands, 1):
            s0 = int(st * sr)
            s1 = min(len(data), int((st + duration) * sr))
            seg = data[s0:s1].copy()
            pk = np.max(np.abs(seg))
            if pk > 0:
                seg = seg / pk * 0.95
            cand_wav = os.path.join(cand_tmp_dir, f"{name}_cand_{idx:02d}.wav")
            sf.write(cand_wav, seg, sr)

            metrics = analyze_reference(cand_wav)
            vname = f"cand_{name}_{idx}"
            tts.add_voice(vname, cand_wav, description="Candidate", denoise=denoise_cand)
            ref_emb = tts.get_preset_voice(vname)["speaker_emb"]

            gen_wav = tts.infer(
                norm_test, voice=vname, max_chars=TTS_MAX_CHARS,
                temperature=0.3, top_k=10, repetition_penalty=1.5,
                apply_watermark=False,
            ).squeeze()
            gen_emb = tts.engine.extract_speaker_emb(gen_wav, 48000)
            spk_sim = cosine_similarity(ref_emb, gen_emb)
            asr_res = check_chunk(gen_wav, 48000, norm_test, model=asr_model)
            cer = asr_res["cer"]
            score = spk_sim + (1.0 - cer)

            sample_mp3 = os.path.join(cand_out_dir, f"{name}_cand_{idx:02d}_t{int(st)}s.mp3")
            saved_sample = _save_candidate_sample_mp3(gen_wav, sample_mp3, f"{name} cand {idx}")
            print(f"   {idx:<3} {st:>6.1f}s {metrics['snr_db']:>7.1f}  {spk_sim:>7.4f} {cer:>6.2%} {score:>7.4f}  {os.path.basename(saved_sample)}")
            results.append({
                "idx": idx,
                "start": st,
                "duration": (s1 - s0) / sr,
                "seg": seg,
                "spk_sim": spk_sim,
                "cer": cer,
                "score": score,
                "snr_db": metrics["snr_db"],
                "sample": saved_sample,
            })

        best = max(results, key=lambda r: r["score"])
        start = best["start"]
        duration = best["duration"]
        ref_audio = best["seg"]
        extra_meta = {
            "auto_best": len(results),
            "auto_best_score": round(best["score"], 4),
            "spk_sim": round(best["spk_sim"], 4),
            "test_cer": round(best["cer"], 4),
        }
        print(f"\n   🏆 Đoạn tốt nhất: #{best['idx']} tại {start:.1f}s (Score={best['score']:.4f}, SpkSim={best['spk_sim']:.4f}, CER={best['cer']:.2%})")
        print(f"   ⚠️  Chưa set active tự động. Nghe mẫu trong {cand_out_dir} rồi chạy 'manage_voice.py set-active {name}' nếu đồng ý.")
    else:
        # Auto-detect đoạn giọng sạch
        if auto:
            start = _find_auto_segment(data, sr, duration=duration)
            print(f"   🎯 Auto-detect: bắt đầu tại {start:.1f}s")

        # Extract segment
        start_sample = int(start * sr)
        end_sample = int((start + duration) * sr)
        if start < 0 or start_sample >= len(data):
            raise ValueError(
                f"--start {start:.1f}s nằm ngoài file nguồn (dài {len(data) / sr:.1f}s) — chọn mốc bắt đầu nhỏ hơn.")
        if end_sample > len(data):
            end_sample = len(data)
            duration = (end_sample - start_sample) / sr
            print(f"   ⚠️  Adjusted duration to {duration:.1f}s (reached end of file)")

        ref_audio = data[start_sample:end_sample]

        # Normalize
        peak = np.max(np.abs(ref_audio))
        if peak > 0:
            ref_audio = ref_audio / peak * 0.95

    # Save WAV
    sf.write(wav_path, ref_audio, sr)

    # Save metadata
    metadata = {
        "name": name,
        "source_file": _source_for_metadata(source),
        "start_time": round(float(start), 2),
        "duration": round(float(duration), 2),
        "sample_rate": sr,
        "description": description,
        "gender": gender,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    if separated_by:
        metadata["clean"] = True
        metadata["separated"] = separated_by
    metadata.update(extra_meta)
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)

    print(f"✅ Saved: {wav_path}")
    print(f"   Duration: {duration:.1f}s, {sr} Hz")
    print(f"   Metadata: {json_path}")

    # Validate
    warnings = validate_reference(wav_path)
    if warnings:
        print(f"   ⚠️  Warnings:")
        for w in warnings:
            print(f"      - {w}")

    return wav_path


def _trim_silence_for_validation(wav: np.ndarray, sr: int, top_db: int = 30) -> np.ndarray:
    """Cắt khoảng lặng 2 đầu giống V3TurboVieNeuTTS._preclean_reference_audio để đo duration thực."""
    wav = np.asarray(wav, dtype=np.float32)
    if wav.size == 0 or sr <= 0:
        return wav
    try:
        import librosa
        wav_trimmed, _ = librosa.effects.trim(wav, top_db=top_db)
        return np.asarray(wav_trimmed, dtype=np.float32)
    except Exception:
        nonzero = np.flatnonzero(np.abs(wav) > 1e-5)
        if nonzero.size == 0:
            return wav
        start = max(int(nonzero[0]) - int(0.01 * sr), 0)
        end = min(int(nonzero[-1]) + int(0.01 * sr), len(wav))
        return wav[start:end]


def analyze_reference(wav_path: str) -> dict:
    """Phân tích chất lượng reference audio: duration, effective_duration, sr, peak, SNR, clipping, silence, nghi nhạc nền."""
    info = sf.info(wav_path)
    data, sr = sf.read(wav_path, dtype="float32")
    data = _to_mono(data)
    trimmed = _trim_silence_for_validation(data, sr)
    effective_duration = float(len(trimmed) / sr) if sr > 0 else 0.0
    n = len(data)
    peak = float(np.max(np.abs(data))) if n > 0 else 0.0
    clip_ratio = float(np.mean(np.abs(data) >= 0.99)) if n > 0 else 0.0

    hop = max(1, int(sr * 0.02))
    win = max(1, int(sr * 0.05))
    n_frames = max(0, (n - win) // hop)
    if n_frames > 0:
        rms = np.empty(n_frames, dtype=np.float32)
        for i in range(n_frames):
            seg = data[i * hop:i * hop + win]
            rms[i] = np.sqrt(np.mean(seg ** 2))
        noise_floor = float(np.percentile(rms, 15))
        speech_level = float(np.percentile(rms, 90))
        snr_db = float(20.0 * np.log10(max(speech_level, 1e-7) / max(noise_floor, 1e-7)))
        sil_thr = max(0.005, 0.04 * peak)
        silence_ratio = float(np.mean(rms < sil_thr))
        dynamics = float(np.std(rms) / (np.mean(rms) + 1e-9))
    else:
        noise_floor = 0.0
        speech_level = peak
        snr_db = 0.0
        silence_ratio = 1.0
        dynamics = 0.0

    has_bg_music = bool(
        noise_floor >= 0.015
        or (snr_db < 16.0 and silence_ratio < 0.12)
        or (snr_db < 18.0 and dynamics < 0.50)
    )
    return {
        "duration": float(info.duration),
        "effective_duration": round(effective_duration, 3),
        "samplerate": int(info.samplerate),
        "peak": round(peak, 4),
        "clip_ratio": round(clip_ratio, 6),
        "snr_db": round(snr_db, 2),
        "noise_floor": round(noise_floor, 5),
        "silence_ratio": round(silence_ratio, 4),
        "dynamics": round(dynamics, 3),
        "bg_music_suspect": has_bg_music,
    }


def validate_reference(wav_path: str) -> list:
    """Kiểm tra chất lượng reference audio (C1 + PR #232 ngưỡng 3–8s). Trả về list cảnh báo tiếng Việt."""
    warnings = []
    m = analyze_reference(wav_path)
    eff_dur = m.get("effective_duration", m["duration"])

    if m["duration"] < 3.0:
        warnings.append(f"Thời lượng quá ngắn ({m['duration']:.1f}s < 3.0s). Chất lượng clone có thể giảm (khuyến nghị 3–8s).")
    elif eff_dur < 3.0:
        warnings.append(
            f"Thời lượng giọng thực sau khi cắt khoảng lặng quá ngắn ({eff_dur:.1f}s < 3.0s; file gốc {m['duration']:.1f}s). "
            "Chất lượng clone có thể giảm (khuyến nghị 3–8s)."
        )
    if eff_dur > 8.0:
        warnings.append(
            f"Thời lượng giọng thực quá dài ({eff_dur:.1f}s > 8.0s). "
            "VieNeu v3 Turbo 3.8.6 sẽ chỉ dùng 8s đầu để clone (khuyến nghị 3–8s)."
        )
    elif m["duration"] > 8.0:
        warnings.append(
            f"Thời lượng file > 8.0s ({m['duration']:.1f}s; sau cắt khoảng lặng {eff_dur:.1f}s). "
            "Khuyến nghị giữ reference trong khoảng 3–8s."
        )
    if m["samplerate"] < 16000:
        warnings.append(f"Sample rate thấp ({m['samplerate']} Hz). Nên dùng >= 16000 Hz.")

    if m["peak"] < 0.01:
        warnings.append(f"Âm lượng quá thấp (peak={m['peak']:.4f}). Có thể là file im lặng.")
    elif m["peak"] < 0.1:
        warnings.append(f"Âm lượng thấp (peak={m['peak']:.2f}). Nên normalize.")

    if m["clip_ratio"] > 0.001:
        warnings.append(
            f"Phát hiện clipping/vỡ tiếng ({m['clip_ratio']:.2%} mẫu có |x| >= 0.99). "
            "Nên giảm biên độ hoặc chọn đoạn khác."
        )

    if m["snr_db"] < 12.0:
        warnings.append(
            f"Nhiễu nền cao (SNR ước lượng {m['snr_db']:.1f} dB < 12 dB). "
            "Nên bật --ref-denoise on hoặc tách giọng bằng --separate."
        )
    elif m["snr_db"] < 18.0:
        warnings.append(
            f"Có tạp âm nền nhẹ (SNR ước lượng {m['snr_db']:.1f} dB). "
            "Khuyến nghị bật --ref-denoise on khi tạo audio."
        )

    if m["silence_ratio"] > 0.45:
        warnings.append(
            f"Khoảng lặng quá nhiều ({m['silence_ratio']:.0%}). "
            "Nên chọn đoạn giọng đọc liên tục hơn."
        )

    # Kiểm tra metadata xem file đã clean chưa trước khi nhắc tách nhạc
    is_clean = False
    json_path = wav_path.rsplit(".", 1)[0] + ".json"
    if os.path.exists(json_path):
        try:
            is_clean = bool(json.load(open(json_path, "r", encoding="utf-8")).get("clean"))
        except Exception:
            pass

    if m["bg_music_suspect"] and not is_clean:
        warnings.append(
            f"Nghi lẫn nhạc nền hoặc tạp âm liên tục (noise_floor={m['noise_floor']:.4f}, "
            f"SNR={m['snr_db']:.1f} dB) — nên tách bằng --separate hoặc bật --ref-denoise on."
        )

    return warnings


def preview_voice(name: str, text: str = None, ref_denoise: str = "auto"):
    """Tạo audio test từ reference voice."""
    name = _sanitize_name(name)

    # Handle "active" special case
    if name == "active":
        wav_path = ACTIVE_WAV
        if not os.path.exists(wav_path):
            print("❌ No active voice set.")
            return
    else:
        wav_path, _ = _voice_path(name)
        if not os.path.exists(wav_path):
            print(f"❌ Voice '{name}' not found.")
            return

    if text is None:
        text = "Chào bạn, đây là giọng đọc test. Cuốn sách này nói về cuộc đời của một người phụ nữ."

    use_denoise = should_denoise_reference(wav_path, ref_denoise)
    print(f"🔊 Preview voice: {name}")
    print(f"   Reference: {wav_path} (denoise={'on' if use_denoise else 'off'})")

    try:
        tts = _get_tts()
        tts.add_voice("preview_voice", wav_path, description="Preview", denoise=use_denoise)

        print(f"   Text: \"{text[:60]}...\"")
        t0 = time.time()
        # VieNeu v3 Turbo đã deprecated tham số `style` — phong cách đọc phụ thuộc hoàn toàn vào giọng mẫu
        audio = tts.infer(text, voice="preview_voice", max_chars=256,
                          apply_watermark=False)
        elapsed = time.time() - t0

        # Save
        preview_dir = os.path.join(PROJECT_ROOT, "output", "voice_preview")
        os.makedirs(preview_dir, exist_ok=True)
        preview_path = os.path.join(preview_dir, f"preview_{name}.wav")
        sf.write(preview_path, audio, 48000)

        info = sf.info(preview_path)
        print(f"\n   ✅ Preview: {preview_path}")
        print(f"   Duration: {info.duration:.1f}s | Gen: {elapsed:.1f}s")
    except ImportError:
        print("❌ vieneu not installed. Run: pip install vieneu")
    except Exception as e:
        print(f"❌ Preview failed: {e}")


def list_voices():
    """Liệt kê tất cả voices đã lưu."""
    wavs = sorted([f for f in os.listdir(VOICES_DIR) if f.endswith(".wav")])
    if not wavs:
        print("📭 No voices saved yet.")
        print(f"   Extract with: python scripts/manage_voice.py extract --name <name> --source <mp3> --start <sec>")
        return

    print(f"{'Name':<20} {'Duration':>8} {'Gender':<8} {'Description'}")
    print("-" * 70)
    for wav_file in wavs:
        name = wav_file[:-4]
        _, json_path = _voice_path(name)
        if os.path.exists(json_path):
            with open(json_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            dur = meta.get("duration", "?")
            gender = meta.get("gender", "")
            desc = meta.get("description", "")[:40]
            print(f"{name:<20} {dur:>6.1f}s  {gender:<8} {desc}")
        else:
            info = sf.info(os.path.join(VOICES_DIR, wav_file))
            print(f"{name:<20} {info.duration:>6.1f}s  {'':8} (no metadata)")

    print(f"\n📁 {VOICES_DIR}")


def show_info(name: str):
    """Hiển thị chi tiết 1 voice."""
    name = _sanitize_name(name)
    wav_path, json_path = _voice_path(name)

    if not os.path.exists(wav_path):
        print(f"❌ Voice '{name}' not found.")
        return

    info = sf.info(wav_path)
    m = analyze_reference(wav_path)
    print(f"🔊 Voice: {name}")
    print(f"   File: {wav_path}")
    print(f"   Duration: {info.duration:.1f}s (effective: {m['effective_duration']:.1f}s), {info.samplerate} Hz")
    print(f"   Quality: SNR={m['snr_db']:.1f} dB | Silence={m['silence_ratio']:.0%} | Clip={m['clip_ratio']:.3%} | Peak={m['peak']:.2f}")

    if os.path.exists(json_path):
        with open(json_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        print(f"   Source: {meta.get('source_file', '?')}")
        print(f"   Start: {meta.get('start_time', '?')}s")
        print(f"   Gender: {meta.get('gender', '?')}")
        print(f"   Description: {meta.get('description', '?')}")
        print(f"   Clean: {meta.get('clean', False)} (separated={meta.get('separated', '-')})")
        print(f"   Created: {meta.get('created_at', '?')}")
    else:
        print("   ⚠️  No metadata file")
    warns = validate_reference(wav_path)
    if warns:
        print("   ⚠️  Warnings:")
        for w in warns:
            print(f"      - {w}")


def delete_voice(name: str):
    """Xóa voice."""
    name = _sanitize_name(name)
    wav_path, json_path = _voice_path(name)

    if not os.path.exists(wav_path):
        print(f"❌ Voice '{name}' not found.")
        return

    os.remove(wav_path)
    print(f"🗑️  Deleted: {wav_path}")
    if os.path.exists(json_path):
        os.remove(json_path)
        print(f"🗑️  Deleted: {json_path}")
    for cand in _candidate_files(name):
        try:
            os.remove(cand)
        except OSError:
            pass


def _candidate_files(name: str) -> list:
    """Các file nghe thử `<name>_cand_NN_t<giây>s.mp3` trong output/samples/voice_candidates/."""
    d = os.path.join(PROJECT_ROOT, "output", "samples", "voice_candidates")
    if not os.path.isdir(d):
        return []
    pat = re.compile("^" + re.escape(name) + r"_cand_\d+_t\d+s\.mp3$")
    return [os.path.join(d, f) for f in os.listdir(d) if pat.match(f)]


def rename_voice(old: str, new: str) -> bool:
    """Đổi tên voice: wav/json, tên trong json, file ứng viên, và active.json nếu đang trỏ tới nó."""
    old = _sanitize_name(old)
    new = _sanitize_name(new)
    if not new:
        print("❌ Tên mới không hợp lệ.")
        return False
    old_wav, old_json = _voice_path(old)
    new_wav, new_json = _voice_path(new)
    if not os.path.exists(old_wav):
        print(f"❌ Voice '{old}' not found.")
        return False
    if old == new:
        print("ℹ️  Tên mới trùng tên cũ.")
        return True
    if os.path.exists(new_wav) or os.path.exists(new_json):
        print(f"❌ Đã có voice tên '{new}'.")
        return False

    os.replace(old_wav, new_wav)
    meta = {}
    if os.path.exists(old_json):
        with open(old_json, "r", encoding="utf-8") as f:
            meta = json.load(f)
        os.remove(old_json)
    meta["name"] = new
    with open(new_json, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    for cand in _candidate_files(old):
        base = os.path.basename(cand)
        os.replace(cand, os.path.join(os.path.dirname(cand), new + base[len(old):]))

    if os.path.exists(ACTIVE_JSON):
        try:
            with open(ACTIVE_JSON, "r", encoding="utf-8") as f:
                act = json.load(f)
            if act.get("name") == old:
                act["name"] = new
                with open(ACTIVE_JSON, "w", encoding="utf-8") as f:
                    json.dump(act, f, ensure_ascii=False, indent=2)
        except (OSError, ValueError):
            pass
    print(f"✅ Đã đổi tên voice: {old} → {new}")
    return True


def set_active(name: str):
    """Chọn voice đang dùng: copy → active.wav + active.json."""
    name = _sanitize_name(name)
    wav_path, json_path = _voice_path(name)

    if not os.path.exists(wav_path):
        print(f"❌ Voice '{name}' not found. Use 'list' to see available voices.")
        return

    # Copy WAV
    import shutil
    shutil.copy2(wav_path, ACTIVE_WAV)

    # Copy JSON (or create minimal one)
    if os.path.exists(json_path):
        shutil.copy2(json_path, ACTIVE_JSON)
    else:
        meta = {"name": name, "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        with open(ACTIVE_JSON, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

    info = sf.info(ACTIVE_WAV)
    m = analyze_reference(ACTIVE_WAV)
    print(f"✅ Active voice: {name}")
    print(f"   File: {ACTIVE_WAV}")
    print(f"   Duration: {info.duration:.1f}s (effective: {m['effective_duration']:.1f}s), {info.samplerate} Hz")


def show_active():
    """Hiển thị voice đang dùng."""
    if not os.path.exists(ACTIVE_WAV):
        print("⚠️  No active voice set.")
        print(f"   Set with: python scripts/manage_voice.py set-active <name>")
        return

    info = sf.info(ACTIVE_WAV)
    print(f"🔊 Active voice: {info.duration:.1f}s, {info.samplerate} Hz")
    print(f"   File: {ACTIVE_WAV}")

    if os.path.exists(ACTIVE_JSON):
        with open(ACTIVE_JSON, "r", encoding="utf-8") as f:
            meta = json.load(f)
        print(f"   Name: {meta.get('name', '?')}")
        print(f"   Source: {meta.get('source_file', '?')}")
        print(f"   Description: {meta.get('description', '?')}")


def resolve_voice(auto_set: bool = True, non_interactive: bool = False) -> str | None:
    """
    Tự động chọn voice để dùng.
    1. Nếu active.wav tồn tại → dùng luôn
    2. Nếu có voices nhưng chưa set → hỏi user chọn
    3. Nếu không có voice nào → trả về None

    non_interactive=True: không gọi input(), tự động chọn voice đầu tiên.
    Returns: path to active.wav, hoặc None nếu không có voice.
    """
    # 1. Active voice đã có
    if os.path.exists(ACTIVE_WAV):
        meta = {}
        if os.path.exists(ACTIVE_JSON):
            with open(ACTIVE_JSON, "r", encoding="utf-8") as f:
                meta = json.load(f)
        name = meta.get("name", "active")
        print(f"🔊 Using active voice: {name}")
        return ACTIVE_WAV

    # 2. Có voices nhưng chưa set active
    voices = _list_voice_names()
    if not voices:
        print("❌ No voices found. Run:")
        print('   python scripts/manage_voice.py extract --name <name> --source <mp3> --start 120 --duration 8')
        return None

    if len(voices) == 1:
        # Only 1 voice → auto-select
        name = voices[0]
        print(f"🔊 Only 1 voice available, auto-selecting: {name}")
        if auto_set:
            set_active(name)
        return _voice_path(name)[0]

    # Multiple voices → ask user (hoặc auto-select nếu non-interactive)
    if non_interactive:
        name = voices[0]
        print(f"🔊 Non-interactive mode: tự động chọn voice đầu tiên: {name}")
        if auto_set:
            set_active(name)
        return _voice_path(name)[0]

    print("🔊 Available voices:")
    for i, name in enumerate(voices):
        _, json_path = _voice_path(name)
        desc = ""
        if os.path.exists(json_path):
            with open(json_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            desc = meta.get("description", "")[:50]
        print(f"   [{i+1}] {name} — {desc}")

    while True:
        try:
            choice = input(f"\nChọn voice [1-{len(voices)}]: ").strip()
            idx = int(choice) - 1
            if 0 <= idx < len(voices):
                name = voices[idx]
                if auto_set:
                    set_active(name)
                return _voice_path(name)[0]
            print(f"   Invalid choice. Enter 1-{len(voices)}.")
        except (ValueError, EOFError):
            print("   Invalid input.")
            return None


def _list_voice_names() -> list:
    """Liệt kê tên tất cả voices (trừ active.wav)."""
    if not os.path.exists(VOICES_DIR):
        return []
    return sorted([
        f[:-4] for f in os.listdir(VOICES_DIR)
        if f.endswith(".wav") and f != "active.wav"
    ])


def main():
    configure_vieneu_logging()
    parser = argparse.ArgumentParser(description="Quản lý reference audio cho voice cloning")
    sub = parser.add_subparsers(dest="command")

    # extract
    p_ext = sub.add_parser("extract", help="Extract reference audio từ MP3/WAV")
    p_ext.add_argument("--name", required=True, help="Tên voice (vd: van_tinh)")
    p_ext.add_argument("--source", required=True, help="Path file MP3/WAV nguồn")
    p_ext.add_argument("--start", type=float, default=120.0, help="Thời gian bắt đầu (giây, default: 120)")
    p_ext.add_argument("--duration", type=float, default=8.0, help="Thời lượng (giây, default: 8)")
    p_ext.add_argument("--description", default="", help="Mô tả voice")
    p_ext.add_argument("--gender", default="", help="Giới tính (male/female)")
    p_ext.add_argument("--auto", action="store_true",
                       help="Tự động tìm đoạn giọng sạch nhất (energy VAD)")
    p_ext.add_argument("--separate", action="store_true",
                       help="Tách giọng khỏi nhạc nền bằng Demucs (htdemucs, vocals) trước khi cắt")
    p_ext.add_argument("--auto-best", nargs="?", const=6, type=int, default=0, metavar="N",
                       help="Thử N đoạn ứng viên, chấm điểm độ giống giọng + (1-CER) và lưu đoạn tốt nhất (mặc định N=6)")
    p_ext.add_argument("--gpu", action="store_true", help="Dùng CUDA GPU cho TTS/ASR khi chạy --auto-best")

    # list
    sub.add_parser("list", help="Liệt kê tất cả voices")

    # info
    p_info = sub.add_parser("info", help="Xem chi tiết voice")
    p_info.add_argument("name", help="Tên voice")

    # delete
    p_ren = sub.add_parser("rename", help="Đổi tên voice")
    p_ren.add_argument("name", help="Tên hiện tại")
    p_ren.add_argument("new_name", help="Tên mới")

    p_del = sub.add_parser("delete", help="Xóa voice")
    p_del.add_argument("name", help="Tên voice")

    # set-active
    p_act = sub.add_parser("set-active", help="Chọn voice đang dùng (copy → active.wav)")
    p_act.add_argument("name", help="Tên voice")

    # active
    sub.add_parser("active", help="Xem voice đang dùng")

    # preview
    p_prev = sub.add_parser("preview", help="Preview voice (tạo audio test)")
    p_prev.add_argument("name", help="Tên voice (hoặc 'active')")
    p_prev.add_argument("--text", default=None, help="Text để đọc (default: sample text)")
    p_prev.add_argument("--ref-denoise", choices=["auto", "on", "off"], default="auto",
                        help="Khử nhiễu giọng mẫu (auto=bật nếu chưa clean, on, off)")

    args = parser.parse_args()

    if args.command == "extract":
        extract_voice(args.name, args.source, args.start, args.duration,
                      args.description, args.gender, auto=args.auto,
                      separate=args.separate, auto_best=args.auto_best,
                      use_gpu=args.gpu)
    elif args.command == "list":
        list_voices()
    elif args.command == "info":
        show_info(args.name)
    elif args.command == "rename":
        sys.exit(0 if rename_voice(args.name, args.new_name) else 1)
    elif args.command == "delete":
        delete_voice(args.name)
    elif args.command == "set-active":
        set_active(args.name)
    elif args.command == "active":
        show_active()
    elif args.command == "preview":
        preview_voice(args.name, args.text, ref_denoise=args.ref_denoise)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
