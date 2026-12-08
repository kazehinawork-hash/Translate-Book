using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text.Json;
using TranslateBook.Models;

namespace TranslateBook.Services;

public sealed class VoiceProfile
{
    public string Name { get; set; } = "";
    public string Description { get; set; } = "";
    public string Gender { get; set; } = "";
    public string SourceFile { get; set; } = "";
    public bool Clean { get; set; }
    public string Separated { get; set; } = "";
    public double? AutoBestScore { get; set; }
    public double? SpkSim { get; set; }
    public double? TestCer { get; set; }
    public bool? Recommended { get; set; }
    public bool IsActive { get; set; }
    public string MetadataPath { get; set; } = "";

    public bool HasQualityMetrics => AutoBestScore.HasValue || SpkSim.HasValue || TestCer.HasValue;

    public string GenderLabel => Gender.Trim().ToLowerInvariant() switch
    {
        "female" => "Nữ",
        "male" => "Nam",
        _ => ""
    };

    public string SourceShortName => string.IsNullOrWhiteSpace(SourceFile)
        ? ""
        : Path.GetFileName(SourceFile.Replace('\\', Path.DirectorySeparatorChar));
}

public sealed record VoiceRecommendationResult(
    VoiceProfile? Voice,
    string Reason,
    IReadOnlyList<VoiceProfile> RankedVoices);

/// <summary>
/// Đọc metadata giọng nói trong core/voices/ và chấm điểm chọn giọng khuyên dùng (pure logic).
/// </summary>
public static class VoiceRecommender
{
    public static List<VoiceProfile> LoadProfilesFromDirectory(string voicesDir)
    {
        var byName = new Dictionary<string, VoiceProfile>(StringComparer.OrdinalIgnoreCase);
        if (string.IsNullOrWhiteSpace(voicesDir) || !Directory.Exists(voicesDir))
            return new List<VoiceProfile>();

        string activeName = "";
        var activeJson = Path.Combine(voicesDir, "active.json");
        if (File.Exists(activeJson))
        {
            var act = TryParseVoiceJson(activeJson);
            if (act != null && !string.IsNullOrWhiteSpace(act.Name))
            {
                activeName = act.Name;
                act.IsActive = true;
                byName[act.Name] = act;
            }
        }

        // Các file <name>.json ở gốc core/voices/ (loại trừ active.json đã xử lý ở trên)
        foreach (var file in Directory.EnumerateFiles(voicesDir, "*.json").OrderBy(f => f, StringComparer.OrdinalIgnoreCase))
        {
            if (string.Equals(Path.GetFileName(file), "active.json", StringComparison.OrdinalIgnoreCase))
                continue;

            var prof = TryParseVoiceJson(file);
            if (prof == null) continue;
            if (string.IsNullOrWhiteSpace(prof.Name))
                prof.Name = Path.GetFileNameWithoutExtension(file);

            if (string.Equals(prof.Name, activeName, StringComparison.OrdinalIgnoreCase))
                prof.IsActive = true;

            // Ưu tiên bản metadata chi tiết hơn (nhiều thông tin clean/metrics hơn) nếu trùng tên
            if (!byName.TryGetValue(prof.Name, out var existing) || ScoreCompleteness(prof) >= ScoreCompleteness(existing))
            {
                if (existing?.IsActive == true)
                    prof.IsActive = true;
                byName[prof.Name] = prof;
            }
        }

        // Tương thích ngược nếu có thư mục con <name>/metadata.json
        foreach (var dir in Directory.EnumerateDirectories(voicesDir).OrderBy(d => d, StringComparer.OrdinalIgnoreCase))
        {
            var meta = Path.Combine(dir, "metadata.json");
            if (!File.Exists(meta)) continue;
            var prof = TryParseVoiceJson(meta);
            if (prof == null) continue;
            if (string.IsNullOrWhiteSpace(prof.Name))
                prof.Name = Path.GetFileName(dir);

            if (string.Equals(prof.Name, activeName, StringComparison.OrdinalIgnoreCase))
                prof.IsActive = true;

            if (!byName.TryGetValue(prof.Name, out var existing) || ScoreCompleteness(prof) > ScoreCompleteness(existing))
            {
                if (existing?.IsActive == true)
                    prof.IsActive = true;
                byName[prof.Name] = prof;
            }
        }

        return byName.Values.ToList();
    }

    public static VoiceProfile? TryParseVoiceJson(string jsonPath)
    {
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(jsonPath));
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return null;

