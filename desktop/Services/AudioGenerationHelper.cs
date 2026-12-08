using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace TranslateBook.Services;

public enum AudioGenerationStartMode
{
    RunDirect,
    AskConfirmation
}

public enum AudioGenerationChoice
{
    MissingOnly,
    OverwriteAll,
    Cancel
}

public sealed record AudioGenerationPlan(
    AudioGenerationStartMode StartMode,
    bool Force,
    bool CanCreateMissingOnly,
    bool CanOverwriteAll,
    int ExistingMp3Count,
    int ExpectedTotalChapters,
    int MissingChaptersCount,
    AudioGenerationChoice DefaultChoice,
    string ChapterScopeDescription = "");

public sealed record SidecarVoiceScanResult(
    int ExistingMp3Count,
    int WithSidecarVoiceCount,
    int MissingVoiceSidecarCount,
    IReadOnlyList<string> Voices,
    IReadOnlySet<int> ExistingChapterNumbers);

public sealed record PipelineOutcomeDecision(
    string LogMessage,
    string LogLevel,
    string BusyStatusText,
    string BusyDetailText,
    double FinalProgressPercent);

/// <summary>
/// Logic thuần quyết định chế độ chạy khi người dùng bấm "Tạo audio" trên thẻ sách,
/// đọc giọng cũ trong sidecar chXX.chunks.json, xử lý phạm vi chương giới hạn
/// và quyết định thông điệp kết quả/huỷ.
/// </summary>
public static partial class AudioGenerationHelper
{
    [GeneratedRegex(@"ch(\d+)", RegexOptions.IgnoreCase)]
    private static partial Regex ChapterMp3Regex();

    [GeneratedRegex(@"^(\d+)\s*-\s*(\d+)$")]
    private static partial Regex RangeTokenRegex();

    /// <summary>
    /// Quyết định thông điệp & trạng thái sau khi chạy script audio (tách riêng huỷ do bấm Dừng khỏi lỗi thật).
    /// </summary>
    public static PipelineOutcomeDecision EvaluatePipelineOutcome(
        bool success,
        bool wasCanceled,
        bool effectiveForce,
        string slug,
        string? chapterScopeDescription = null)
    {
        if (wasCanceled)
        {
            return new PipelineOutcomeDecision(
                LogMessage: $"[Thông tin] Đã hủy tạo audio: {slug}",
                LogLevel: "info",
                BusyStatusText: "Đã hủy",
                BusyDetailText: "",
                FinalProgressPercent: -1);
        }

        if (success)
        {
            bool hasScope = !string.IsNullOrWhiteSpace(chapterScopeDescription);
            string detail = effectiveForce
                ? (hasScope ? $"Tạo lại {chapterScopeDescription} thành công 100%" : "Tạo lại Audiobook toàn bộ thành công 100%")
                : "Tạo Audiobook thành công 100%";

            return new PipelineOutcomeDecision(
                LogMessage: $"✨ HOÀN TẤT: Tạo audio thành công cho {slug}!",
                LogLevel: "info",
                BusyStatusText: "Hoàn tất",
                BusyDetailText: detail,
                FinalProgressPercent: 100);
        }

        return new PipelineOutcomeDecision(
            LogMessage: $"[Lỗi] Tạo audio thất bại: {slug}",
            LogLevel: "error",
            BusyStatusText: "",
            BusyDetailText: "",
            FinalProgressPercent: -1);
    }

