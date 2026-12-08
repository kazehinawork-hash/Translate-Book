using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using TranslateBook.Models;
using TranslateBook.Services;
using Xunit;

namespace TranslateBook.Tests;

public class VoiceAndReaderTests : IDisposable
{
    private readonly string _tempDir;

    public VoiceAndReaderTests()
    {
        _tempDir = Path.Combine(Path.GetTempPath(), "TB_VoiceReader_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(_tempDir);
    }

    public void Dispose()
    {
        try { if (Directory.Exists(_tempDir)) Directory.Delete(_tempDir, true); } catch { }
    }

    [Fact]
    public void VoiceRecommender_LoadsRealRepoVoices_AndRecommendsVanTinhV3()
    {
        var root = ProjectHelper.FindProjectRoot();
        var voicesDir = string.IsNullOrEmpty(root) ? "" : Path.Combine(root, "core", "voices");
        if (string.IsNullOrEmpty(voicesDir) || !Directory.Exists(voicesDir))
            return;

        var profiles = VoiceRecommender.LoadProfilesFromDirectory(voicesDir);
        var v2 = profiles.Find(p => p.Name == "van_tinh_v2");
        var v3 = profiles.Find(p => p.Name == "van_tinh_v3");
        Assert.NotNull(v2);
        Assert.NotNull(v3);
        Assert.NotEqual(true, v2!.Recommended);
        Assert.True(v3!.Recommended);

        var rec = VoiceRecommender.Recommend(profiles);
        Assert.NotNull(rec.Voice);
        Assert.Equal("van_tinh_v3", rec.Voice!.Name);
        Assert.Contains("Được đánh dấu khuyên dùng", rec.Reason);
    }

    [Fact]
    public void VoiceRecommender_ManualRecommendedFlag_OverridesMetrics()
    {
        var list = new List<VoiceProfile>
        {
            new() { Name = "v_clean", Clean = true, AutoBestScore = 1.9, SpkSim = 0.9, TestCer = 0.01 },
            new() { Name = "v_manual", Clean = false, Recommended = true }
        };

        var rec = VoiceRecommender.Recommend(list);
        Assert.NotNull(rec.Voice);
        Assert.Equal("v_manual", rec.Voice!.Name);
        Assert.Contains("Được đánh dấu khuyên dùng", rec.Reason);
    }

    [Fact]
    public void VoiceRecommender_HandlesEmptyList_WithGuidanceReason()
    {
        var rec = VoiceRecommender.Recommend(Array.Empty<VoiceProfile>());
        Assert.Null(rec.Voice);
        Assert.Contains("Nâng cao", rec.Reason);
    }

    [Fact]
    public void AudioQualityPresetHelper_AppliesAndDetectsAllPresetsAndCustom()
    {
        var s = new AudioSettings();

        AudioQualityPresetHelper.ApplyPreset(AudioQualityPresetHelper.Standard, s);
        Assert.Equal(32, s.BatchSize);
        Assert.Equal(0.3, s.Temperature, 2);
        Assert.Equal(10, s.TopK);
        Assert.True(s.MusicAuto);
        Assert.Equal(0.15, s.MusicVolume, 2);
        Assert.Equal("128k", s.Bitrate);
        Assert.False(s.AsrCheck);
        Assert.Equal(AudioQualityPresetHelper.Standard, AudioQualityPresetHelper.DetectPreset(s));

        AudioQualityPresetHelper.ApplyPreset(AudioQualityPresetHelper.Fast, s);
        Assert.Equal("96k", s.Bitrate);
        Assert.False(s.MusicAuto);
        Assert.Equal(AudioQualityPresetHelper.Fast, AudioQualityPresetHelper.DetectPreset(s));

        AudioQualityPresetHelper.ApplyPreset(AudioQualityPresetHelper.High, s);
        Assert.Equal("192k", s.Bitrate);
        Assert.True(s.AsrCheck);
        Assert.Equal(AudioQualityPresetHelper.High, AudioQualityPresetHelper.DetectPreset(s));

        // Giá trị chỉnh tay ở Nâng cao phải được giữ nguyên và nhận diện là custom
        s.TopK = 18;
        Assert.Equal(AudioQualityPresetHelper.Custom, AudioQualityPresetHelper.DetectPreset(s));
    }

    [Fact]
    public void ConfigService_BackwardCompatibleWithOldJsonWithoutBasicModeKeys()
    {
        var cfgPath = Path.Combine(_tempDir, "legacy_config.json");
        File.WriteAllText(cfgPath, """
            {
              "ActiveProvider": "gemini",
              "Audio": {
                "UseGpu": true,
                "BatchSize": 32,
                "Temperature": 0.3,
                "TopK": 10,
                "Bitrate": "128k"
              }
            }
            """);

        var loaded = ConfigService.LoadFrom(cfgPath);
        Assert.False(loaded.Audio.IsAdvancedMode); // Mặc định Cơ bản
        Assert.Equal("standard", loaded.Audio.QualityPreset);

        loaded.Audio.IsAdvancedMode = true;
        loaded.Audio.QualityPreset = "high";
        ConfigService.SaveTo(loaded, cfgPath);

        var reloaded = ConfigService.LoadFrom(cfgPath);
        Assert.True(reloaded.Audio.IsAdvancedMode);
        Assert.Equal("high", reloaded.Audio.QualityPreset);
    }

    [Theory]
    [InlineData(0, 30, "Chưa có audio")]
    [InlineData(0, 0, "Chưa có audio")]
    [InlineData(43, 43, "Audio 43/43 chương")]
    [InlineData(26, 37, "Audio 26/37 — thiếu 11")]
    [InlineData(75, 73, "Audio 75 chương")]
    [InlineData(12, 0, "Audio 12 chương")]
    public void BookDisplayHelper_FormatAudioChapterStatus_ShowsAccurateCounts(int mp3, int total, string expected)
    {
        Assert.Equal(expected, BookDisplayHelper.FormatAudioChapterStatus(mp3, total));
    }

    [Fact]
    public void BookStatus_NeedsMissingAudioChapters_FalseWhenNoMp3Yet()
    {
        var noAudio = new BookStatus { Mp3Count = 0, TotalChapters = 25 };
        Assert.False(noAudio.HasAudio);
        Assert.False(noAudio.NeedsMissingAudioChapters);

        var partial = new BookStatus { Mp3Count = 26, TotalChapters = 37 };
        Assert.True(partial.HasAudio);
        Assert.True(partial.NeedsMissingAudioChapters);

        var full = new BookStatus { Mp3Count = 43, TotalChapters = 43 };
        Assert.True(full.HasAudio);
        Assert.False(full.NeedsMissingAudioChapters);

        var editedAfterAudio = new BookStatus { Mp3Count = 75, TotalChapters = 73 };
        Assert.True(editedAfterAudio.HasAudio);
        Assert.False(editedAfterAudio.NeedsMissingAudioChapters);
        Assert.Equal("Audio 75 chương", editedAfterAudio.AudioChapterStatusText);
        Assert.Equal(100, editedAfterAudio.AudioProgressPercent);
    }

    [Fact]
    public void ReaderAudioHelper_MatchesBySidecarTitle_BeforeRegexOrIndex()
    {
        var tracks = new List<AudioTrackInfo>
        {
            new() { Index = 0, FilePath = "ch01.mp3", ChapterNumber = 1, SidecarTitle = "Lời nói đầu" },
            new() { Index = 1, FilePath = "ch02.mp3", ChapterNumber = 2, SidecarTitle = "Bí mật giữ gìn hạnh phúc" },
            new() { Index = 2, FilePath = "ch03.mp3", ChapterNumber = 3, SidecarTitle = "Tâm tĩnh lặng" }
        };

        // Tên chương Hán/riêng không có "Chương N" vẫn khớp nhờ sidecar chapter_title
        Assert.Equal(1, ReaderAudioHelper.MatchTrackIndex("Bí mật giữ gìn hạnh phúc", 0, tracks));
        // Fallback regex Chương N
        Assert.Equal(2, ReaderAudioHelper.MatchTrackIndex("Chương 3: Đời bình an", null, tracks));
        // Fallback index mục lục khi tiêu đề hoàn toàn khác
        Assert.Equal(0, ReaderAudioHelper.MatchTrackIndex("Mở đầu đặc biệt", 0, tracks));
    }

    [Fact]
    public void AudioBookmarkService_RoundTripsTrackPositionAndSpeed()
    {
        var bmPath = Path.Combine(_tempDir, "audio_bm.json");
        AudioBookmarkService.SaveBookmark("dac-nhan-tam", new AudioPlaybackBookmark
        {
            TrackIndex = 5,
            PositionSeconds = 123.5,
            SpeedRatio = 1.5
        }, bmPath);

        var loaded = AudioBookmarkService.LoadBookmark("dac-nhan-tam", bmPath);
        Assert.NotNull(loaded);
        Assert.Equal(5, loaded!.TrackIndex);
        Assert.Equal(123.5, loaded.PositionSeconds, 2);
        Assert.Equal(1.5, loaded.SpeedRatio, 2);
    }

    [Fact]
    public void ReaderAudioHelper_CountExpectedAudioChapters_MatchesPythonDetectChapters()
    {
        // Trường hợp 1: Có heading khớp chapter_re => bỏ qua toàn bộ ## phụ (giống audiobook_long.py)
        var withNumbered = """
            # Mục Lục
            ## Lời mở đầu
            # Chương 1: Khởi đầu
            ## Mục nhỏ 1.1
            # 2. Phần tiếp theo
            ## 2.1 Mục nhỏ
            # Phần 3 Kết thúc
            """;
        Assert.Equal(3, ReaderAudioHelper.CountExpectedAudioChapters(withNumbered));

        // Trường hợp 2: Không khớp chapter_re => fallback ^#{1,2}, loại Mục Lục / CONTENTS / số đầu / [N]
        var fallbackOnly = """
            # Mục Lục
            # CONTENTS
            ## 1234 Số thuần
            ## [1] Chú thích EPUB
            # Lời tựa
            ## Tĩnh lặng giữa đời thường
            ## Yêu thương bản thân
            """;
        Assert.Equal(3, ReaderAudioHelper.CountExpectedAudioChapters(fallbackOnly));
    }

    [Fact]
    public void ReaderAudioHelper_SelectInitialTrack_StartsAtZeroWithoutBookmark_OrRestoresValid()
    {
        // Không có bookmark -> luôn bắt đầu tại Track 0 (Phần 1 / ch01.mp3), giây 0, tốc độ 1.0
        var fresh = ReaderAudioHelper.SelectInitialTrack(26, null);
        Assert.Equal((0, 0d, 1.0d), fresh);

        // Bookmark hợp lệ -> khôi phục đúng track, vị trí, tốc độ
        var saved = ReaderAudioHelper.SelectInitialTrack(26, new AudioPlaybackBookmark
        {
            TrackIndex = 4,
            PositionSeconds = 42.5,
            SpeedRatio = 1.25
        });
        Assert.Equal((4, 42.5d, 1.25d), saved);

        // Bookmark vượt ngoài phạm vi số track hiện tại -> fallback về Track 0 giây 0 (không giữ position cũ)
        var outOfRange = ReaderAudioHelper.SelectInitialTrack(5, new AudioPlaybackBookmark
        {
            TrackIndex = 99,
            PositionSeconds = 88.0,
            SpeedRatio = 1.5
        });
        Assert.Equal((0, 0d, 1.5d), outOfRange);
    }

    [Fact]
    public void BookDisplayHelper_GroupIntoRows_SplitsEvenly()
    {
        var items = new[] { 1, 2, 3, 4, 5, 6, 7 };
        var rows3 = BookDisplayHelper.GroupIntoRows(items, 3);
        Assert.Equal(3, rows3.Count);
        Assert.Equal(new[] { 1, 2, 3 }, rows3[0]);
        Assert.Equal(new[] { 4, 5, 6 }, rows3[1]);
        Assert.Equal(new[] { 7 }, rows3[2]);

        var rows2 = BookDisplayHelper.GroupIntoRows(items, 2);
        Assert.Equal(4, rows2.Count);
    }

    [Fact]
    public void PythonPipelineService_BuildAudiobookArguments_MatchesPresetsAndAdvancedCustom()
    {
        var s = new AudioSettings { UseGpu = true, RefDenoise = "auto" };

        // Standard preset (chuẩn GPU 32 + voice van_tinh_v2)
        AudioQualityPresetHelper.ApplyPreset(AudioQualityPresetHelper.Standard, s);
        var stdArgs = PythonPipelineService.BuildAudiobookArguments(
            slug: "dac-nhan-tam",
            temperature: s.Temperature.ToString("0.0", CultureInfo.InvariantCulture),
            topK: s.TopK.ToString(CultureInfo.InvariantCulture),
            bitrate: s.Bitrate,
            readTitles: s.ReadTitles,
            merge: s.MergeChapters,
            force: s.ForceRegenerate,
            useGpu: s.UseGpu,
            batchSize: s.BatchSize,
            musicAuto: s.MusicAuto,
            musicVolume: s.MusicVolume,
            asrCheck: s.AsrCheck,
            asrCerMax: s.AsrCerMax,
            asrRetries: s.AsrRetries,
            refDenoise: s.RefDenoise,
            voice: "van_tinh_v2");

        Assert.Equal(new[]
        {
            "--slug", "dac-nhan-tam",
            "--temperature", "0.3",
            "--top-k", "10",
            "--bitrate", "128k",
            "--voice", "van_tinh_v2",
            "--gpu",
            "--batch-size", "32",
            "--music-auto",
            "--music-volume", "0.15",
            "--ref-denoise", "auto"
        }, stdArgs);

        // Fast preset (96k, không nhạc nền, không ASR)
        AudioQualityPresetHelper.ApplyPreset(AudioQualityPresetHelper.Fast, s);
        var fastArgs = PythonPipelineService.BuildAudiobookArguments(
            slug: "rung-na-uy",
            temperature: s.Temperature.ToString("0.0", CultureInfo.InvariantCulture),
            topK: s.TopK.ToString(CultureInfo.InvariantCulture),
            bitrate: s.Bitrate,
            readTitles: s.ReadTitles,
            useGpu: true,
            batchSize: s.BatchSize,
            musicAuto: s.MusicAuto,
            musicVolume: s.MusicVolume,
            asrCheck: s.AsrCheck,
            refDenoise: s.RefDenoise,
            voice: "van_tinh_v2");
        Assert.Contains("--bitrate", fastArgs);
        Assert.Contains("96k", fastArgs);
        Assert.DoesNotContain("--music-auto", fastArgs);
        Assert.DoesNotContain("--asr-check", fastArgs);

        // High preset (192k + music + ASR)
        AudioQualityPresetHelper.ApplyPreset(AudioQualityPresetHelper.High, s);
        var highArgs = PythonPipelineService.BuildAudiobookArguments(
            slug: "rung-na-uy",
            temperature: s.Temperature.ToString("0.0", CultureInfo.InvariantCulture),
            topK: s.TopK.ToString(CultureInfo.InvariantCulture),
            bitrate: s.Bitrate,
            readTitles: s.ReadTitles,
            useGpu: true,
            batchSize: s.BatchSize,
            musicAuto: s.MusicAuto,
            musicVolume: s.MusicVolume,
            asrCheck: s.AsrCheck,
            asrCerMax: s.AsrCerMax,
            asrRetries: s.AsrRetries,
            refDenoise: s.RefDenoise,
            voice: "van_tinh_v2");
        Assert.Contains("192k", highArgs);
        Assert.Contains("--asr-check", highArgs);
        Assert.Contains("--asr-cer-max", highArgs);
        Assert.Contains("--asr-retries", highArgs);

        // Nâng cao custom (đổi toàn bộ tuỳ chọn: chapters, force, no-read-titles, model-dir, out-dir)
        var customArgs = PythonPipelineService.BuildAudiobookArguments(
            slug: "test-book",
            temperature: "0.4",
            topK: "15",
            bitrate: "192k",
            readTitles: false,
            merge: true,
            force: true,
            chapters: "3 4",
            useGpu: true,
            batchSize: 16,
            musicAuto: true,
            musicVolume: 0.25,
            asrCheck: true,
            asrCerMax: 0.12,
            asrRetries: 3,
            refDenoise: "on",
            modelDir: "C:\\lora\\my-model",
            outDir: "E:\\out\\tmp",
            voice: "custom_v1");
        Assert.Contains("--no-read-titles", customArgs);
        Assert.Contains("--merge", customArgs);
        Assert.Contains("--force", customArgs);
        Assert.Contains("--chapter", customArgs);
        Assert.Contains("3", customArgs);
        Assert.Contains("4", customArgs);
        Assert.Contains("--model-dir", customArgs);
        Assert.Contains("C:\\lora\\my-model", customArgs);
        Assert.Contains("--out-dir", customArgs);
        Assert.Contains("E:\\out\\tmp", customArgs);
        Assert.Contains("on", customArgs);
    }
}
