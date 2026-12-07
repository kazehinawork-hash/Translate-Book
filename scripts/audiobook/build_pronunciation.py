"""
Tạo nháp từ điển phát âm per-book (working/profile/<slug>-pronunciation.json) từ glossary/master.csv (D1).

Đọc glossary/master.csv qua filter_for_book() (scripts/common/glossary_lib.py), lọc các
`target` có chứa từ Latin ngoại/tên nước ngoài chưa thuần Việt rồi merge vào
working/profile/<slug>-pronunciation.json.

LUÔN giữ nguyên các mục người dùng đã điền/sửa (không ghi đè).

Usage:
    python scripts/audiobook/build_pronunciation.py --slug zuo-yi-ge-you-jing-jie-de-nu-zi
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
COMMON_DIR = PROJECT_ROOT / "scripts" / "common"
AUDIOBOOK_DIR = Path(__file__).resolve().parent
for d in (str(COMMON_DIR), str(AUDIOBOOK_DIR)):
    if d not in sys.path:
        sys.path.insert(0, d)

from glossary_lib import load_all, filter_for_book
from pronunciation import DEFAULT_PRONOUNCE

# Chữ cái ngoại lai không có trong chính tả tiếng Việt chuẩn
_FOREIGN_LETTER_RE = re.compile(r"[fjwzFJWZ]")
# Cụm phụ âm ngoại lai hoặc phụ âm cuối không thuộc vần tiếng Việt (c, ch, m, n, ng, nh, p, t)
_FOREIGN_CLUSTER_RE = re.compile(
    r"\b[a-zA-Z]*(?:bl|br|cl|cr|dr|fl|fr|gl|gr|pl|pr|sc|sh|sk|sl|sm|sn|sp|st|sw|"
    r"oo|ee|aa|ck|gh|ph$|th$|qu$|ch(?=[aeiouy])|[^aeiouyà-ỹ\s]{3,}|"
    r"[bdfgklqrsvxz]$)[a-zA-Z]*\b",
    re.IGNORECASE,
)
# Token thuần ASCII dài >= 2 ký tự không mang dấu tiếng Việt (trừ các từ mượn phổ biến/chức danh)
_ASCII_WORD_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9'-]{1,}\b")

# Các từ tiếng Việt không dấu hợp lệ rất hay gặp trong văn bản (để giảm false positive)
_VI_NO_DIACRITIC_COMMON = frozenset({
    "ba", "ban", "bao", "bay", "be", "ben", "bi", "bien", "biet", "binh", "bo", "bon",
    "bong", "buon", "ca", "cac", "cai", "cam", "can", "cao", "cat", "cau", "cay", "cha",
    "chan", "chat", "chau", "che", "chen", "chi", "chia", "chiec", "chien", "chieu",
    "chim", "chin", "cho", "choi", "chon", "chong", "chu", "chua", "chuc", "chung",
    "chuyen", "co", "con", "cong", "cu", "cua", "cuc", "cung", "cuoi", "cuon", "da",
    "dai", "dan", "dang", "danh", "dao", "dat", "dau", "day", "de", "dem", "den", "dep",
    "di", "dia", "diem", "dien", "dieu", "dinh", "do", "doa", "doc", "doi", "don", "dong",
    "du", "dua", "duc", "dung", "duoc", "duoi", "duong", "em", "ga", "gai", "gan", "gang",
    "gap", "gat", "gau", "gay", "ghe", "ghi", "gia", "giai", "giam", "gian", "giao",
    "giay", "gio", "gioi", "giong", "giu", "giua", "giup", "go", "goi", "gom", "gon",
    "gop", "ha", "hai", "ham", "han", "hang", "hanh", "hao", "hat", "hay", "he", "hen",
    "het", "hien", "hieu", "hinh", "ho", "hoa", "hoac", "hoan", "hoang", "hoc", "hoi",
    "hom", "hon", "hong", "hop", "hu", "hua", "hung", "huong", "huu", "im", "in", "it",
    "ke", "kem", "ken", "keo", "kep", "ket", "keu", "kha", "khac", "khach", "khai",
    "kham", "khan", "khang", "khao", "khat", "khau", "khe", "khen", "khi", "khien",
    "kho", "khoa", "khoai", "khoan", "khoang", "khoe", "khoi", "khong", "khu", "khua",
    "khuc", "khung", "khuyen", "kia", "kiem", "kien", "kiet", "kieu", "kim", "kinh",
    "la", "lac", "lai", "lam", "lan", "lang", "lanh", "lao", "lap", "lat", "lau", "lay",
    "le", "len", "leo", "lep", "let", "li", "lien", "lieu", "linh", "lo", "loa", "loai",
    "loan", "loc", "loi", "lon", "long", "lop", "lot", "lu", "lua", "luc", "lui", "lun",
    "lung", "luon", "luot", "luu", "ly", "ma", "mac", "mai", "man", "mang", "manh", "mao",
    "mat", "mau", "may", "me", "mem", "men", "meo", "met", "mi", "mien", "mieu", "minh",
    "mo", "moc", "moi", "mon", "mong", "mot", "mu", "mua", "muc", "mui", "mun", "muon",
    "muoi", "muot", "my", "na", "nam", "nan", "nang", "nao", "nap", "nau", "nay", "ne",
    "nem", "nen", "neo", "nep", "net", "neu", "nga", "ngai", "ngam", "ngan", "ngang",
    "nganh", "ngao", "ngay", "nghe", "nghi", "nghia", "nghin", "ngo", "ngoa", "ngoai",
    "ngoc", "ngoi", "ngon", "ngot", "ngu", "ngung", "nguoc", "nguoi", "nha", "nhac",
    "nhai", "nham", "nhan", "nhang", "nhanh", "nhao", "nhap", "nhat", "nhau", "nhe",
    "nhi", "nhieu", "nhin", "nho", "nhom", "nhon", "nhu", "nhung", "nhuong", "ni", "niem",
    "nin", "ninh", "no", "noi", "non", "nong", "nu", "nua", "nuc", "nui", "nuoc", "nuoi",
    "o", "oi", "om", "on", "ong", "op", "ot", "pha", "phai", "pham", "phan", "phang",
    "phap", "phat", "phe", "phen", "phi", "phien", "phim", "pho", "phoi", "phon", "phong",
    "phu", "phuc", "phung", "phuong", "phut", "qua", "quai", "quan", "quang", "quanh",
    "quat", "quay", "que", "quen", "quet", "qui", "quoc", "quy", "quyen", "quyet", "ra",
    "rac", "rai", "ran", "rang", "ranh", "rao", "rap", "rat", "rau", "ray", "re", "ren",
    "reo", "ret", "ri", "rieng", "ro", "roi", "rom", "ron", "rong", "rot", "ru", "rua",
    "ruc", "rui", "run", "rung", "ruoi", "ruong", "ruot", "rut", "sa", "sac", "sai",
    "sam", "san", "sang", "sanh", "sao", "sap", "sat", "sau", "say", "se", "sen", "set",
    "si", "sieu", "sinh", "so", "soa", "soc", "soi", "som", "son", "song", "sot", "su",
    "sua", "suc", "sui", "sum", "sung", "suoi", "suon", "suot", "sut", "suy", "ta", "tac",
    "tai", "tam", "tan", "tang", "tanh", "tao", "tap", "tat", "tau", "tay", "te", "ten",
    "tet", "tha", "thac", "thai", "tham", "than", "thang", "thanh", "thao", "thap", "that",
    "thau", "thay", "the", "them", "then", "theo", "thep", "thet", "thi", "thich", "thien",
    "thiet", "thieu", "thinh", "thit", "tho", "thoa", "thoai", "thoat", "thoi", "thon",
    "thong", "thot", "thu", "thua", "thuan", "thuat", "thuc", "thue", "thui", "thung",
    "thuoc", "thuong", "thuy", "thuyen", "thuyet", "ti", "tia", "tic", "tich", "tiec",
    "tiem", "tien", "tiep", "tiet", "tieu", "tim", "tin", "tinh", "tip", "tivi", "to",
    "toa", "toan", "toc", "toi", "tom", "ton", "tong", "top", "tot", "tra", "trai", "tram",
    "tran", "trang", "tranh", "trao", "trat", "trau", "tray", "tre", "tren", "treo",
    "tri", "trien", "trieu", "trinh", "tro", "troi", "tron", "trong", "tru", "trua",
    "truc", "trung", "truoc", "truyen", "tu", "tua", "tuan", "tuc", "tui", "tum", "tung",
    "tuoi", "tuong", "tut", "tuy", "tuyen", "tuyet", "u", "ua", "uc", "ui", "um", "un",
    "ung", "uoc", "uon", "uong", "up", "ut", "uy", "va", "vac", "vai", "van", "vang",
    "vanh", "vao", "vat", "vay", "ve", "ven", "veo", "vet", "vi", "via", "viec", "vien",
    "viet", "vinh", "vo", "voi", "von", "vong", "vot", "vu", "vua", "vuc", "vui", "vung",
    "vuon", "vuot", "vut", "xa", "xac", "xai", "xam", "xan", "xang", "xanh", "xao",
    "xap", "xat", "xau", "xay", "xe", "xem", "xen", "xeo", "xep", "xet", "xi", "xin",
    "xinh", "xo", "xoa", "xoan", "xoay", "xoi", "xom", "xon", "xong", "xu", "xua",
    "xuan", "xuat", "xuc", "xui", "xung", "xuoi", "xuong", "xuyen", "y", "yen", "yeu",
})


def is_foreign_latin_token(token: str) -> bool:
    """Phát hiện token Latin ngoại lai / tên nước ngoài cần gợi ý phiên âm."""
    if not token or len(token) < 2:
        return False
    low = token.lower()
    if low in _VI_NO_DIACRITIC_COMMON:
        return False
    if low in DEFAULT_PRONOUNCE or token in DEFAULT_PRONOUNCE:
        return False
    # Có chữ cái ngoại lai f, j, w, z
    if _FOREIGN_LETTER_RE.search(token):
        return True
    # Có cụm phụ âm / âm cuối không phải tiếng Việt
    if _FOREIGN_CLUSTER_RE.search(token):
        return True
    # Từ viết HOA toàn bộ >= 2 ký tự (viết tắt như CEO, KPI, MBA...)
    if len(token) >= 2 and token.isupper():
        return True
    return False


def extract_foreign_terms(rows: list[dict]) -> list[tuple[str, str]]:
    """Trích các từ Latin ngoại/tên nước ngoài từ cột `target` của glossary rows.

    Trả về list of (term, note_context).
    """
    found: dict[str, str] = {}
    for r in rows:
        target = (r.get("target") or "").strip()
        if not target:
            continue
        for m in _ASCII_WORD_RE.finditer(target):
            tok = m.group(0).strip("'-")
            if is_foreign_latin_token(tok) and tok not in found:
                found[tok] = f"TODO: phiên âm cho '{tok}' (từ glossary: {target})"
    return sorted(found.items(), key=lambda x: x[0].lower())


def build_pronunciation_draft(slug: str) -> tuple[Path, int, int]:
    """Tạo/merge nháp working/profile/<slug>-pronunciation.json (không ghi đè mục cũ).

    Trả về (out_path, added_count, total_count).
    """
    rows = load_all()
    filtered = filter_for_book(rows, slug)
    candidates = extract_foreign_terms(filtered)

    out_path = PROJECT_ROOT / "working" / "profile" / f"{slug}-pronunciation.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    existing: dict[str, str] = {}
    if out_path.exists():
        try:
            loaded = json.loads(out_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}

    # Chỉ thêm key mới (không ghi đè key người dùng đã sửa, kể cả so sánh lowercase nếu muốn)
    existing_lower = {k.lower() for k in existing}
    added = 0
    for term, placeholder in candidates:
        if term not in existing and term.lower() not in existing_lower:
            existing[term] = placeholder
            added += 1

    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out_path)
    return out_path, added, len(existing)


def main():
    parser = argparse.ArgumentParser(description="Sinh nháp pronunciation.json từ glossary/master.csv")
    parser.add_argument("--slug", required=True, help="Slug cuốn sách")
    args = parser.parse_args()

    out_path, added, total = build_pronunciation_draft(args.slug)
    print(f"📖 Đã cập nhật nháp phát âm: {out_path}")
    print(f"   Thêm mới: {added} mục (giữ nguyên mục người dùng đã sửa; tổng {total} mục)")


if __name__ == "__main__":
    main()