    /// <summary>
    /// Tách danh sách số chương từ ô nhập (hỗ trợ "1 2 3", "3, 5-7", "3 5-7").
    /// </summary>
    public static List<int> ParseChapterNumbers(string? chapterInput)
    {
        var set = new SortedSet<int>();
        if (string.IsNullOrWhiteSpace(chapterInput))
            return new List<int>();

        var tokens = chapterInput.Split(new[] { ' ', '\t', ',', ';', '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries);
        foreach (var raw in tokens)
        {
            var token = raw.Trim();
            if (int.TryParse(token, out int single) && single > 0)
            {
                set.Add(single);
                continue;
            }

            var m = RangeTokenRegex().Match(token);
            if (m.Success
                && int.TryParse(m.Groups[1].Value, out int start)
                && int.TryParse(m.Groups[2].Value, out int end)
                && start > 0 && end >= start && (end - start) <= 2000)
            {
                for (int n = start; n <= end; n++)
                    set.Add(n);
            }
        }

        return set.ToList();
    }

    /// <summary>
    /// Định dạng danh sách số chương thành nhãn gọn ("chương 3, 5-7"). Trả "" nếu rỗng.
    /// </summary>
    public static string FormatChapterScope(IReadOnlyList<int>? chapters)
    {
        if (chapters == null || chapters.Count == 0)
            return "";

        var sorted = chapters.Distinct().Where(n => n > 0).OrderBy(n => n).ToList();
        if (sorted.Count == 0) return "";

        var parts = new List<string>();
        int runStart = sorted[0];
        int runEnd = sorted[0];

        for (int i = 1; i < sorted.Count; i++)
        {
            if (sorted[i] == runEnd + 1)
            {
                runEnd = sorted[i];
            }
            else
            {
                AppendRun(parts, runStart, runEnd);
                runStart = sorted[i];
                runEnd = sorted[i];
            }
        }
        AppendRun(parts, runStart, runEnd);

        return $"chương {string.Join(", ", parts)}";
    }

    private static void AppendRun(List<string> parts, int start, int end)
    {
        int len = end - start + 1;
        if (len >= 3)
            parts.Add($"{start}-{end}");
        else if (len == 2)
        {
            parts.Add(start.ToString());
            parts.Add(end.ToString());
        }
        else
            parts.Add(start.ToString());
    }

    /// <summary>
    /// Quyết định cho phạm vi chương cụ thể (hoặc toàn sách nếu ChapterInput trống).
    /// Khi người dùng giới hạn chương, chỉ đếm số MP3 nằm trong phạm vi đó; nếu 0 MP3 trong phạm vi -> chạy thẳng không hỏi.
    /// </summary>
    public static AudioGenerationPlan DecideAudioGenerationForScope(
        int totalBookMp3Count,
        int totalBookExpectedChapters,
        string? chapterInput,
        IReadOnlySet<int>? existingMp3ChapterNumbers,
        bool isAdvancedMode = false,
        bool userForceFlag = false)
    {
        var selected = ParseChapterNumbers(chapterInput);
        if (selected.Count == 0)
            return DecideAudioGeneration(totalBookMp3Count, totalBookExpectedChapters, isAdvancedMode, userForceFlag);

        int scopedExisting = 0;
        if (existingMp3ChapterNumbers != null)
        {
            foreach (var ch in selected)
            {
                if (existingMp3ChapterNumbers.Contains(ch))
                    scopedExisting++;
            }
        }

        string scopeLabel = FormatChapterScope(selected);
        var plan = DecideAudioGeneration(scopedExisting, selected.Count, isAdvancedMode, userForceFlag);
        return plan with { ChapterScopeDescription = scopeLabel };
    }

    /// <summary>
    /// Quyết định có cần hiện hộp thoại xác nhận trước khi tạo audio hay không và cờ force mặc định.
    /// - Sách (hoặc phạm vi) 0 MP3: chạy thẳng, không hỏi, force=false.
    /// - Đã có MP3: ở chế độ Cơ bản luôn hỏi (3 lựa chọn); ở chế độ Nâng cao hỏi khi bật --force,
    ///   còn nếu --force TẮT thì chạy thẳng ở chế độ chỉ tạo thiếu (force=false).
    /// </summary>
    public static AudioGenerationPlan DecideAudioGeneration(
        int existingMp3Count,
        int expectedTotalChapters,
        bool isAdvancedMode = false,
        bool userForceFlag = false)
    {
        int mp3 = Math.Max(0, existingMp3Count);
        int total = Math.Max(0, expectedTotalChapters);

        if (mp3 <= 0)
        {
            return new AudioGenerationPlan(
                StartMode: AudioGenerationStartMode.RunDirect,
                Force: false,
                CanCreateMissingOnly: false,
                CanOverwriteAll: false,
                ExistingMp3Count: 0,
                ExpectedTotalChapters: total,
                MissingChaptersCount: total,
                DefaultChoice: AudioGenerationChoice.MissingOnly);
        }

        bool canMissing = total <= 0 || mp3 < total;
        int missing = total > mp3 ? total - mp3 : 0;

        if (isAdvancedMode && !userForceFlag)
        {
            return new AudioGenerationPlan(
                StartMode: AudioGenerationStartMode.RunDirect,
                Force: false,
                CanCreateMissingOnly: canMissing,
                CanOverwriteAll: false,
                ExistingMp3Count: mp3,
                ExpectedTotalChapters: total,
                MissingChaptersCount: missing,
                DefaultChoice: AudioGenerationChoice.MissingOnly);
        }

        return new AudioGenerationPlan(
            StartMode: AudioGenerationStartMode.AskConfirmation,
            Force: false,
            CanCreateMissingOnly: canMissing,
            CanOverwriteAll: true,
            ExistingMp3Count: mp3,
            ExpectedTotalChapters: total,
            MissingChaptersCount: missing,
            DefaultChoice: canMissing ? AudioGenerationChoice.MissingOnly : AudioGenerationChoice.Cancel);
    }

    /// <summary>
    /// Chuyển lựa chọn từ hộp thoại xác nhận sang cặp (ShouldRun, Force).
    /// Bắt buộc overwriteConfirmed=true mới cho phép Force=true.
    /// </summary>
    public static (bool ShouldRun, bool Force) ResolveDialogSelection(
        AudioGenerationPlan plan,
        AudioGenerationChoice choice,
        bool overwriteConfirmed)
    {
        return choice switch
        {
            AudioGenerationChoice.MissingOnly when plan.CanCreateMissingOnly => (true, false),
            AudioGenerationChoice.OverwriteAll when plan.CanOverwriteAll && overwriteConfirmed => (true, true),
            _ => (false, false)
        };
    }

    public static string BuildDialogHeadingText(AudioGenerationPlan plan)
    {
        string countLabel = plan.ExpectedTotalChapters > 0 && plan.ExistingMp3Count <= plan.ExpectedTotalChapters
            ? $"{plan.ExistingMp3Count}/{plan.ExpectedTotalChapters}"
            : $"{plan.ExistingMp3Count}";

        bool hasScope = !string.IsNullOrWhiteSpace(plan.ChapterScopeDescription);
        string prefix = hasScope ? $"Phạm vi {plan.ChapterScopeDescription}" : "Sách";

        return plan.CanCreateMissingOnly
            ? $"{prefix} đã có {countLabel} chương Audio (thiếu {plan.MissingChaptersCount})"
            : $"{prefix} đã có đủ {countLabel} chương Audio";
    }

    public static string BuildOverwriteWarningText(AudioGenerationPlan plan)
    {
        string countLabel = plan.ExpectedTotalChapters > 0 && plan.ExistingMp3Count <= plan.ExpectedTotalChapters
            ? $"{plan.ExistingMp3Count}/{plan.ExpectedTotalChapters}"
            : $"{plan.ExistingMp3Count}";

        if (!string.IsNullOrWhiteSpace(plan.ChapterScopeDescription))
        {
            return $"Phạm vi {plan.ChapterScopeDescription} đã có {countLabel} chương audio. " +
                   $"Tạo lại sẽ GHI ĐÈ {plan.ChapterScopeDescription} và có thể mất nhiều thời gian. " +
                   "Nếu dừng giữa chừng, sách sẽ lẫn giọng cũ và mới.";
        }

        return $"Sách này đã có {countLabel} chương audio. Tạo lại sẽ GHI ĐÈ toàn bộ và có thể mất nhiều giờ. " +
               "Nếu dừng giữa chừng, sách sẽ lẫn giọng cũ và mới.";
    }

    public static string BuildOverwriteButtonText(AudioGenerationPlan plan)
    {
        return !string.IsNullOrWhiteSpace(plan.ChapterScopeDescription)
            ? $"Tạo lại {plan.ChapterScopeDescription} (ghi đè)"
            : "Tạo lại toàn bộ (ghi đè)";
    }

    public static string BuildOverwriteCheckboxText(AudioGenerationPlan plan)
    {
        return !string.IsNullOrWhiteSpace(plan.ChapterScopeDescription)
            ? $"Tôi hiểu rủi ro ghi đè {plan.ChapterScopeDescription} và chấp nhận mất các file MP3 cũ"
            : "Tôi hiểu rủi ro ghi đè toàn bộ và chấp nhận mất các file MP3 cũ";
    }

    public static string BuildExecutionModeLogText(bool effectiveForce, string? chapterScopeDescription = null)
    {
        if (!effectiveForce)
            return "  Chế độ: giữ nguyên chương đã có, chỉ tạo thiếu";

        return !string.IsNullOrWhiteSpace(chapterScopeDescription)
            ? $"  Chế độ: GHI ĐÈ {chapterScopeDescription}"
            : "  Chế độ: GHI ĐÈ toàn bộ";
    }

    /// <summary>
    /// Dòng trạng thái nhỏ dưới nút "Tạo audio" ở chế độ Cơ bản (dùng cùng số liệu Audio N/M).
    /// </summary>
    public static string FormatBasicActionHint(int existingMp3Count, int expectedTotalChapters)
    {
        int mp3 = Math.Max(0, existingMp3Count);
        int total = Math.Max(0, expectedTotalChapters);

        if (mp3 <= 0)
        {
            return total > 0
                ? $"Sẽ tạo mới toàn bộ {total} chương"
                : "Sẽ tạo mới toàn bộ chương";
        }

        if (total > 0)
        {
            if (mp3 < total)
                return $"Sẽ tạo {total - mp3} chương còn thiếu";
            return "Đã đủ chương";
        }

        return "Đã có audio — hỏi trước khi tạo";
    }

    /// <summary>
    /// Quét toàn bộ MP3 hiện có + sidecar chXX.chunks.json tương ứng trong thư mục audiobook của sách.
    /// </summary>
    public static SidecarVoiceScanResult ScanExistingAudio(string? bookFolderPath)
    {
        var voices = new List<string>();
        var seenVoices = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var chapterNumbers = new HashSet<int>();
        int mp3Count = 0;
        int withSidecarVoice = 0;
        int missingSidecarVoice = 0;

        if (string.IsNullOrWhiteSpace(bookFolderPath))
            return new SidecarVoiceScanResult(0, 0, 0, voices, chapterNumbers);

        var audioDir = Path.Combine(ReaderAudioHelper.ResolveBookRootFolder(bookFolderPath), "audiobook");
        if (!Directory.Exists(audioDir))
            return new SidecarVoiceScanResult(0, 0, 0, voices, chapterNumbers);

        try
        {
            var mp3Files = Directory.GetFiles(audioDir, "*.mp3")
                .OrderBy(f => f, StringComparer.OrdinalIgnoreCase)
                .ToList();

            mp3Count = mp3Files.Count;

            foreach (var mp3 in mp3Files)
            {
                var baseName = Path.GetFileNameWithoutExtension(mp3);
                var m = ChapterMp3Regex().Match(baseName);
                if (m.Success && int.TryParse(m.Groups[1].Value, out int chNum))
                    chapterNumbers.Add(chNum);

                var sidecarPath = Path.Combine(audioDir, $"{baseName}.chunks.json");
                string? voiceVal = TryReadVoiceFromSidecar(sidecarPath);
                if (!string.IsNullOrWhiteSpace(voiceVal))
                {
                    withSidecarVoice++;
                    if (seenVoices.Add(voiceVal))
                        voices.Add(voiceVal);
                }
                else
                {
                    missingSidecarVoice++;
                }
            }

            // Đọc thêm sidecar mồ côi nếu chưa gặp MP3 (hiếm nhưng giữ tương thích)
            foreach (var sc in Directory.GetFiles(audioDir, "*.chunks.json").OrderBy(f => f, StringComparer.OrdinalIgnoreCase))
            {
                var v = TryReadVoiceFromSidecar(sc);
                if (!string.IsNullOrWhiteSpace(v) && seenVoices.Add(v))
                    voices.Add(v);
            }
        }
        catch { }

        return new SidecarVoiceScanResult(mp3Count, withSidecarVoice, missingSidecarVoice, voices, chapterNumbers);
    }

    private static string? TryReadVoiceFromSidecar(string sidecarPath)
    {
        if (!File.Exists(sidecarPath)) return null;
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(sidecarPath));
            if (doc.RootElement.TryGetProperty("voice", out var v) && v.ValueKind == JsonValueKind.String)
            {
                var val = v.GetString()?.Trim();
                return string.IsNullOrWhiteSpace(val) ? null : val;
            }
        }
        catch { }
        return null;
    }