            return new VoiceProfile
            {
                Name = GetString(root, "name"),
                Description = GetString(root, "description"),
                Gender = GetString(root, "gender"),
                SourceFile = GetString(root, "source_file"),
                Clean = GetBool(root, "clean") ?? false,
                Separated = GetString(root, "separated"),
                AutoBestScore = GetDouble(root, "auto_best_score"),
                SpkSim = GetDouble(root, "spk_sim"),
                TestCer = GetDouble(root, "test_cer"),
                Recommended = GetBool(root, "recommended"),
                MetadataPath = jsonPath
            };
        }
        catch
        {
            return null;
        }
    }

    /// <summary>
    /// Chấm điểm thuần:
    /// 1. Ghi đè thủ công ("recommended": true) ưu tiên tuyệt đối.
    /// 2. Ưu tiên giọng có clean=true (hoặc đã separated).
    /// 3. Ưu tiên giọng có số đo chất lượng (auto_best_score, spk_sim cao, test_cer thấp).
    /// 4. Giọng không có metadata chất lượng xếp cuối.
    /// </summary>
    public static VoiceRecommendationResult Recommend(IEnumerable<VoiceProfile> profiles)
    {
        var list = (profiles ?? Enumerable.Empty<VoiceProfile>())
            .Where(p => p != null && !string.IsNullOrWhiteSpace(p.Name))
            .ToList();

        if (list.Count == 0)
            return new VoiceRecommendationResult(null, "Chưa có giọng — chuyển sang Nâng cao để tạo giọng từ audio mẫu", list);

        var ranked = list
            .OrderByDescending(p => p.Recommended == true ? 1 : 0)
            .ThenByDescending(p => (p.Clean || !string.IsNullOrWhiteSpace(p.Separated)) ? 1 : 0)
            .ThenByDescending(p => p.HasQualityMetrics ? 1 : 0)
            .ThenByDescending(ComputeNumericScore)
            .ThenByDescending(p => ScoreCompleteness(p))
            .ThenBy(p => p.Name, StringComparer.OrdinalIgnoreCase)
            .ToList();

        var best = ranked[0];
        var reason = BuildReason(best);
        return new VoiceRecommendationResult(best, reason, ranked);
    }

    public static string BuildReason(VoiceProfile voice)
    {
        var parts = new List<string>();
        if (voice.Recommended == true)
            parts.Add("Được đánh dấu khuyên dùng");
        if (voice.Clean || !string.IsNullOrWhiteSpace(voice.Separated))
            parts.Add("Đã tách nền sạch");
        if (voice.SpkSim.HasValue)
            parts.Add($"độ giống {voice.SpkSim.Value.ToString("0.00", CultureInfo.InvariantCulture)}");
        else if (voice.AutoBestScore.HasValue)
            parts.Add($"điểm {voice.AutoBestScore.Value.ToString("0.00", CultureInfo.InvariantCulture)}");
        if (voice.TestCer.HasValue)
            parts.Add($"CER {Math.Round(voice.TestCer.Value * 100):0}%");

        if (parts.Count == 0)
        {
            return voice.HasQualityMetrics
                ? "Có thông số kiểm thử"
                : "Chưa có tách nền hay số đo chất lượng";
        }

        // Viết hoa chữ đầu sau khi ghép
        var joined = string.Join(", ", parts);
        return char.ToUpper(joined[0]) + joined[1..];
    }

    public static string BuildFriendlySummary(VoiceProfile voice)
    {
        var segments = new List<string>();
        if (!string.IsNullOrWhiteSpace(voice.GenderLabel))
            segments.Add(voice.GenderLabel);
        if (!string.IsNullOrWhiteSpace(voice.SourceShortName))
            segments.Add($"Nguồn: {voice.SourceShortName}");
        else if (!string.IsNullOrWhiteSpace(voice.Description))
            segments.Add(voice.Description);

        var reason = BuildReason(voice);
        if (!string.IsNullOrWhiteSpace(reason))
            segments.Add(reason);

        return string.Join(" · ", segments);
    }

    private static double ComputeNumericScore(VoiceProfile p)
    {
        double score = 0;
        if (p.AutoBestScore.HasValue)
            score += p.AutoBestScore.Value * 10.0;
        if (p.SpkSim.HasValue)
            score += p.SpkSim.Value * 5.0;
        if (p.TestCer.HasValue)
            score += (1.0 - Math.Clamp(p.TestCer.Value, 0.0, 1.0)) * 4.0;
        return score;
    }

    private static int ScoreCompleteness(VoiceProfile p)
    {
        int s = 0;
        if (p.Recommended == true) s += 100;
        if (p.Clean) s += 10;
        if (!string.IsNullOrWhiteSpace(p.Separated)) s += 5;
        if (p.AutoBestScore.HasValue) s += 3;
        if (p.SpkSim.HasValue) s += 3;
        if (p.TestCer.HasValue) s += 3;
        if (!string.IsNullOrWhiteSpace(p.Description)) s += 1;
        return s;
    }

    private static string GetString(JsonElement el, string prop)
        => el.TryGetProperty(prop, out var v) && v.ValueKind == JsonValueKind.String ? (v.GetString()?.Trim() ?? "") : "";

    private static bool? GetBool(JsonElement el, string prop)
        => el.TryGetProperty(prop, out var v) && (v.ValueKind == JsonValueKind.True || v.ValueKind == JsonValueKind.False)
            ? v.GetBoolean()
            : null;

    private static double? GetDouble(JsonElement el, string prop)
        => el.TryGetProperty(prop, out var v) && v.ValueKind == JsonValueKind.Number && v.TryGetDouble(out var d)
            ? d
            : null;
}

