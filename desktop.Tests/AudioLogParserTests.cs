using TranslateBook.Services;
using Xunit;

namespace TranslateBook.Tests;

public class AudioLogParserTests
{
    [Fact]
    public void ParseLine_ChapterHeadingWithEmojiAndLeadingSpaces_ExtractsChapterAndTitle()
    {
        var res = AudioLogParser.ParseLine("   📑 Chapter 05: Làm chủ cảm xúc");
        Assert.NotNull(res);
        Assert.Equal(5, res!.ChapterNumber);
        Assert.Equal("Làm chủ cảm xúc", res.ChapterTitle);
    }

    [Fact]
    public void ParseLine_SequentialChunkWithPercent_ExtractsChunkAndPercent()
    {
        var res = AudioLogParser.ParseLine("      [ 12/ 40]  30.0% | 5.2s | 18.4s | \"Xin chào\"");
        Assert.NotNull(res);
        Assert.Equal(12, res!.ChunkCurrent);
        Assert.Equal(40, res.ChunkTotal);
        Assert.Equal(30.0, res.ChunkPercent);
        Assert.False(res.IsBatch);
    }

    [Fact]
    public void ParseLine_SequentialChunkCached_ExtractsChunk()
    {
        var res = AudioLogParser.ParseLine("      [  3/ 40] ⏭  dùng lại cache");
        Assert.NotNull(res);
        Assert.Equal(3, res!.ChunkCurrent);
        Assert.Equal(40, res.ChunkTotal);
    }

    [Fact]
    public void ParseLine_BatchChunk_ExtractsChunkAndBatchFlag()
    {
        var res = AudioLogParser.ParseLine("      [batch  12/ 40] 3.1s | \"Nội dung đoạn...\"");
        Assert.NotNull(res);
        Assert.Equal(12, res!.ChunkCurrent);
        Assert.Equal(40, res.ChunkTotal);
        Assert.True(res.IsBatch);
    }

    [Fact]
    public void ParseLine_AsrSuspectLine_ExtractsChunkAndAsrFlag()
    {
        var res = AudioLogParser.ParseLine("      🔎 [ASR] chunk 12/40 nghi vấn (CER=0.21 > 0.15) — thử lại tối đa 2 lần...");
        Assert.NotNull(res);
        Assert.Equal(12, res!.ChunkCurrent);
        Assert.Equal(40, res.ChunkTotal);
        Assert.True(res.IsAsrSuspect);
    }

    [Fact]
    public void ParseLine_DurationAndRtfLine_ExtractsRtf()
    {
        var res = AudioLogParser.ParseLine("      Duration: 507.2s (8.5 min) | Gen: 15.1s | RTF: 0.03 | 7.8 MB");
        Assert.NotNull(res);
        Assert.Equal("0.03", res!.Rtf);
    }

    [Fact]
    public void ParseLine_ChaptersSummaryLine_ExtractsDoneAndTotal()
    {
        var res = AudioLogParser.ParseLine("   Chapters: 7/34");
        Assert.NotNull(res);
        Assert.Equal(7, res!.ChaptersDone);
        Assert.Equal(34, res.ChaptersTotal);
    }

    [Fact]
    public void ParseLine_FoundChaptersLine_ExtractsTotal()
    {
        var res = AudioLogParser.ParseLine("📑 Found 34 chapters");
        Assert.NotNull(res);
        Assert.Equal(34, res!.ChaptersTotal);
    }

    [Fact]
    public void ParseLine_LegacyFormat_StillSupported()
    {
        var ch = AudioLogParser.ParseLine("[Chương 4/20]");
        Assert.NotNull(ch);
        Assert.Equal(4, ch!.ChapterNumber);
        Assert.Equal(20, ch.ChaptersTotal);

        var ck = AudioLogParser.ParseLine("đoạn 7/15");
        Assert.NotNull(ck);
        Assert.Equal(7, ck!.ChunkCurrent);
        Assert.Equal(15, ck.ChunkTotal);
    }

    [Fact]
    public void ParseLine_IrrelevantLine_ReturnsNull()
    {
        Assert.Null(AudioLogParser.ParseLine("   Loading VieNeu-TTS v3 Turbo..."));
        Assert.Null(AudioLogParser.ParseLine(""));
        Assert.Null(AudioLogParser.ParseLine(null));
    }
}