    /// <summary>
    /// Đọc danh sách tên giọng ("voice") đã dùng trong các file sidecar chXX.chunks.json của sách (nếu có).
    /// </summary>
    public static List<string> DetectExistingSidecarVoices(string? bookFolderPath) =>
        ScanExistingAudio(bookFolderPath).Voices.ToList();

    /// <summary>
    /// Có cần bật hộp thoại cảnh báo lẫn giọng khi người dùng chọn "Chỉ tạo các chương còn thiếu" hay không.
    /// Đúng khi có chương cũ thiếu sidecar giọng HOẶC có giọng cũ khác với giọng đang chọn.
    /// </summary>
    public static bool ShouldConfirmMissingOnlyVoiceRisk(SidecarVoiceScanResult scan, string? targetVoice)
    {
        if (scan.ExistingMp3Count <= 0)
            return false;
        if (scan.MissingVoiceSidecarCount > 0)
            return true;
        if (string.IsNullOrWhiteSpace(targetVoice) || scan.Voices.Count == 0)
            return false;

        var target = targetVoice.Trim();
        return scan.Voices.Any(v => !string.Equals(v, target, StringComparison.OrdinalIgnoreCase));
    }

    /// <summary>
    /// Tạo thông điệp cảnh báo/so sánh giọng cho cả 4 trường hợp:
    /// 0 sidecar, một phần sidecar, đủ sidecar cùng giọng, đủ sidecar khác giọng.
    /// </summary>
    public static string? BuildVoiceMismatchNotice(
        string? targetVoice,
        IReadOnlyList<string>? existingSidecarVoices,
        int existingMp3Count = -1,
        int missingSidecarCount = -1)
    {
        if (string.IsNullOrWhiteSpace(targetVoice))
            return null;

        var target = targetVoice.Trim();
        var voices = existingSidecarVoices ?? Array.Empty<string>();
        int missing = missingSidecarCount;

        // Suy ra missing nếu người gọi truyền existingMp3Count nhưng chưa truyền missingSidecarCount
        if (missing < 0 && existingMp3Count > 0 && voices.Count == 0)
            missing = existingMp3Count;

        // Trường hợp 1: Có MP3 cũ nhưng 0 sidecar giọng đọc
        if (voices.Count == 0)
        {
            if (existingMp3Count > 0)
                return $"⚠️ {existingMp3Count} chương cũ không có thông tin giọng đọc, có thể khác giọng {target}. Nếu chỉ tạo thiếu, sách có thể bị lẫn giọng.";
            return null;
        }

        var joined = string.Join(", ", voices);
        bool differs = voices.Any(v => !string.Equals(v, target, StringComparison.OrdinalIgnoreCase));

        // Trường hợp 2: Chỉ có một phần sidecar (vẫn còn chương cũ thiếu thông tin giọng)
        if (missing > 0)
        {
            if (differs)
            {
                return $"⚠️ Giọng sẽ dùng ({target}) KHÁC giọng đã dùng ở các chương có thông tin ({joined}); " +
                       $"ngoài ra còn {missing} chương cũ không có thông tin giọng đọc, có thể khác giọng {target}.";
            }
            return $"⚠️ {missing} chương cũ không có thông tin giọng đọc, có thể khác giọng {target} " +
                   $"(các chương có thông tin đang dùng: {joined}).";
        }

        // Trường hợp 3 & 4: Đủ sidecar -> so sánh cùng giọng / khác giọng
        return differs
            ? $"⚠️ Giọng sẽ dùng ({target}) KHÁC giọng đã dùng ở các chương cũ ({joined}). Nếu chỉ tạo thiếu hoặc dừng giữa chừng, sách sẽ bị lẫn 2 giọng!"
            : $"Giọng sẽ dùng ({target}) trùng khớp với giọng đã tạo ở các chương cũ ({joined}).";
    }

    public static string? BuildVoiceMismatchNotice(string? targetVoice, SidecarVoiceScanResult scan) =>
        BuildVoiceMismatchNotice(targetVoice, scan.Voices, scan.ExistingMp3Count, scan.MissingVoiceSidecarCount);
}
