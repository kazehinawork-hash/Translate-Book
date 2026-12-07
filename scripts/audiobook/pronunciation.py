"""
Pronunciation lexicon — map tên riêng/thuật ngữ → phiên âm đúng trước TTS.

Thứ tự ưu tiên (áp dụng ĐÚNG 1 LẦN trước sea_g2p và trước chunking):
  1. Inline overrides [[term|replacement]] / [[replacement]] (cao nhất — luôn thắng)
  2. Per-book pronunciation JSON (working/profile/<slug>-pronunciation.json)
  3. Extra lexicon (--pronounce-json)
  4. DEFAULT_PRONOUNCE (từ mượn / viết tắt tiếng Anh đọc kiểu Việt)

Quy tắc khớp hoa/thường:
  - Key có chữ HOA (vd "AI", "An") → khớp PHÂN BIỆT hoa/thường (case-sensitive).
  - Key toàn chữ thường (vd "google", "an") → khớp KHÔNG phân biệt hoa/thường.
  - Khớp từ dài trước (longest-key-first), ranh giới từ (word-boundary aware).
"""
from __future__ import annotations

import json
import os
import re
from typing import Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ── Từ điển phát âm ngoại lệ mặc định (từ mượn/tiếng Anh Việt hoá) ────────────
# Rà sạch: mọi giá trị đều là âm đọc tiếng Việt, không còn chữ Latin đứng riêng.
DEFAULT_PRONOUNCE: dict[str, str] = {
    "ok": "ô kê",
    "oke": "ô kê",
    "okay": "ô kê",
    "AI": "ê a i",  # chỉ viết HOA (viết tắt AI), không đụng "ai" (đại từ tiếng Việt)
    "wifi": "uy phai",
    "wi-fi": "uy phai",
    "tv": "tê vi",
    "tivi": "ti vi",
    "sms": "ét em mờ ét",
    "email": "i meo",
    "e-mail": "i meo",
    "website": "uép xai",
    "web": "uép",
    "app": "ép",
    "apps": "ép",
    "iphone": "ai phôn",
    "android": "an đroi",
    "windows": "uin đâu",
    "software": "phần mềm",
    "hardware": "phần cứng",
    "bim": "bim",
    "data": "đa ta",
    "file": "phai",
    "files": "phai",
    "server": "xơ vơ",
    "cloud": "clao",
    "online": "on lai",
    "offline": "óp phai",
    "internet": "in tơ nét",
    "google": "gu gồ",
    "youtube": "iu túp",
    "facebook": "phây búc",
    "chat": "chát",
    "video": "vi đê ô",
    "audio": "au đi ô",
    "photo": "phô tô",
    "robot": "rô bốt",
    "computer": "côm piu tơ",
    "laptop": "láp tốp",
    "phone": "phôn",
    "tablet": "táp lét",
    "camera": "ca mê ra",
    "gps": "gi pi ét",
    "bluetooth": "bơ lu tút",
    "html": "hát tê em mờ en",
    "css": "xê ét ét",
    "pdf": "pi đi ép",
    "docx": "đóc ích",
    "xlsx": "ích eo ét ích",
    "api": "ê pi ai",
    "url": "iu a en",
    "www": "u u u",
    "https": "hát tê tê pê ét",
    "http": "hát tê tê pi",
    "vpn": "vi pi en",
}

# ── Inline overrides: [[term|replacement]] / [[replacement]] ───────────────────
_INLINE_RE = re.compile(r"\[\[([^\]]{0,256})\]\]")


def apply_inline_overrides(text: str) -> str:
    """Resolve [[term|replacement]] → replacement, [[replacement]] → replacement."""
    if not text or "[[" not in text:
        return text or ""

    def _repl(m):
        inner = m.group(1)
        if "|" in inner:
            inner = inner.split("|", 1)[1]
        return inner

    return _INLINE_RE.sub(_repl, text)


# ── Lexicon matching (word-boundary aware, longest-first, case-aware) ─────────

