using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace TranslateBook.Services;

public sealed class AudioTrackInfo
{
    public int Index { get; set; }
    public string FilePath { get; set; } = "";
    public int? ChapterNumber { get; set; }
    public string SidecarTitle { get; set; } = "";
}

public sealed class AudioPlaybackBookmark
{
    public int TrackIndex { get; set; }
    public double PositionSeconds { get; set; }
    public double SpeedRatio { get; set; } = 1.0;
    public DateTime UpdatedAtUtc { get; set; }
}

/// <summary>
/// Hỗ trợ tìm danh sách MP3 theo sách, ghép chương ↔ track (ưu tiên sidecar & số file chXX.mp3)
/// và lưu/khôi phục vị trí nghe lần cuối theo sách.
/// </summary>
public static partial class ReaderAudioHelper
{
    [GeneratedRegex(@"ch(\d+)", RegexOptions.IgnoreCase)]
    private static partial Regex ChapterFileRegex();

    [GeneratedRegex(@"(?:chương|chapter|ch\.?)\s*(\d+)", RegexOptions.IgnoreCase)]
    private static partial Regex ChapterKeywordRegex();

    [GeneratedRegex(@"^\s*(\d+)[\.\:\-\s]")]
    private static partial Regex LeadingNumberRegex();

    [GeneratedRegex(@"[^\p{L}\p{N}]+")]
    private static partial Regex NonAlphaNumRegex();

    // Khớp chính xác với detect_chapters() trong scripts/audiobook/audiobook_long.py
    [GeneratedRegex(@"^#\s*(?:[（(](\d+)[）)]|(\d+)[.:：]\s+|Chapter\s+(\d+)[.:：]?\s*|Ch(?:ương|ƯƠNG)\s+(\d+)[.:：]?\s*|Quy(?:ển|YỂN)\s+(\d+)[.:：]?\s*|Ph(?:ần|ẦN)\s+(\d+)[.:：]?\s*|(\d+)\s+)")]
    private static partial Regex ScriptChapterRe();

    [GeneratedRegex(@"^#{1,2}\s+(.*)$")]
    private static partial Regex ScriptFallbackHeadingRe();

    [GeneratedRegex(@"^[0-9()（）]")]
    private static partial Regex LeadingDigitOrParenRe();

    [GeneratedRegex(@"^\[\d+\]\s+")]
    private static partial Regex EpubItemMarkerRe();

    /// <summary>
    /// Đếm tổng số chương audio kỳ vọng từ nội dung final/vi.md theo đúng thuật toán
    /// detect_chapters() trong scripts/audiobook/audiobook_long.py.
    /// </summary>
    public static int CountExpectedAudioChapters(string? markdownContent)
    {
        if (string.IsNullOrWhiteSpace(markdownContent)) return 0;

        var lines = markdownContent.Split(new[] { "\r\n", "\n" }, StringSplitOptions.None);
        int count = 0;

        foreach (var rawLine in lines)
        {
            var line = rawLine.TrimEnd();
            if (ScriptChapterRe().IsMatch(line))
                count++;
        }

        if (count > 0)
            return count;

        // Fallback giống hệt audiobook_long.py: duyệt heading # / ## và bỏ TOC/số hiệu đầu dòng/item markers
        foreach (var rawLine in lines)
        {
            var line = rawLine.TrimEnd();
            var m = ScriptFallbackHeadingRe().Match(line);
            if (!m.Success) continue;

            var title = m.Groups[1].Value.Trim();
            if (string.IsNullOrEmpty(title)) continue;
            if (LeadingDigitOrParenRe().IsMatch(title)) continue;
            if (title.Contains("CONTENTS", StringComparison.OrdinalIgnoreCase)
                || title.Contains("Mục Lục", StringComparison.Ordinal)
                || title.Contains("目录", StringComparison.Ordinal))
                continue;
            if (EpubItemMarkerRe().IsMatch(title)) continue;

            count++;
        }

        return count;
    }

    /// <summary>
    /// Xác định thư mục gốc của sách từ đường dẫn .epub (ở gốc thư mục sách)
    /// hoặc .md (thường nằm trong final/vi.md hoặc final/tamngu.md).
    /// </summary>
    public static string ResolveBookRootFolder(string? fileOrFolderPath)
    {
        if (string.IsNullOrWhiteSpace(fileOrFolderPath)) return "";

        if (Directory.Exists(fileOrFolderPath))
        {
            var dirName = Path.GetFileName(fileOrFolderPath.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar));
            if (string.Equals(dirName, "final", StringComparison.OrdinalIgnoreCase)
                || string.Equals(dirName, "audiobook", StringComparison.OrdinalIgnoreCase))
            {
                return Directory.GetParent(fileOrFolderPath)?.FullName ?? fileOrFolderPath;
            }
            return fileOrFolderPath;
        }

