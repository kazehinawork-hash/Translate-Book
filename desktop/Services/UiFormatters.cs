using System;
using System.Collections.Generic;

namespace TranslateBook.Services;

/// <summary>
/// Ánh xạ mã trạng thái QA từ asr_check.py sang nhãn tiếng Việt dễ hiểu.
/// </summary>
public static class QaStatusMapper
{
    public static string ToVietnamese(string? status)
    {
        if (string.IsNullOrWhiteSpace(status)) return "Chưa rõ";
        return status.Trim().ToLowerInvariant() switch
        {
            "ok" => "Đạt",
            "text_mismatch" => "Lệch văn bản",
            "text_changed" => "Đổi văn phong",
            "alignment_collapse" => "Dồn căn chỉnh",
            "mapped" => "Lệch mục lục",
            "asr_gap" => "Khoảng lặng ASR",
            "scan_artifact" => "Lỗi quét giả",
            "lặp" => "Lặp cụm từ",
            "nuốt chữ" => "Nuốt chữ",
            "sai chữ" => "Sai chữ",
            "error" => "Lỗi đọc",
            "suspect" => "Nghi vấn",
            "warning" => "Cảnh báo",
            _ => status.Trim()
        };
    }
}

/// <summary>
/// Quy tắc lọc danh sách sách và định dạng hiển thị số liệu trên thẻ sách.
/// </summary>
public static class BookDisplayHelper
{
    /// <summary>
    /// Tab Input chỉ hiển thị sách chưa dịch (input/chua-lam).
    /// Sách trong input/da-dich hoặc input/da-audio không hiển thị ở tab Input.
    /// </summary>
    public static bool IsInputTabCategory(string? category)
    {
        return string.Equals(category?.Trim(), "chua-lam", StringComparison.OrdinalIgnoreCase);
    }

    public static string FormatChunksDisplay(int progressCount, int totalChunks, bool hasViMd)
    {
        if (totalChunks > 0)
            return $"{progressCount}/{totalChunks}";
        if (progressCount > 0)
            return progressCount.ToString();
        return hasViMd ? "—" : "0";
    }

    public static string FormatEpubDisplay(bool hasEpub) => hasEpub ? "✓" : "—";

    public static string FormatAudioDisplay(int mp3Count) => mp3Count > 0 ? mp3Count.ToString() : "—";

    /// <summary>
    /// Hiển thị trạng thái audio thật trên thẻ sách ("Audio 43/43 chương" hoặc "Audio 26/37 — thiếu 11").
    /// Nếu không rõ tổng hoặc tử &gt; mẫu (vi.md đã sửa khác bản audio cũ) thì tuyệt đối không hiện mẫu số / "thiếu", chỉ hiện "Audio N chương".
    /// </summary>
    public static string FormatAudioChapterStatus(int mp3Count, int totalChapters)
    {
        if (mp3Count <= 0)
            return "Chưa có audio";
        if (totalChapters > 0 && mp3Count <= totalChapters)
        {
            if (mp3Count == totalChapters)
                return $"Audio {mp3Count}/{totalChapters} chương";
            return $"Audio {mp3Count}/{totalChapters} — thiếu {totalChapters - mp3Count}";
        }
        return $"Audio {mp3Count} chương";
    }

    /// <summary>Gom danh sách sách thành từng hàng theo số cột hiển thị.</summary>
    public static List<List<T>> GroupIntoRows<T>(IEnumerable<T> items, int columns)
    {
        int col = Math.Clamp(columns, 1, 6);
        var rows = new List<List<T>>();
        List<T>? current = null;
        foreach (var item in items)
        {
            if (current == null || current.Count >= col)
            {
                current = new List<T>(col);
                rows.Add(current);
            }
            current.Add(item);
        }
        return rows;
    }
}
