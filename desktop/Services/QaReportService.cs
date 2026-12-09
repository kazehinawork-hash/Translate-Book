using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace TranslateBook.Services;

public sealed class QaChapterReport
{
    public int Chapter { get; init; }
    public string ChapterCode => $"ch{Chapter:D2}";
    public string Title { get; init; } = "";
    public string Status { get; init; } = "";
    public string StatusDisplay => QaStatusMapper.ToVietnamese(Status);
    public string? MappedTo { get; init; }
    public bool SidecarUsed { get; init; }
    public double AvgCer { get; init; }
    public double WeightedCer { get; init; }
    public int ReadingChunks { get; init; }
    public int HeavyErrorChunks { get; init; }
    public int ConfirmedHeavyChunks { get; init; }
    public int LightErrorChunks { get; init; }
    public int ScanArtifactChunks { get; init; }
    public int AsrGapChunks { get; init; }
    public int AlignmentCollapseChunks { get; init; }
    public bool RegenRecommended { get; init; }
    public string RegenSeverity { get; init; } = "";
    public double? WorstTimestampSeconds { get; init; }
    public double WorstCer { get; init; }
    public string WorstReason { get; init; } = "";
    public string WorstExpected { get; init; } = "";
    public string Mp3Path { get; init; } = "";

    public string CerDisplay => $"{AvgCer * 100:0.00}%";
    public string ErrorsDisplay => $"{ConfirmedHeavyChunks}/{LightErrorChunks}";
    public string WorstTimestampDisplay => WorstTimestampSeconds.HasValue
        ? TimeSpan.FromSeconds(Math.Max(0, WorstTimestampSeconds.Value)).ToString(@"mm\:ss")
        : "-";
    public bool CanOpenMp3 => !string.IsNullOrEmpty(Mp3Path) && File.Exists(Mp3Path);
}

public sealed class QaBookSummary
{
    public string Slug { get; init; } = "";
    public string Title { get; init; } = "";
    public string BookDir { get; init; } = "";
    public string AudioDir { get; init; } = "";
    public bool HasAudioMetadata { get; init; }
    public int ScannedChapters { get; init; }
    public int TotalMp3 { get; init; }
    public double? RealReadingCer { get; init; }
    public int TextMismatchCount { get; init; }
    public int TextChangedCount { get; init; }
    public int AlignmentCollapseCount { get; init; }
    public int ScanArtifactCount { get; init; }
    public int HeavyErrorCount { get; init; }
    public int LightErrorCount { get; init; }
    public int AsrGapCount { get; init; }
    public int RegenRecommendedCount { get; init; }
    /// <summary>Có MP3 mới hơn báo cáo QA → số liệu có thể không còn đúng với audio hiện tại.</summary>
    public bool ReportOutdated { get; init; }
    public string FreshnessDisplay => ReportOutdated ? "⚠️ Cũ" : "✓ Mới";
    public List<QaChapterReport> Chapters { get; init; } = new();

    public string CerDisplay => RealReadingCer.HasValue ? $"{RealReadingCer.Value * 100:0.00}%" : "-";
    public string ScanProgressDisplay => TotalMp3 > 0 ? $"{ScannedChapters}/{TotalMp3}" : $"{ScannedChapters}";
    public string ErrorsDisplay => $"{HeavyErrorCount} / {LightErrorCount}";
}

public sealed class DuplicateBookSummary
{
    public string Slug { get; init; } = "";
    public string FilePath { get; init; } = "";
    public int BlockCount { get; init; }
    public int TotalChars { get; init; }
    public List<string> Chapters { get; } = new();
}

/// <summary>
/// Đọc dữ liệu QA audio (working/qa_audio/&lt;slug&gt;/chXX.json) và báo cáo kiểm lặp (working/qa/duplicate_passages.md).
/// Chỉ đọc dữ liệu, không thay đổi file sản phẩm.
/// </summary>
public static partial class QaReportService
{
    [GeneratedRegex(@"^\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|")]
    private static partial Regex DuplicateOverviewRowRegex();

    [GeneratedRegex(@"^##\s+`([^`]+)`")]
    private static partial Regex DuplicateBookHeaderRegex();

    [GeneratedRegex(@"^\-\s+\*\*Lần\s+\d+\*\*:\s+chương\s+`([^`]+)`")]
    private static partial Regex DuplicateChapterLineRegex();

