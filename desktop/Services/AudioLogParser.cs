using System;
using System.Globalization;
using System.Text.RegularExpressions;

namespace TranslateBook.Services;

/// <summary>
/// Kết quả phân tích một dòng log stdout từ audiobook_long.py.
/// </summary>
public sealed record AudioLogParseResult(
    int? ChapterNumber = null,
    string? ChapterTitle = null,
    int? ChaptersDone = null,
    int? ChaptersTotal = null,
    int? ChunkCurrent = null,
    int? ChunkTotal = null,
    double? ChunkPercent = null,
    bool IsBatch = false,
    bool IsAsrSuspect = false,
    string? Rtf = null);

/// <summary>
/// Bộ phân tích dòng log tiến độ tạo audiobook (thuần, không phụ thuộc UI).
/// Hỗ trợ mọi định dạng output thực tế của VieNeu-TTS / audiobook_long.py.
/// </summary>
public static partial class AudioLogParser
{
    // Ví dụ: "📑 Found 34 chapters"
    [GeneratedRegex(@"^[^\w\[]*Found\s+(\d+)\s+chapters?\b", RegexOptions.IgnoreCase)]
    private static partial Regex FoundChaptersRegex();

    // Ví dụ: "📑 Chapter 05: <tiêu đề>"
    [GeneratedRegex(@"^[^\w\[]*Chapter\s+(\d+)\s*:\s*(.+)$", RegexOptions.IgnoreCase)]
    private static partial Regex ChapterHeadingRegex();

    // Ví dụ cũ: "[Chương 5/34]" hoặc "Chapter 5/34" hoặc "Chương 5/34"
    [GeneratedRegex(@"^[^\w\[]*(?:\[?Chương|Chapter)\s*(\d+)\s*/\s*(\d+)\]?", RegexOptions.IgnoreCase)]
    private static partial Regex LegacyChapterProgressRegex();

    // Ví dụ: "Chapters: 7/34"
    [GeneratedRegex(@"^[^\w\[]*Chapters\s*:\s*(\d+)\s*/\s*(\d+)", RegexOptions.IgnoreCase)]
    private static partial Regex ChaptersSummaryRegex();

    // Ví dụ: "[ 12/ 40]  30.0% | 5.2s | ..." hoặc "[ 12/ 40] ⏭  dùng lại cache"
    [GeneratedRegex(@"^\[\s*(\d+)\s*/\s*(\d+)\s*\](?:\s+([0-9]+(?:\.[0-9]+)?)\s*%)?", RegexOptions.IgnoreCase)]
    private static partial Regex SequentialChunkRegex();

    // Ví dụ: "[batch  12/ 40] 3.1s | ..."
    [GeneratedRegex(@"^\[batch\s+(\d+)\s*/\s*(\d+)\s*\]", RegexOptions.IgnoreCase)]
    private static partial Regex BatchChunkRegex();

    // Ví dụ: "🔎 [ASR] chunk 12/40 nghi vấn (...)" hoặc "[ASR sample] nghi vấn"
    [GeneratedRegex(@"\[ASR\]\s*chunk\s*(\d+)\s*/\s*(\d+)", RegexOptions.IgnoreCase)]
    private static partial Regex AsrChunkRegex();

    // Ví dụ cũ: "chunk 12/40" hoặc "đoạn 12/40"
    [GeneratedRegex(@"^[^\w\[]*(?:chunk|đoạn)\s*(\d+)\s*/\s*(\d+)", RegexOptions.IgnoreCase)]
    private static partial Regex LegacyChunkRegex();

    // Ví dụ: "Duration: ... | Gen: ... | RTF: 0.03 | ..." hoặc "RTF 0.12"
    [GeneratedRegex(@"\bRTF\s*:?\s*([0-9]+(?:\.[0-9]+)?)", RegexOptions.IgnoreCase)]
    private static partial Regex RtfRegex();

