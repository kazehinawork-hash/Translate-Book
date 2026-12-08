using System;
using System.IO;
using TranslateBook.Services;
using Xunit;

namespace TranslateBook.Tests;

public class AudioGenerationHelperTests : IDisposable
{
    private readonly string _tempDir;

    public AudioGenerationHelperTests()
    {
        _tempDir = Path.Combine(Path.GetTempPath(), "TB_AudioGen_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(_tempDir);
    }

    public void Dispose()
    {
        try { if (Directory.Exists(_tempDir)) Directory.Delete(_tempDir, true); } catch { }
    }

    [Fact]
    public void DecideAudioGeneration_ZeroMp3_RunsDirectWithoutConfirmationAndForceFalse()
    {
        // (i) Sách 0 mp3 ở Cơ bản lẫn Nâng cao (dù tick force) -> không hỏi, force=false
        var basic = AudioGenerationHelper.DecideAudioGeneration(0, 36, isAdvancedMode: false, userForceFlag: false);
        Assert.Equal(AudioGenerationStartMode.RunDirect, basic.StartMode);
        Assert.False(basic.Force);

        var advWithFlag = AudioGenerationHelper.DecideAudioGeneration(0, 36, isAdvancedMode: true, userForceFlag: true);
        Assert.Equal(AudioGenerationStartMode.RunDirect, advWithFlag.StartMode);
        Assert.False(advWithFlag.Force);
    }

    [Fact]
    public void DecideAudioGeneration_PartialMp3Basic_AsksConfirmationAndDefaultsForceFalse()
    {
        // (ii) Sách có một phần mp3 ở Cơ bản -> hỏi xác nhận, force mặc định = false, cho phép chỉ tạo thiếu
        var plan = AudioGenerationHelper.DecideAudioGeneration(26, 37, isAdvancedMode: false, userForceFlag: false);
        Assert.Equal(AudioGenerationStartMode.AskConfirmation, plan.StartMode);
        Assert.False(plan.Force);
        Assert.True(plan.CanCreateMissingOnly);
        Assert.True(plan.CanOverwriteAll);
        Assert.Equal(11, plan.MissingChaptersCount);
        Assert.Equal(AudioGenerationChoice.MissingOnly, plan.DefaultChoice);

        var (shouldRun, force) = AudioGenerationHelper.ResolveDialogSelection(plan, AudioGenerationChoice.MissingOnly, overwriteConfirmed: false);
        Assert.True(shouldRun);
        Assert.False(force);
        var args = PythonPipelineService.BuildAudiobookArguments("rung-na-uy", force: force, voice: "van_tinh_v2");
        Assert.DoesNotContain("--force", args);
    }

    [Fact]
    public void ResolveDialogSelection_OverwriteAll_RequiresCheckboxAndProducesForceTrueInCliArgs()
    {
        // (iii) Chọn ghi đè nhưng chưa tick "Tôi hiểu" -> không chạy; đã tick -> force=true và có --force
        var plan = AudioGenerationHelper.DecideAudioGeneration(50, 50, isAdvancedMode: false, userForceFlag: false);
        Assert.Equal(AudioGenerationStartMode.AskConfirmation, plan.StartMode);

        var (runWithoutConfirm, forceWithoutConfirm) = AudioGenerationHelper.ResolveDialogSelection(
            plan, AudioGenerationChoice.OverwriteAll, overwriteConfirmed: false);
        Assert.False(runWithoutConfirm);
        Assert.False(forceWithoutConfirm);

        var (runWithConfirm, forceWithConfirm) = AudioGenerationHelper.ResolveDialogSelection(
            plan, AudioGenerationChoice.OverwriteAll, overwriteConfirmed: true);
        Assert.True(runWithConfirm);
        Assert.True(forceWithConfirm);

        var args = PythonPipelineService.BuildAudiobookArguments("zuo-yi-ge", force: forceWithConfirm, voice: "van_tinh_v2");
        Assert.Contains("--force", args);

        var (runCancel, forceCancel) = AudioGenerationHelper.ResolveDialogSelection(
            plan, AudioGenerationChoice.Cancel, overwriteConfirmed: true);
        Assert.False(runCancel);
        Assert.False(forceCancel);
    }

    [Fact]
    public void DecideAudioGeneration_FullChapters_DisablesMissingOnlyChoice()
    {
        // (iv) Sách đã đủ chương -> lựa chọn "Chỉ tạo các chương còn thiếu" bị vô hiệu
        var plan = AudioGenerationHelper.DecideAudioGeneration(50, 50, isAdvancedMode: false);
        Assert.Equal(AudioGenerationStartMode.AskConfirmation, plan.StartMode);
        Assert.False(plan.CanCreateMissingOnly);
        Assert.Equal(AudioGenerationChoice.Cancel, plan.DefaultChoice);

        var (shouldRunMissing, _) = AudioGenerationHelper.ResolveDialogSelection(
            plan, AudioGenerationChoice.MissingOnly, overwriteConfirmed: false);
        Assert.False(shouldRunMissing);
    }

    [Fact]
    public void DecideAudioGeneration_AdvancedMode_RespectsForceCheckboxAndStillConfirmsOverwrite()
    {
        // (v) Chế độ Nâng cao: nếu bật --force trên sách đã có mp3 -> vẫn phải hỏi xác nhận
        var advForceOn = AudioGenerationHelper.DecideAudioGeneration(43, 43, isAdvancedMode: true, userForceFlag: true);
        Assert.Equal(AudioGenerationStartMode.AskConfirmation, advForceOn.StartMode);
        Assert.False(advForceOn.Force);

        // Nếu tắt --force ở Nâng cao -> chạy thẳng chỉ tạo thiếu (force=false)
        var advForceOff = AudioGenerationHelper.DecideAudioGeneration(26, 37, isAdvancedMode: true, userForceFlag: false);
        Assert.Equal(AudioGenerationStartMode.RunDirect, advForceOff.StartMode);
        Assert.False(advForceOff.Force);
    }

    [Theory]
    [InlineData(0, 36, "Sẽ tạo mới toàn bộ 36 chương")]
    [InlineData(0, 0, "Sẽ tạo mới toàn bộ chương")]
    [InlineData(26, 37, "Sẽ tạo 11 chương còn thiếu")]
    [InlineData(50, 50, "Đã đủ chương")]
    [InlineData(75, 73, "Đã đủ chương")]
    public void FormatBasicActionHint_ReturnsExpectedText(int mp3, int total, string expected)
    {
        Assert.Equal(expected, AudioGenerationHelper.FormatBasicActionHint(mp3, total));
    }

    [Fact]
    public void DetectExistingSidecarVoices_ReadsVoiceAndDetectsMismatch()
    {
        var bookDir = Path.Combine(_tempDir, "TestBook");
        var audioDir = Path.Combine(bookDir, "audiobook");
        Directory.CreateDirectory(audioDir);

        File.WriteAllText(Path.Combine(audioDir, "ch01.chunks.json"), """{"chapter": 1, "voice": "van_tinh"}""");
        File.WriteAllText(Path.Combine(audioDir, "ch02.chunks.json"), """{"chapter": 2, "voice": "van_tinh"}""");

        var oldVoices = AudioGenerationHelper.DetectExistingSidecarVoices(bookDir);
        Assert.Single(oldVoices);
        Assert.Equal("van_tinh", oldVoices[0]);

        var diffNotice = AudioGenerationHelper.BuildVoiceMismatchNotice("van_tinh_v2", oldVoices);
        Assert.NotNull(diffNotice);
        Assert.Contains("KHÁC giọng", diffNotice!);
        Assert.Contains("van_tinh", diffNotice);
        Assert.Contains("van_tinh_v2", diffNotice);

        var sameNotice = AudioGenerationHelper.BuildVoiceMismatchNotice("van_tinh", oldVoices);
        Assert.NotNull(sameNotice);
        Assert.DoesNotContain("⚠️", sameNotice!);

        Assert.Null(AudioGenerationHelper.BuildVoiceMismatchNotice("van_tinh_v2", Array.Empty<string>()));
    }

    [Fact]
    public void EvaluatePipelineOutcome_DistinguishesCanceledFromFailureAndSuccess()
    {
        // Bấm Dừng (ct.IsCancellationRequested) -> info "Đã hủy", không báo lỗi
        var canceled = AudioGenerationHelper.EvaluatePipelineOutcome(
            success: false, wasCanceled: true, effectiveForce: false, slug: "rung-na-uy");
        Assert.Equal("info", canceled.LogLevel);
        Assert.Contains("Đã hủy tạo audio", canceled.LogMessage);
        Assert.Equal("Đã hủy", canceled.BusyStatusText);
        Assert.Equal(-1, canceled.FinalProgressPercent);

        // Thất bại thật (không hủy) -> error
        var failed = AudioGenerationHelper.EvaluatePipelineOutcome(
            success: false, wasCanceled: false, effectiveForce: false, slug: "rung-na-uy");
        Assert.Equal("error", failed.LogLevel);
        Assert.Contains("Thất bại", failed.LogMessage, StringComparison.OrdinalIgnoreCase);

        // Hoàn tất -> 100%
        var done = AudioGenerationHelper.EvaluatePipelineOutcome(
            success: true, wasCanceled: false, effectiveForce: true, slug: "rung-na-uy", chapterScopeDescription: "chương 3, 5-7");
        Assert.Equal("info", done.LogLevel);
        Assert.Equal("Hoàn tất", done.BusyStatusText);
        Assert.Equal(100, done.FinalProgressPercent);
        Assert.Contains("chương 3, 5-7", done.BusyDetailText);
    }

    [Fact]
    public void BuildVoiceMismatchNotice_CoversAllFourSidecarCases_AndScanExistingAudio()
    {
        // 1. 0 sidecar (ví dụ 50 MP3 cũ không có metadata giọng)
        var zeroSidecar = AudioGenerationHelper.BuildVoiceMismatchNotice(
            "van_tinh_v3", Array.Empty<string>(), existingMp3Count: 50, missingSidecarCount: 50);
        Assert.NotNull(zeroSidecar);
        Assert.Contains("50 chương cũ không có thông tin giọng đọc, có thể khác giọng van_tinh_v3", zeroSidecar!);

        // 2a. Một phần sidecar (giọng có thông tin trùng nhưng vẫn còn 10 chương thiếu sidecar)
        var partialSame = AudioGenerationHelper.BuildVoiceMismatchNotice(
            "van_tinh_v3", new[] { "van_tinh_v3" }, existingMp3Count: 20, missingSidecarCount: 10);
        Assert.NotNull(partialSame);
        Assert.StartsWith("⚠️", partialSame!);
        Assert.Contains("10 chương cũ không có thông tin giọng đọc", partialSame);

        // 2b. Một phần sidecar & giọng khác
        var partialDiff = AudioGenerationHelper.BuildVoiceMismatchNotice(
            "van_tinh_v3", new[] { "van_tinh" }, existingMp3Count: 20, missingSidecarCount: 10);
        Assert.NotNull(partialDiff);
        Assert.Contains("KHÁC giọng", partialDiff!);
        Assert.Contains("10 chương cũ", partialDiff);

        // 3. Đủ sidecar cùng giọng
        var fullSame = AudioGenerationHelper.BuildVoiceMismatchNotice(
            "van_tinh_v3", new[] { "van_tinh_v3" }, existingMp3Count: 20, missingSidecarCount: 0);
        Assert.NotNull(fullSame);
        Assert.DoesNotContain("⚠️", fullSame!);
        Assert.Contains("trùng khớp", fullSame);

        // 4. Đủ sidecar khác giọng
        var fullDiff = AudioGenerationHelper.BuildVoiceMismatchNotice(
            "van_tinh_v3", new[] { "van_tinh" }, existingMp3Count: 20, missingSidecarCount: 0);
        Assert.NotNull(fullDiff);
        Assert.StartsWith("⚠️", fullDiff!);
        Assert.Contains("KHÁC giọng", fullDiff);

        // Quét thư mục thật giả lập: 2 MP3, 1 sidecar -> MissingVoiceSidecarCount == 1
        var bookDir = Path.Combine(_tempDir, "PartialSidecarBook");
        var audioDir = Path.Combine(bookDir, "audiobook");
        Directory.CreateDirectory(audioDir);
        File.WriteAllBytes(Path.Combine(audioDir, "ch01.mp3"), new byte[] { 1, 2, 3 });
        File.WriteAllBytes(Path.Combine(audioDir, "ch02.mp3"), new byte[] { 4, 5, 6 });
        File.WriteAllText(Path.Combine(audioDir, "ch01.chunks.json"), """{"chapter": 1, "voice": "van_tinh_v3"}""");

        var scan = AudioGenerationHelper.ScanExistingAudio(bookDir);
        Assert.Equal(2, scan.ExistingMp3Count);
        Assert.Equal(1, scan.WithSidecarVoiceCount);
        Assert.Equal(1, scan.MissingVoiceSidecarCount);
        Assert.True(AudioGenerationHelper.ShouldConfirmMissingOnlyVoiceRisk(scan, "van_tinh_v3"));
    }

    [Fact]
    public void DecideAudioGenerationForScope_HandlesLimitedChaptersAndGeneratesScopedTexts()
    {
        var existingChapters = new System.Collections.Generic.HashSet<int> { 1, 2, 3, 5, 6, 7, 10 };

        // Phạm vi "28-30" chưa có MP3 nào -> không cần hỏi, dù sách đã có các chương 1..10
        var runNoOverlap = AudioGenerationHelper.DecideAudioGenerationForScope(
            totalBookMp3Count: 7,
            totalBookExpectedChapters: 30,
            chapterInput: "28-30",
            existingMp3ChapterNumbers: existingChapters,
            isAdvancedMode: false);
        Assert.Equal(AudioGenerationStartMode.RunDirect, runNoOverlap.StartMode);
        Assert.False(runNoOverlap.Force);

        // Phạm vi "3, 5-7" đã đủ 4/4 MP3 -> hỏi, nội dung phải nêu "chương 3, 5-7", KHÔNG ghi "toàn bộ"
        var scopedFull = AudioGenerationHelper.DecideAudioGenerationForScope(
            totalBookMp3Count: 7,
            totalBookExpectedChapters: 30,
            chapterInput: "3, 5-7",
            existingMp3ChapterNumbers: existingChapters,
            isAdvancedMode: false);
        Assert.Equal(AudioGenerationStartMode.AskConfirmation, scopedFull.StartMode);
        Assert.Equal(4, scopedFull.ExistingMp3Count);
        Assert.Equal(4, scopedFull.ExpectedTotalChapters);
        Assert.False(scopedFull.CanCreateMissingOnly);
        Assert.Equal("chương 3, 5-7", scopedFull.ChapterScopeDescription);

        var heading = AudioGenerationHelper.BuildDialogHeadingText(scopedFull);
        var warning = AudioGenerationHelper.BuildOverwriteWarningText(scopedFull);
        var btnText = AudioGenerationHelper.BuildOverwriteButtonText(scopedFull);
        var chkText = AudioGenerationHelper.BuildOverwriteCheckboxText(scopedFull);
        var modeLog = AudioGenerationHelper.BuildExecutionModeLogText(true, scopedFull.ChapterScopeDescription);

        Assert.Contains("chương 3, 5-7", heading);
        Assert.Contains("ghi đè chương 3, 5-7", warning, StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("toàn bộ", warning, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("chương 3, 5-7", btnText);
        Assert.DoesNotContain("toàn bộ", btnText, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("chương 3, 5-7", chkText);
        Assert.DoesNotContain("toàn bộ", chkText, StringComparison.OrdinalIgnoreCase);
        Assert.Equal("  Chế độ: GHI ĐÈ chương 3, 5-7", modeLog);

        // Kiểm tra BuildAudiobookArguments mở rộng đúng "3, 5-7" thành --chapter 3 5 6 7
        var args = PythonPipelineService.BuildAudiobookArguments("rung-na-uy", chapters: "3, 5-7");
        Assert.Contains("--chapter", args);
        Assert.Equal(new[] { "3", "5", "6", "7" }, args.GetRange(args.IndexOf("--chapter") + 1, 4));
    }
}