    public static List<QaBookSummary> LoadAllBooksQa(string projectRoot)
    {
        var results = new List<QaBookSummary>();
        if (string.IsNullOrWhiteSpace(projectRoot)) return results;

        var qaRoot = Path.Combine(projectRoot, "working", "qa_audio");
        if (!Directory.Exists(qaRoot)) return results;

        // Ánh xạ slug -> thông tin thư mục output/books
        var bookMetaBySlug = IndexOutputBooks(projectRoot);

        foreach (var slugDir in Directory.GetDirectories(qaRoot).OrderBy(d => d, StringComparer.OrdinalIgnoreCase))
        {
            var slug = Path.GetFileName(slugDir);
            if (string.IsNullOrWhiteSpace(slug) || slug.StartsWith("_")) continue;

            var chapterFiles = Directory.GetFiles(slugDir, "ch*.json").OrderBy(x => x, StringComparer.OrdinalIgnoreCase).ToArray();
            if (chapterFiles.Length == 0) continue;

            bookMetaBySlug.TryGetValue(slug, out var metaInfo);
            var audioDir = metaInfo.AudioDir ?? "";
            var totalMp3 = metaInfo.Mp3Count;
            if (totalMp3 == 0 && !string.IsNullOrEmpty(audioDir) && Directory.Exists(audioDir))
                totalMp3 = Directory.GetFiles(audioDir, "ch*.mp3").Length;

            var chapters = new List<QaChapterReport>();
            foreach (var cf in chapterFiles)
            {
                var chap = ParseChapterJson(cf, audioDir);
                if (chap != null)
                    chapters.Add(chap);
            }

            if (chapters.Count == 0) continue;

            int mismatchCount = chapters.Count(c => string.Equals(c.Status, "text_mismatch", StringComparison.OrdinalIgnoreCase));
            int changedCount = chapters.Count(c => string.Equals(c.Status, "text_changed", StringComparison.OrdinalIgnoreCase));

            // Chỉ tính lỗi, collapse & CER trên các chương không phải text_mismatch (khớp _all_books.md)
            var nonMismatch = chapters.Where(c => !string.Equals(c.Status, "text_mismatch", StringComparison.OrdinalIgnoreCase)).ToList();
            int collapseCount = nonMismatch.Sum(c => c.AlignmentCollapseChunks);
            int artifactCount = nonMismatch.Sum(c => c.ScanArtifactChunks);
            int asrGapCount = nonMismatch.Sum(c => c.AsrGapChunks);
            int heavyCount = nonMismatch.Sum(c => c.ConfirmedHeavyChunks);
            int lightCount = nonMismatch.Sum(c => c.LightErrorChunks);
            int regenCount = nonMismatch.Count(c => c.RegenRecommended);

            var validCerChapters = chapters
                .Where(c => !string.Equals(c.Status, "text_mismatch", StringComparison.OrdinalIgnoreCase)
                         && !string.Equals(c.Status, "text_changed", StringComparison.OrdinalIgnoreCase))
                .ToList();
            double? realCer = null;
            if (validCerChapters.Count > 0)
            {
                int totalReading = validCerChapters.Sum(c => Math.Max(0, c.ReadingChunks));
                realCer = totalReading > 0
                    ? validCerChapters.Sum(c => c.AvgCer * Math.Max(0, c.ReadingChunks)) / totalReading
                    : validCerChapters.Average(c => c.AvgCer);
            }

            bool outdated = false;
            try
            {
                if (!string.IsNullOrEmpty(audioDir) && Directory.Exists(audioDir))
                {
                    var newestReport = chapterFiles.Max(f => File.GetLastWriteTimeUtc(f));
                    var newestMp3 = Directory.GetFiles(audioDir, "ch*.mp3")
                        .Select(f => File.GetLastWriteTimeUtc(f))
                        .DefaultIfEmpty(DateTime.MinValue).Max();
                    outdated = newestMp3 > newestReport;
                }
            }
            catch { /* không xác định được thì coi như mới */ }

            results.Add(new QaBookSummary
            {
                ReportOutdated = outdated,
                Slug = slug,
                Title = !string.IsNullOrWhiteSpace(metaInfo.Title) ? metaInfo.Title! : slug,
                BookDir = metaInfo.BookDir ?? "",
                AudioDir = audioDir,
                HasAudioMetadata = metaInfo.HasAudioMetadata,
                ScannedChapters = chapters.Count,
                TotalMp3 = totalMp3 > 0 ? totalMp3 : chapters.Count,
                RealReadingCer = realCer,
                TextMismatchCount = mismatchCount,
                TextChangedCount = changedCount,
                AlignmentCollapseCount = collapseCount,
                ScanArtifactCount = artifactCount,
                HeavyErrorCount = heavyCount,
                LightErrorCount = lightCount,
                AsrGapCount = asrGapCount,
                RegenRecommendedCount = regenCount,
                Chapters = chapters
            });
        }

        return results;
    }