        var parent = Path.GetDirectoryName(fileOrFolderPath) ?? "";
        if (string.IsNullOrEmpty(parent)) return "";

        var parentName = Path.GetFileName(parent);
        if (string.Equals(parentName, "final", StringComparison.OrdinalIgnoreCase)
            || string.Equals(parentName, "audiobook", StringComparison.OrdinalIgnoreCase))
        {
            return Directory.GetParent(parent)?.FullName ?? parent;
        }
        return parent;
    }

    /// <summary>
    /// Tạo khóa định danh ổn định theo cuốn sách để lưu bookmark phát audio
    /// (dùng chung cho cả EPUB Reader và MD Reader).
    /// </summary>
    public static string BuildBookAudioKey(string? slug, string? fileOrFolderPath)
    {
        if (!string.IsNullOrWhiteSpace(slug))
            return slug.Trim();

        var root = ResolveBookRootFolder(fileOrFolderPath);
        if (!string.IsNullOrWhiteSpace(root))
        {
            var metaPath = Path.Combine(root, "metadata.json");
            if (File.Exists(metaPath))
            {
                try
                {
                    using var doc = JsonDocument.Parse(File.ReadAllText(metaPath));
                    if (doc.RootElement.TryGetProperty("slug", out var slugProp)
                        && slugProp.ValueKind == JsonValueKind.String)
                    {
                        var metaSlug = slugProp.GetString()?.Trim();
                        if (!string.IsNullOrWhiteSpace(metaSlug))
                            return metaSlug;
                    }
                }
                catch { }
            }

            var folderName = Path.GetFileName(root.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar));
            if (!string.IsNullOrWhiteSpace(folderName))
                return folderName;
        }

        return fileOrFolderPath?.Trim() ?? "";
    }

    /// <summary>
    /// Chọn track khởi tạo khi mở trình đọc: nếu chưa có bookmark (hoặc bookmark không hợp lệ)
    /// luôn bắt đầu tại Phần 1 (TrackIndex = 0) từ giây 0, tốc độ 1.0x.
    /// </summary>
    public static (int TrackIndex, double PositionSeconds, double SpeedRatio) SelectInitialTrack(
        int trackCount,
        AudioPlaybackBookmark? bookmark)
    {
        if (trackCount <= 0 || bookmark == null)
            return (0, 0, 1.0);

        double speed = bookmark.SpeedRatio >= 0.5 && bookmark.SpeedRatio <= 2.5
            ? bookmark.SpeedRatio
            : 1.0;

        if (bookmark.TrackIndex >= 0 && bookmark.TrackIndex < trackCount)
        {
            double pos = bookmark.PositionSeconds > 1.0 ? bookmark.PositionSeconds : 0;
            return (bookmark.TrackIndex, pos, speed);
        }

        return (0, 0, speed);
    }

    public static List<AudioTrackInfo> LoadTracksForBook(string? fileOrFolderPath)
    {
        var root = ResolveBookRootFolder(fileOrFolderPath);
        if (string.IsNullOrWhiteSpace(root)) return new List<AudioTrackInfo>();

        var audioDir = Path.Combine(root, "audiobook");
        if (!Directory.Exists(audioDir)) return new List<AudioTrackInfo>();

        var files = Directory.GetFiles(audioDir, "*.mp3")
            .OrderBy(f => Path.GetFileName(f), StringComparer.OrdinalIgnoreCase)
            .ToList();

        var tracks = new List<AudioTrackInfo>(files.Count);
        for (int i = 0; i < files.Count; i++)
        {
            var mp3Path = files[i];
            var baseName = Path.GetFileNameWithoutExtension(mp3Path);
            int? chNum = null;
            var m = ChapterFileRegex().Match(baseName);
            if (!m.Success)
                m = Regex.Match(baseName, @"(\d+)");
            if (m.Success && int.TryParse(m.Groups[1].Value, out int n))
                chNum = n;

            string sidecarTitle = TryReadSidecarTitle(Path.Combine(audioDir, $"{baseName}.chunks.json"));
            tracks.Add(new AudioTrackInfo
            {
                Index = i,
                FilePath = mp3Path,
                ChapterNumber = chNum,
                SidecarTitle = sidecarTitle
            });
        }
        return tracks;
    }

    private static string TryReadSidecarTitle(string sidecarPath)
    {
        if (!File.Exists(sidecarPath)) return "";
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(sidecarPath));
            if (doc.RootElement.TryGetProperty("chapter_title", out var t) && t.ValueKind == JsonValueKind.String)
                return t.GetString()?.Trim() ?? "";
        }
        catch { }
        return "";
    }

    /// <summary>
    /// Ghép tiêu đề/thứ tự chương trong mục lục sang track index trong danh sách audio:
    /// 1. Ưu tiên khớp chính xác/gần đúng với chapter_title trong sidecar chXX.chunks.json.
    /// 2. Khớp số chương qua regex "Chương N" / "Chapter N" / số đứng đầu tiêu đề.
    /// 3. Fallback theo vị trí chỉ mục chương (tocIndexHint) nếu nằm trong phạm vi track.
    /// </summary>
    public static int MatchTrackIndex(string? chapterTitle, int? tocIndexHint, IReadOnlyList<AudioTrackInfo> tracks)
    {
        if (tracks == null || tracks.Count == 0) return -1;

        var normalizedTitle = NormalizeTitle(chapterTitle);
        if (!string.IsNullOrEmpty(normalizedTitle))
        {
            // 1. Khớp sidecar chapter_title chính xác trước
            for (int i = 0; i < tracks.Count; i++)
            {
                var sidecarNorm = NormalizeTitle(tracks[i].SidecarTitle);
                if (!string.IsNullOrEmpty(sidecarNorm) && sidecarNorm == normalizedTitle)
                    return i;
            }

            // 1b. Khớp sidecar chứa nhau (với tiêu đề đủ dài >= 6 ký tự chữ số)
            if (normalizedTitle.Length >= 6)
            {
                for (int i = 0; i < tracks.Count; i++)
                {
                    var sidecarNorm = NormalizeTitle(tracks[i].SidecarTitle);
                    if (sidecarNorm.Length >= 6 &&
                        (sidecarNorm.Contains(normalizedTitle, StringComparison.Ordinal) ||
                         normalizedTitle.Contains(sidecarNorm, StringComparison.Ordinal)))
                    {
                        return i;
                    }
                }
            }

            // 2. Khớp số chương ("Chương N" / "Chapter N" / số đầu tiêu đề) với ChapterNumber của file chXX.mp3
            int? parsedNum = ExtractChapterNumber(chapterTitle);
            if (parsedNum.HasValue)
            {
                for (int i = 0; i < tracks.Count; i++)
                {
                    if (tracks[i].ChapterNumber == parsedNum.Value)
                        return i;
                }
                int byZeroBased = parsedNum.Value - 1;
                if (byZeroBased >= 0 && byZeroBased < tracks.Count)
                    return byZeroBased;
            }
        }

        // 3. Fallback theo chỉ số chương trong mục lục (chỉ khi số track tương xứng hoặc index hợp lệ)
        if (tocIndexHint.HasValue && tocIndexHint.Value >= 0 && tocIndexHint.Value < tracks.Count)
            return tocIndexHint.Value;

        return -1;
    }

    /// <summary>Tìm chỉ mục chương mục lục phù hợp với track đang phát (để tự đồng bộ ngược khi hết bài).</summary>
    public static int MatchTocIndexForTrack(AudioTrackInfo track, IReadOnlyList<string> tocTitles)
    {
        if (track == null || tocTitles == null || tocTitles.Count == 0) return -1;

        var sidecarNorm = NormalizeTitle(track.SidecarTitle);
        if (!string.IsNullOrEmpty(sidecarNorm))
        {
            for (int i = 0; i < tocTitles.Count; i++)
            {
                var tNorm = NormalizeTitle(tocTitles[i]);
                if (!string.IsNullOrEmpty(tNorm) && (tNorm == sidecarNorm ||
                    (tNorm.Length >= 6 && sidecarNorm.Length >= 6 &&
                     (tNorm.Contains(sidecarNorm, StringComparison.Ordinal) || sidecarNorm.Contains(tNorm, StringComparison.Ordinal)))))
                {
                    return i;
                }
            }
        }

        if (track.ChapterNumber.HasValue)
        {
            for (int i = 0; i < tocTitles.Count; i++)
            {
                if (ExtractChapterNumber(tocTitles[i]) == track.ChapterNumber.Value)
                    return i;
            }
        }

        return track.Index >= 0 && track.Index < tocTitles.Count ? track.Index : -1;
    }

    public static int? ExtractChapterNumber(string? title)
    {
        if (string.IsNullOrWhiteSpace(title)) return null;
        var m = ChapterKeywordRegex().Match(title);
        if (m.Success && int.TryParse(m.Groups[1].Value, out int n))
            return n;
        var lead = LeadingNumberRegex().Match(title);
        if (lead.Success && int.TryParse(lead.Groups[1].Value, out int ln))
            return ln;
        return null;
    }

    private static string NormalizeTitle(string? title)
    {
        if (string.IsNullOrWhiteSpace(title)) return "";
        return NonAlphaNumRegex().Replace(title.Trim().ToLowerInvariant(), "");
    }

    public static string FormatDuration(double seconds)
    {
        if (double.IsNaN(seconds) || double.IsInfinity(seconds) || seconds < 0)
            seconds = 0;
        var ts = TimeSpan.FromSeconds(seconds);
        return ts.TotalHours >= 1
            ? ts.ToString(@"hh\:mm\:ss")
            : ts.ToString(@"mm\:ss");
    }

    public static string ResolveTrackDisplayTitle(AudioTrackInfo? track, IReadOnlyList<string>? tocTitles)
    {
        if (track == null) return "";
        string display = track.SidecarTitle;
        if (string.IsNullOrWhiteSpace(display) && tocTitles != null && tocTitles.Count > 0)
        {
            int tocIdx = MatchTocIndexForTrack(track, tocTitles);
            if (tocIdx >= 0 && tocIdx < tocTitles.Count)
                display = tocTitles[tocIdx];
        }
        if (string.IsNullOrWhiteSpace(display))
        {
            display = track.ChapterNumber.HasValue
                ? $"Chương {track.ChapterNumber.Value}"
                : Path.GetFileNameWithoutExtension(track.FilePath);
        }
        return display;
    }

    public static string FormatTrackCounter(AudioTrackInfo? track, int totalTracks)
    {
        if (track == null || totalTracks <= 0) return "";
        return $"Phần {track.Index + 1}/{totalTracks} ({Path.GetFileName(track.FilePath)})";
    }
}