    public static AudioLogParseResult? ParseLine(string? rawLine)
    {
        if (string.IsNullOrWhiteSpace(rawLine))
            return null;

        var line = rawLine.TrimStart();

        int? chapterNumber = null;
        string? chapterTitle = null;
        int? chaptersDone = null;
        int? chaptersTotal = null;
        int? chunkCurrent = null;
        int? chunkTotal = null;
        double? chunkPercent = null;
        bool isBatch = false;
        bool isAsrSuspect = false;
        string? rtf = null;

        var foundMatch = FoundChaptersRegex().Match(line);
        if (foundMatch.Success && int.TryParse(foundMatch.Groups[1].Value, out int totalFound))
        {
            chaptersTotal = totalFound;
        }

        var chapMatch = ChapterHeadingRegex().Match(line);
        if (chapMatch.Success && int.TryParse(chapMatch.Groups[1].Value, out int chapNum))
        {
            chapterNumber = chapNum;
            chapterTitle = chapMatch.Groups[2].Value.Trim();
        }
        else
        {
            var legacyChapMatch = LegacyChapterProgressRegex().Match(line);
            if (legacyChapMatch.Success
                && int.TryParse(legacyChapMatch.Groups[1].Value, out int lCur)
                && int.TryParse(legacyChapMatch.Groups[2].Value, out int lTot))
            {
                chapterNumber = lCur;
                chaptersDone = lCur;
                chaptersTotal = lTot;
            }
        }

        var sumMatch = ChaptersSummaryRegex().Match(line);
        if (sumMatch.Success
            && int.TryParse(sumMatch.Groups[1].Value, out int sDone)
            && int.TryParse(sumMatch.Groups[2].Value, out int sTot))
        {
            chaptersDone = sDone;
            chaptersTotal = sTot;
        }

        var batchMatch = BatchChunkRegex().Match(line);
        if (batchMatch.Success
            && int.TryParse(batchMatch.Groups[1].Value, out int bCur)
            && int.TryParse(batchMatch.Groups[2].Value, out int bTot))
        {
            chunkCurrent = bCur;
            chunkTotal = bTot;
            isBatch = true;
        }
        else
        {
            var seqMatch = SequentialChunkRegex().Match(line);
            if (seqMatch.Success
                && int.TryParse(seqMatch.Groups[1].Value, out int seqCur)
                && int.TryParse(seqMatch.Groups[2].Value, out int seqTot))
            {
                chunkCurrent = seqCur;
                chunkTotal = seqTot;
                if (seqMatch.Groups[3].Success
                    && double.TryParse(seqMatch.Groups[3].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out double pct))
                {
                    chunkPercent = pct;
                }
            }
            else
            {
                var asrMatch = AsrChunkRegex().Match(line);
                if (asrMatch.Success
                    && int.TryParse(asrMatch.Groups[1].Value, out int aCur)
                    && int.TryParse(asrMatch.Groups[2].Value, out int aTot))
                {
                    chunkCurrent = aCur;
                    chunkTotal = aTot;
                    isAsrSuspect = true;
                }
                else
                {
                    var legChunk = LegacyChunkRegex().Match(line);
                    if (legChunk.Success
                        && int.TryParse(legChunk.Groups[1].Value, out int lcCur)
                        && int.TryParse(legChunk.Groups[2].Value, out int lcTot))
                    {
                        chunkCurrent = lcCur;
                        chunkTotal = lcTot;
                    }
                }
            }
        }

        if (line.Contains("RTF", StringComparison.OrdinalIgnoreCase))
        {
            var rtfMatch = RtfRegex().Match(line);
            if (rtfMatch.Success)
            {
                rtf = rtfMatch.Groups[1].Value;
            }
        }

        if (chapterNumber is null && chaptersDone is null && chaptersTotal is null
            && chunkCurrent is null && rtf is null)
        {
            return null;
        }

        return new AudioLogParseResult(
            ChapterNumber: chapterNumber,
            ChapterTitle: chapterTitle,
            ChaptersDone: chaptersDone,
            ChaptersTotal: chaptersTotal,
            ChunkCurrent: chunkCurrent,
            ChunkTotal: chunkTotal,
            ChunkPercent: chunkPercent,
            IsBatch: isBatch,
            IsAsrSuspect: isAsrSuspect,
            Rtf: rtf);
    }
}
