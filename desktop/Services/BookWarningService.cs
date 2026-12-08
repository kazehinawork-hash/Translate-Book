using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text.Json;

namespace TranslateBook.Services;

public sealed record BookWarningSnapshot(
    bool IsTextNewerThanAudio,
    bool HasDuplicatePassages,
    int DuplicatePassageCount,
    bool HasMetadataMismatch);

/// <summary>
/// Tính toán chip cảnh báo cho từng sách ở nền, có cache theo mtime để không làm chậm LoadBooks.
/// </summary>
public sealed class BookWarningService
{
    private sealed record CachedEntry(
        DateTime ViMdMtimeUtc,
        DateTime MaxMp3MtimeUtc,
        DateTime MetadataMtimeUtc,
        DateTime DupReportMtimeUtc,
        BookWarningSnapshot Snapshot);

    private readonly object _lock = new();
    private readonly Dictionary<string, CachedEntry> _cache = new(StringComparer.OrdinalIgnoreCase);

    private DateTime _cachedDupReportMtimeUtc = DateTime.MinValue;
    private Dictionary<string, DuplicateBookSummary> _cachedDupMap = new(StringComparer.OrdinalIgnoreCase);

    public void Clear()
    {
        lock (_lock)
        {
            _cache.Clear();
            _cachedDupReportMtimeUtc = DateTime.MinValue;
            _cachedDupMap.Clear();
        }
    }

    public BookWarningSnapshot Evaluate(string projectRoot, string bookDir, string slug, int mp3Count)
    {
        if (string.IsNullOrWhiteSpace(projectRoot) || string.IsNullOrWhiteSpace(bookDir) || string.IsNullOrWhiteSpace(slug))
            return new BookWarningSnapshot(false, false, 0, false);

        var viPath = Path.Combine(bookDir, "final", "vi.md");
        var metaPath = Path.Combine(bookDir, "metadata.json");
        var audioDir = Path.Combine(bookDir, "audiobook");
        var dupReportPath = Path.Combine(projectRoot, "working", "qa", "duplicate_passages.md");

        var viMtime = File.Exists(viPath) ? File.GetLastWriteTimeUtc(viPath) : DateTime.MinValue;
        var metaMtime = File.Exists(metaPath) ? File.GetLastWriteTimeUtc(metaPath) : DateTime.MinValue;
        var dupMtime = File.Exists(dupReportPath) ? File.GetLastWriteTimeUtc(dupReportPath) : DateTime.MinValue;

        DateTime maxMp3Mtime = DateTime.MinValue;
        if (mp3Count > 0 && Directory.Exists(audioDir))
        {
            foreach (var fi in new DirectoryInfo(audioDir).EnumerateFiles("ch*.mp3"))
            {
                if (fi.LastWriteTimeUtc > maxMp3Mtime)
                    maxMp3Mtime = fi.LastWriteTimeUtc;
            }
        }

        lock (_lock)
        {
            if (_cache.TryGetValue(bookDir, out var cached)
                && cached.ViMdMtimeUtc == viMtime
                && cached.MaxMp3MtimeUtc == maxMp3Mtime
                && cached.MetadataMtimeUtc == metaMtime
                && cached.DupReportMtimeUtc == dupMtime)
            {
                return cached.Snapshot;
            }
        }

        // 1. Văn bản mới hơn audio (chỉ cảnh báo nếu đã có cả vi.md và MP3)
        bool isTextNewer = viMtime != DateTime.MinValue
            && maxMp3Mtime != DateTime.MinValue
            && viMtime > maxMp3Mtime.AddSeconds(2);

        // 2. Metadata lệch (has_audio=false nhưng có MP3 thật)
        bool metaMismatch = false;
        if (mp3Count > 0 && File.Exists(metaPath))
        {
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(metaPath));
                if (doc.RootElement.TryGetProperty("has_audio", out var ha) && ha.ValueKind == JsonValueKind.False)
                    metaMismatch = true;
            }
            catch (Exception ex)
            {
                Debug.WriteLine($"[BookWarningService] Lỗi đọc metadata {metaPath}: {ex.Message}");
            }
        }

        // 3. Khối lặp theo duplicate_passages.md (cache toàn cục theo mtime report)
        Dictionary<string, DuplicateBookSummary> dupMap;
        lock (_lock)
        {
            if (dupMtime != _cachedDupReportMtimeUtc)
            {
                _cachedDupMap = dupMtime != DateTime.MinValue
                    ? QaReportService.ParseDuplicatePassagesMd(projectRoot)
                    : new Dictionary<string, DuplicateBookSummary>(StringComparer.OrdinalIgnoreCase);
                _cachedDupReportMtimeUtc = dupMtime;
            }
            dupMap = _cachedDupMap;
        }

        int dupCount = 0;
        if (dupMap.TryGetValue(slug, out var dupSum))
            dupCount = dupSum.BlockCount;

        var snapshot = new BookWarningSnapshot(
            IsTextNewerThanAudio: isTextNewer,
            HasDuplicatePassages: dupCount > 0,
            DuplicatePassageCount: dupCount,
            HasMetadataMismatch: metaMismatch);

        lock (_lock)
        {
            _cache[bookDir] = new CachedEntry(viMtime, maxMp3Mtime, metaMtime, dupMtime, snapshot);
        }

        return snapshot;
    }
}