public static class AudioBookmarkService
{
    private static readonly JsonSerializerOptions JsonOpts = new() { WriteIndented = true };

    public static string GetDefaultFilePath()
    {
        var dir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "TranslateBook");
        Directory.CreateDirectory(dir);
        return Path.Combine(dir, "audio_bookmarks.json");
    }

    public static AudioPlaybackBookmark? LoadBookmark(string bookKey, string? filePath = null)
    {
        if (string.IsNullOrWhiteSpace(bookKey)) return null;
        var path = string.IsNullOrWhiteSpace(filePath) ? GetDefaultFilePath() : filePath;
        if (!File.Exists(path)) return null;

        try
        {
            var dict = JsonSerializer.Deserialize<Dictionary<string, AudioPlaybackBookmark>>(File.ReadAllText(path));
            if (dict != null && dict.TryGetValue(bookKey, out var bm))
                return bm;
        }
        catch { }
        return null;
    }

    public static void SaveBookmark(string bookKey, AudioPlaybackBookmark bookmark, string? filePath = null)
    {
        if (string.IsNullOrWhiteSpace(bookKey) || bookmark == null) return;
        var path = string.IsNullOrWhiteSpace(filePath) ? GetDefaultFilePath() : filePath;
        var dir = Path.GetDirectoryName(path);
        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);

        try
        {
            Dictionary<string, AudioPlaybackBookmark> dict = new(StringComparer.OrdinalIgnoreCase);
            if (File.Exists(path))
            {
                dict = JsonSerializer.Deserialize<Dictionary<string, AudioPlaybackBookmark>>(File.ReadAllText(path))
                    ?? new(StringComparer.OrdinalIgnoreCase);
            }
            bookmark.UpdatedAtUtc = DateTime.UtcNow;
            dict[bookKey] = bookmark;

            var tmp = path + ".tmp." + Guid.NewGuid().ToString("N");
            File.WriteAllText(tmp, JsonSerializer.Serialize(dict, JsonOpts));
            File.Move(tmp, path, overwrite: true);
        }
        catch { }
    }
}