    private static Dictionary<string, (string? Title, string? BookDir, string? AudioDir, bool HasAudioMetadata, int Mp3Count)>
        IndexOutputBooks(string projectRoot)
    {
        var map = new Dictionary<string, (string?, string?, string?, bool, int)>(StringComparer.OrdinalIgnoreCase);
        var booksDir = Path.Combine(projectRoot, "output", "books");
        if (!Directory.Exists(booksDir)) return map;

        foreach (var dir in Directory.GetDirectories(booksDir))
        {
            var title = Path.GetFileName(dir);
            var slug = title;
            bool hasAudioMeta = false;
            var metaPath = Path.Combine(dir, "metadata.json");
            if (File.Exists(metaPath))
            {
                try
                {
                    using var doc = JsonDocument.Parse(File.ReadAllText(metaPath));
                    if (doc.RootElement.TryGetProperty("slug", out var sp) && !string.IsNullOrWhiteSpace(sp.GetString()))
                        slug = sp.GetString()!.Trim();
                    if (doc.RootElement.TryGetProperty("title", out var tp) && !string.IsNullOrWhiteSpace(tp.GetString()))
                        title = tp.GetString()!.Trim();
                    if (doc.RootElement.TryGetProperty("has_audio", out var ha) && ha.ValueKind == JsonValueKind.True)
                        hasAudioMeta = true;
                }
                catch (Exception ex)
                {
                    Debug.WriteLine($"[QaReportService.IndexOutputBooks] {metaPath}: {ex.Message}");
                }
            }

            var audioDir = Path.Combine(dir, "audiobook");
            var mp3Count = Directory.Exists(audioDir) ? Directory.GetFiles(audioDir, "ch*.mp3").Length : 0;
            map[slug] = (title, dir, audioDir, hasAudioMeta, mp3Count);
        }
        return map;
    }

    private static QaChapterReport? ParseChapterJson(string path, string audioDir)
    {
        try
        {
            using var fs = File.OpenRead(path);
            using var doc = JsonDocument.Parse(fs);
            var root = doc.RootElement;

            int chapter = root.TryGetProperty("chapter", out var cp) ? cp.GetInt32() : 0;
            if (chapter <= 0)
            {
                var stem = Path.GetFileNameWithoutExtension(path);
                if (stem.StartsWith("ch", StringComparison.OrdinalIgnoreCase))
                    int.TryParse(stem[2..], out chapter);
            }

            string title = root.TryGetProperty("title", out var tp) ? tp.GetString() ?? "" : "";
            string status = root.TryGetProperty("status", out var sp) ? sp.GetString() ?? "" : "";
            string? mappedTo = root.TryGetProperty("mapped_to", out var mp) && mp.ValueKind == JsonValueKind.String
                ? mp.GetString() : null;
            bool sidecarUsed = root.TryGetProperty("sidecar_used", out var sc) && sc.ValueKind == JsonValueKind.True;
            double avgCer = root.TryGetProperty("avg_cer", out var ac) && ac.ValueKind == JsonValueKind.Number ? ac.GetDouble() : 0;
            double weightedCer = root.TryGetProperty("weighted_cer", out var wc) && wc.ValueKind == JsonValueKind.Number ? wc.GetDouble() : 0;
            int readingChunks = root.TryGetProperty("reading_chunks", out var rcc) ? rcc.GetInt32() : 0;
            int heavy = root.TryGetProperty("heavy_error_chunks", out var hc) ? hc.GetInt32() : 0;
            int confirmedHeavy = root.TryGetProperty("confirmed_heavy_chunks", out var chc) ? chc.GetInt32() : heavy;
            int light = root.TryGetProperty("light_error_chunks", out var lc) ? lc.GetInt32() : 0;
            int artifact = root.TryGetProperty("scan_artifact_chunks", out var sac) ? sac.GetInt32() : 0;
            int asrGap = root.TryGetProperty("asr_gap_chunks", out var agc) ? agc.GetInt32() : 0;
            int collapse = root.TryGetProperty("alignment_collapse_chunks", out var acc) ? acc.GetInt32() : 0;
            bool regen = root.TryGetProperty("regen_recommended", out var rr) && rr.ValueKind == JsonValueKind.True;
            string severity = root.TryGetProperty("regen_severity", out var rs) ? rs.GetString() ?? "" : "";

            double? worstTs = null;
            double worstCer = -1;
            string worstReason = "";
            string worstExpected = "";

            if (root.TryGetProperty("chunks", out var chunks) && chunks.ValueKind == JsonValueKind.Array)
            {
                foreach (var c in chunks.EnumerateArray())
                {
                    bool suspect = c.TryGetProperty("suspect", out var sup) && sup.ValueKind == JsonValueKind.True;
                    string errType = c.TryGetProperty("error_type", out var et) ? et.GetString() ?? "" : "";
                    if (string.Equals(errType, "scan_artifact", StringComparison.OrdinalIgnoreCase)
                        || string.Equals(errType, "asr_gap", StringComparison.OrdinalIgnoreCase))
                        continue;

                    double cCer = c.TryGetProperty("cer", out var ccer) && ccer.ValueKind == JsonValueKind.Number ? ccer.GetDouble() : 0;
                    if (suspect || cCer > worstCer)
                    {
                        if (suspect && worstCer < 0 || (suspect && cCer > worstCer) || (!suspect && worstCer < 0 && cCer > 0))
                        {
                            worstCer = cCer;
                            if (c.TryGetProperty("start_s", out var st) && st.ValueKind == JsonValueKind.Number)
                                worstTs = st.GetDouble();
                            worstReason = c.TryGetProperty("reason", out var rsn) ? rsn.GetString() ?? errType : errType;
                            worstExpected = c.TryGetProperty("text", out var txt) ? txt.GetString() ?? "" : "";
                            if (worstExpected.Length > 90) worstExpected = worstExpected[..90] + "…";
                        }
                    }
                }
            }

            var mp3Path = !string.IsNullOrEmpty(audioDir)
                ? Path.Combine(audioDir, $"ch{chapter:D2}.mp3")
                : "";

            return new QaChapterReport
            {
                Chapter = chapter,
                Title = title,
                Status = status,
                MappedTo = mappedTo,
                SidecarUsed = sidecarUsed,
                AvgCer = avgCer,
                WeightedCer = weightedCer,
                ReadingChunks = readingChunks,
                HeavyErrorChunks = heavy,
                ConfirmedHeavyChunks = confirmedHeavy,
                LightErrorChunks = light,
                ScanArtifactChunks = artifact,
                AsrGapChunks = asrGap,
                AlignmentCollapseChunks = collapse,
                RegenRecommended = regen,
                RegenSeverity = severity,
                WorstTimestampSeconds = worstTs,
                WorstCer = worstCer < 0 ? 0 : worstCer,
                WorstReason = worstReason,
                WorstExpected = worstExpected,
                Mp3Path = mp3Path
            };
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[QaReportService.ParseChapterJson] {path}: {ex.Message}");
            return null;
        }
    }

