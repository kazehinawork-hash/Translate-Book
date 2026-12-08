using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json;

namespace TranslateBook.Services;

/// <summary>
/// Bộ đếm tiến độ chunk dịch với cache cấp từng file (mtime + size).
/// Giải quyết lỗi Directory.LastWriteTimeUtc không đổi trên NTFS khi ghi đè file skeleton có sẵn,
/// đồng thời tránh parse lại JSON cho những file không thay đổi.
/// </summary>
public sealed class BookProgressScanner
{
    private sealed record CachedChunkState(DateTime LastWriteUtc, long Length, bool IsTranslated);

    private readonly object _lock = new();
    private readonly Dictionary<string, Dictionary<string, CachedChunkState>> _bookFileCache =
        new(StringComparer.OrdinalIgnoreCase);

    /// <summary>Số lần đã parse JSON thực tế trong lần gọi CountTranslatedChunks gần nhất (phục vụ kiểm thử/đo hiệu năng).</summary>
    public int LastParsedFileCount { get; private set; }

    public void Clear()
    {
        lock (_lock)
        {
            _bookFileCache.Clear();
        }
    }

    public void InvalidateBook(string slug)
    {
        if (string.IsNullOrWhiteSpace(slug)) return;
        lock (_lock)
        {
            _bookFileCache.Remove(slug);
        }
    }

    public int CountTranslatedChunks(string slug, string progressDir)
    {
        if (string.IsNullOrWhiteSpace(slug) || string.IsNullOrWhiteSpace(progressDir) || !Directory.Exists(progressDir))
        {
            InvalidateBook(slug);
            LastParsedFileCount = 0;
            return 0;
        }

        Dictionary<string, CachedChunkState> prevBookCache;
        lock (_lock)
        {
            if (!_bookFileCache.TryGetValue(slug, out prevBookCache!))
                prevBookCache = new Dictionary<string, CachedChunkState>(StringComparer.OrdinalIgnoreCase);
            else
                prevBookCache = new Dictionary<string, CachedChunkState>(prevBookCache, StringComparer.OrdinalIgnoreCase);
        }

        var nextBookCache = new Dictionary<string, CachedChunkState>(StringComparer.OrdinalIgnoreCase);
        int translated = 0;
        int parsedCount = 0;

        var dirInfo = new DirectoryInfo(progressDir);
        foreach (var fi in dirInfo.EnumerateFiles("chunk_*.json"))
        {
            var fullPath = fi.FullName;
            var mtime = fi.LastWriteTimeUtc;
            var len = fi.Length;

            bool isTranslated;
            if (prevBookCache.TryGetValue(fullPath, out var cached)
                && cached.LastWriteUtc == mtime
                && cached.Length == len)
            {
                isTranslated = cached.IsTranslated;
            }
            else
            {
                parsedCount++;
                isTranslated = ParseIsTranslated(fullPath);
            }

            nextBookCache[fullPath] = new CachedChunkState(mtime, len, isTranslated);
            if (isTranslated)
                translated++;
        }

        lock (_lock)
        {
            _bookFileCache[slug] = nextBookCache;
        }

        LastParsedFileCount = parsedCount;
        return translated;
    }

    private static bool ParseIsTranslated(string filePath)
    {
        try
        {
            using var fs = File.OpenRead(filePath);
            using var doc = JsonDocument.Parse(fs);
            return doc.RootElement.TryGetProperty("translated_text", out var t)
                && t.ValueKind == JsonValueKind.String
                && !string.IsNullOrWhiteSpace(t.GetString());
        }
        catch
        {
            return false;
        }
    }
}