/// <summary>
/// Quản lý 3 preset chất lượng cho chế độ Cơ bản mà không làm mất giá trị tuỳ chỉnh ở chế độ Nâng cao.
/// </summary>
public static class AudioQualityPresetHelper
{
    public const string Standard = "standard";
    public const string Fast = "fast";
    public const string High = "high";
    public const string Custom = "custom";

    public static void ApplyPreset(string presetKey, AudioSettings settings)
    {
        if (settings == null) return;
        switch (presetKey?.Trim().ToLowerInvariant())
        {
            case Fast:
                settings.BatchSize = 32;
                settings.Temperature = 0.3;
                settings.TopK = 10;
                settings.Bitrate = "96k";
                settings.MusicAuto = false;
                settings.MusicVolume = 0.0;
                settings.ReadTitles = true;
                settings.RefDenoise = "auto";
                settings.AsrCheck = false;
                settings.QualityPreset = Fast;
                break;

            case High:
                settings.BatchSize = 32;
                settings.Temperature = 0.25;
                settings.TopK = 8;
                settings.Bitrate = "192k";
                settings.MusicAuto = true;
                settings.MusicVolume = 0.15;
                settings.ReadTitles = true;
                settings.RefDenoise = "auto";
                settings.AsrCheck = true;
                settings.AsrCerMax = 0.12;
                settings.AsrRetries = 2;
                settings.QualityPreset = High;
                break;

            case Standard:
            default:
                // Chuẩn dự án (VieNeu 3.8.6): giữ nguyên 100% thông số đang chạy tốt
                settings.BatchSize = 32;
                settings.Temperature = 0.3;
                settings.TopK = 10;
                settings.Bitrate = "128k";
                settings.MusicAuto = true;
                settings.MusicVolume = 0.15;
                settings.ReadTitles = true;
                settings.RefDenoise = "auto";
                settings.AsrCheck = false;
                settings.AsrCerMax = 0.15;
                settings.AsrRetries = 2;
                settings.QualityPreset = Standard;
                break;
        }
    }

    public static string DetectPreset(AudioSettings s)
    {
        if (s == null) return Standard;

        bool sameBase = s.BatchSize == 32 && s.ReadTitles
            && string.Equals(s.RefDenoise, "auto", StringComparison.OrdinalIgnoreCase);

        if (sameBase
            && Math.Abs(s.Temperature - 0.3) < 0.01
            && s.TopK == 10
            && string.Equals(s.Bitrate, "128k", StringComparison.OrdinalIgnoreCase)
            && s.MusicAuto
            && Math.Abs(s.MusicVolume - 0.15) < 0.01
            && !s.AsrCheck)
            return Standard;

        if (sameBase
            && Math.Abs(s.Temperature - 0.3) < 0.01
            && s.TopK == 10
            && string.Equals(s.Bitrate, "96k", StringComparison.OrdinalIgnoreCase)
            && !s.MusicAuto
            && !s.AsrCheck)
            return Fast;

        if (sameBase
            && Math.Abs(s.Temperature - 0.25) < 0.01
            && s.TopK == 8
            && string.Equals(s.Bitrate, "192k", StringComparison.OrdinalIgnoreCase)
            && s.MusicAuto
            && Math.Abs(s.MusicVolume - 0.15) < 0.01
            && s.AsrCheck)
            return High;

        return Custom;
    }

    public static string GetPresetDisplayName(string? presetKey) => presetKey?.Trim().ToLowerInvariant() switch
    {
        Standard => "Chuẩn (khuyên dùng)",
        Fast => "Nhanh",
        High => "Chất lượng cao",
        Custom => "Tuỳ chỉnh",
        _ => "Chuẩn (khuyên dùng)"
    };
}