    public static Dictionary<string, DuplicateBookSummary> ParseDuplicatePassagesMd(string projectRoot)
    {
        var map = new Dictionary<string, DuplicateBookSummary>(StringComparer.OrdinalIgnoreCase);
        if (string.IsNullOrWhiteSpace(projectRoot)) return map;

        var reportPath = Path.Combine(projectRoot, "working", "qa", "duplicate_passages.md");
        if (!File.Exists(reportPath)) return map;

        try
        {
            string? currentSlug = null;
            foreach (var rawLine in File.ReadLines(reportPath))
            {
                var line = rawLine.Trim();
                var rowMatch = DuplicateOverviewRowRegex().Match(line);
                if (rowMatch.Success)
                {
                    var slug = rowMatch.Groups[1].Value.Trim();
                    var file = rowMatch.Groups[2].Value.Trim();
                    int blocks = int.TryParse(rowMatch.Groups[3].Value, out var b) ? b : 0;
                    int chars = int.TryParse(rowMatch.Groups[4].Value, out var ch) ? ch : 0;

                    if (map.TryGetValue(slug, out var existing))
                    {
                        // Nếu cả vi.md và tamngu.md đều có dòng trong bảng, giữ bản có số khối lớn hơn (tránh cộng đôi)
                        if (blocks > existing.BlockCount)
                        {
                            map[slug] = new DuplicateBookSummary
                            {
                                Slug = slug,
                                FilePath = file,
                                BlockCount = blocks,
                                TotalChars = chars
                            };
                        }
                    }
                    else
                    {
                        map[slug] = new DuplicateBookSummary
                        {
                            Slug = slug,
                            FilePath = file,
                            BlockCount = blocks,
                            TotalChars = chars
                        };
                    }
                    continue;
                }

                var headerMatch = DuplicateBookHeaderRegex().Match(line);
                if (headerMatch.Success)
                {
                    currentSlug = headerMatch.Groups[1].Value.Trim();
                    continue;
                }

                if (!string.IsNullOrEmpty(currentSlug))
                {
                    var chMatch = DuplicateChapterLineRegex().Match(line);
                    if (chMatch.Success && map.TryGetValue(currentSlug, out var sum))
                    {
                        var chapName = chMatch.Groups[1].Value.Trim();
                        if (!sum.Chapters.Contains(chapName))
                            sum.Chapters.Add(chapName);
                    }
                }
            }
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[QaReportService.ParseDuplicatePassagesMd] {ex.Message}");
        }

        return map;
    }
}