def _boundary_prefix(key: str) -> str:
    return r"\b" if key[:1].isalnum() or key[:1] == "_" else ""


def _boundary_suffix(key: str) -> str:
    return r"\b" if key[-1:].isalnum() or key[-1:] == "_" else ""


def _is_case_sensitive(key: str) -> bool:
    """Key có chữ HOA → phân biệt hoa/thường; toàn chữ thường → không phân biệt."""
    return key != key.lower()


def _compile(lexicon: dict[str, str]):
    """Build single alternation regex + lookups.

    - Keys sorted longest-first; khi bằng độ dài, key phân biệt hoa/thường ưu tiên trước.
    - Key có chữ HOA dùng exact match; key toàn thường dùng ``(?i:...)``.
    """
    valid = {k: v for k, v in lexicon.items() if k and v}
    if not valid:
        return None, {}, {}

    keys = sorted(
        valid.keys(),
        key=lambda k: (-len(k), 0 if _is_case_sensitive(k) else 1, k),
    )
    exact_lookup: dict[str, str] = {}
    ci_lookup: dict[str, str] = {}
    alts: list[str] = []

    for k in keys:
        core = f"{_boundary_prefix(k)}{re.escape(k)}{_boundary_suffix(k)}"
        if _is_case_sensitive(k):
            exact_lookup[k] = valid[k]
            alts.append(core)
        else:
            ci_lookup[k.casefold()] = valid[k]
            alts.append(f"(?i:{core})")

    pattern = re.compile("(?:" + "|".join(alts) + ")")
    return pattern, exact_lookup, ci_lookup


def apply_lexicon(text: str, lexicon: dict[str, str]) -> str:
    """Replace whole-word occurrences of each key with respelling.

    - Key có chữ HOA → khớp phân biệt hoa/thường.
    - Key toàn thường → khớp không phân biệt hoa/thường.
    - Longest-key-first, single-pass (không rescan kết quả thay thế).
    """
    if not text or not lexicon:
        return text or ""
    pattern, exact_lookup, ci_lookup = _compile(lexicon)
    if pattern is None:
        return text

    def _repl(m):
        matched = m.group(0)
        if matched in exact_lookup:
            return exact_lookup[matched]
        return ci_lookup.get(matched.casefold(), matched)

    return pattern.sub(_repl, text)


# ── Load pronunciation dicts ───────────────────────────────────────────────────

def load_pronunciation_json(path: str) -> dict[str, str]:
    """Load {term: replacement} dạng thay chữ từ JSON, giữ nguyên hoa/thường của key.

    Bỏ qua các mục dạng dict ``{"phoneme": "..."}`` (nạp riêng qua ``load_phoneme_dict_json``)
    và bỏ qua giá trị rỗng hoặc bắt đầu bằng 'TODO:'.
    """
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        out: dict[str, str] = {}
        for k, v in data.items():
            if isinstance(v, dict):
                continue
            ks = str(k).strip()
            vs = str(v).strip() if v is not None else ""
            if not ks or not vs or vs.startswith("TODO:"):
                continue
            out[ks] = vs
        return out
    except Exception:
        return {}


def load_phoneme_dict_json(path: str) -> dict[str, str]:
    """Load các mục phát âm dạng âm vị ``{"từ": {"phoneme": "..."}}`` từ JSON."""
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        out: dict[str, str] = {}
        for k, v in data.items():
            if not isinstance(v, dict):
                continue
            ks = str(k).strip()
            ph = v.get("phoneme")
            phs = str(ph).strip() if ph is not None else ""
            if not ks or not phs or phs.startswith("TODO:"):
                continue
            out[ks] = phs
        return out
    except Exception:
        return {}


def load_phoneme_overrides(
    slug: Optional[str] = None,
    extra_path: Optional[str] = None,
) -> dict[str, str]:
    """Nạp phoneme_dict gộp cho VieNeu 3.8.6+: per-book JSON > --pronounce-json."""
    merged: dict[str, str] = {}
    if extra_path:
        merged.update(load_phoneme_dict_json(extra_path))
    if slug:
        pron_path = os.path.join(
            PROJECT_ROOT, "working", "profile", f"{slug}-pronunciation.json"
        )
        merged.update(load_phoneme_dict_json(pron_path))
    return merged


def get_phonemes(text: str, phoneme_dict: Optional[dict[str, str]] = None) -> str:
    """In/trả về chuỗi phoneme của câu qua ``vieneu_utils.phonemize_text``."""
    from vieneu_utils.phonemize_text import phonemize_text_with_emotions
    if phoneme_dict:
        return phonemize_text_with_emotions(text, phoneme_dict=phoneme_dict)
    return phonemize_text_with_emotions(text)


def load_glossary_pronunciation(slug: str) -> dict[str, str]:
    """Deprecated placeholder — dùng build_pronunciation.py để sinh nháp từ master.csv."""
    return {}


# ── Main API ───────────────────────────────────────────────────────────────────

def apply_pronunciation(
    text: str,
    slug: Optional[str] = None,
    extra_lexicon: Optional[dict[str, str]] = None,
    include_default: bool = True,
) -> str:
    """Áp dụng phát âm ngoại lệ ĐÚNG 1 LẦN trước sea_g2p & chunking.

    Thứ tự ưu tiên (cao thắng thấp):
      1. Inline [[term|replacement]] / [[replacement]] (bảo vệ bằng placeholder, không bị lexicon ghi đè)
      2. Per-book pronunciation JSON (working/profile/<slug>-pronunciation.json)
      3. Extra lexicon (--pronounce-json)
      4. DEFAULT_PRONOUNCE
    """
    if not text:
        return ""

    # 1. Tách và giữ chỗ inline [[...]] để lexicon không đè lên kết quả inline
    inline_slots: list[str] = []
    if "[[" in text:
        def _mask_inline(m):
            inner = m.group(1)
            if "|" in inner:
                inner = inner.split("|", 1)[1]
            idx = len(inline_slots)
            inline_slots.append(inner)
            return f"\x00INL{idx}\x00"

        work = _INLINE_RE.sub(_mask_inline, text)
    else:
        work = text

    # 2. Gộp từ điển theo thứ tự ưu tiên tăng dần: DEFAULT < extra_lexicon < per-book
    merged: dict[str, str] = {}
    if include_default:
        merged.update(DEFAULT_PRONOUNCE)

    if extra_lexicon:
        for k, v in extra_lexicon.items():
            ks = str(k).strip()
            vs = str(v).strip() if v is not None else ""
            if ks and vs and not vs.startswith("TODO:"):
                merged[ks] = vs

    if slug:
        pron_path = os.path.join(
            PROJECT_ROOT, "working", "profile", f"{slug}-pronunciation.json"
        )
        book_dict = load_pronunciation_json(pron_path)
        if book_dict:
            merged.update(book_dict)

    # 3. Áp dụng lexicon 1 lần (longest-key-first, case-aware)
    out = apply_lexicon(work, merged) if merged else work

    # 4. Khôi phục inline overrides
    if inline_slots:
        for idx, val in enumerate(inline_slots):
            out = out.replace(f"\x00INL{idx}\x00", val)

    return out


def _main():
    import argparse
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Công cụ kiểm tra từ điển phát âm & phoneme VieNeu")
    parser.add_argument("--show-phonemes", metavar="TEXT", help="In chuỗi phoneme của câu qua vieneu_utils.phonemize_text")
    parser.add_argument("--slug", default=None, help="Slug sách để áp dụng phoneme_dict per-book khi xem phoneme")
    args = parser.parse_args()

    if args.show_phonemes is not None:
        ph_dict = load_phoneme_overrides(slug=args.slug) if args.slug else None
        print(get_phonemes(args.show_phonemes, phoneme_dict=ph_dict or None))
    else:
        parser.print_help()


if __name__ == "__main__":
    _main()
