using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;

namespace TranslateBook.ViewModels;

/// <summary>Một đoạn ứng viên do `manage_voice.py extract --auto-best` sinh thử.</summary>
public sealed class VoiceCandidate
{
    public string Label { get; init; } = "";
    public string FilePath { get; init; } = "";
    public double StartSeconds { get; init; }
    public bool IsCurrent { get; init; }
    public string CurrentMark => IsCurrent ? " ✓ đang dùng" : "";
}

public partial class MainViewModel
{
    private static readonly Regex VoiceCandidateRegex =
        new(@"_cand_(\d+)_t(\d+)s\.mp3$", RegexOptions.IgnoreCase | RegexOptions.Compiled);

    public ObservableCollection<VoiceCandidate> VoiceCandidates { get; } = new();

    [ObservableProperty] private bool _hasVoiceCandidates;

    partial void OnSelectedVoiceChanged(string value) => RefreshVoiceCandidates();

    private string VoiceCandidatesDir => Path.Combine(_projectRoot, "output", "samples", "voice_candidates");

    private JsonElement? ReadVoiceMeta(string name)
    {
        try
        {
            var path = Path.Combine(_projectRoot, "core", "voices", $"{name}.json");
            if (!File.Exists(path)) return null;
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            return doc.RootElement.Clone();
        }
        catch { return null; }
    }

    private void RefreshVoiceCandidates()
    {
        VoiceCandidates.Clear();
        var name = SelectedVoice;
        if (string.IsNullOrWhiteSpace(name) || !Directory.Exists(VoiceCandidatesDir))
        {
            HasVoiceCandidates = false;
            return;
        }

        double currentStart = -1;
        var meta = ReadVoiceMeta(name);
        if (meta is { } m && m.TryGetProperty("start_time", out var st) && st.TryGetDouble(out var d))
            currentStart = d;

        var items = new List<(int idx, double start, string path)>();
        foreach (var file in Directory.EnumerateFiles(VoiceCandidatesDir, $"{name}_cand_*.mp3"))
        {
            var mt = VoiceCandidateRegex.Match(file);
            if (!mt.Success) continue;
            // Tránh nhầm giọng có tên là tiền tố của tên khác (vd van_tinh vs van_tinh_v2)
            var fileName = Path.GetFileName(file);
            if (!fileName.StartsWith(name + "_cand_", StringComparison.OrdinalIgnoreCase)) continue;
            items.Add((int.Parse(mt.Groups[1].Value), double.Parse(mt.Groups[2].Value), file));
        }

        // Chỉ giữ lần clone gần nhất (các file trong vòng 30 phút quanh file mới nhất)
        if (items.Count > 0)
        {
            var newest = items.Max(i => File.GetLastWriteTimeUtc(i.path));
            items = items.Where(i => (newest - File.GetLastWriteTimeUtc(i.path)).TotalMinutes <= 30).ToList();
        }

        foreach (var (idx, start, path) in items.OrderBy(i => i.idx))
        {
            var ts = TimeSpan.FromSeconds(start);
            var time = ts.TotalHours >= 1 ? ts.ToString(@"h\:mm\:ss") : ts.ToString(@"m\:ss");
            VoiceCandidates.Add(new VoiceCandidate
            {
                Label = $"Đoạn {idx} · {time}",
                FilePath = path,
                StartSeconds = start,
                IsCurrent = Math.Abs(start - currentStart) < 1.0,
            });
        }
        HasVoiceCandidates = VoiceCandidates.Count > 0;
    }

    [RelayCommand]
    private void PlayVoiceCandidate(VoiceCandidate? cand)
    {
        if (cand == null || !File.Exists(cand.FilePath)) return;
        try
        {
            Process.Start(new ProcessStartInfo { FileName = cand.FilePath, UseShellExecute = true });
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi] Không thể mở trình phát: {ex.Message}", "error");
        }
    }

    [RelayCommand]
    private async Task UseVoiceCandidateAsync(VoiceCandidate? cand)
    {
        if (cand == null || string.IsNullOrWhiteSpace(SelectedVoice)) return;
        if (IsVoiceBusy || _currentCts != null)
        {
            AppendLog("Đang có thao tác khác chạy, vui lòng đợi hoặc nhấn Hủy.", "warning");
            return;
        }

        var name = SelectedVoice;
        var meta = ReadVoiceMeta(name);
        string source = "", gender = "", description = "";
        double duration = 8;
        bool separated = false;
        if (meta is { } m)
        {
            if (m.TryGetProperty("source_file", out var sf)) source = sf.GetString() ?? "";
            if (m.TryGetProperty("gender", out var g)) gender = g.GetString() ?? "";
            if (m.TryGetProperty("description", out var ds)) description = ds.GetString() ?? "";
            if (m.TryGetProperty("duration", out var du) && du.TryGetDouble(out var dd) && dd >= 3) duration = dd;
            if (m.TryGetProperty("separated", out var sp)) separated = !string.IsNullOrEmpty(sp.GetString());
        }
        if (!Path.IsPathRooted(source)) source = Path.Combine(_projectRoot, source);
        if (!File.Exists(source))
        {
            AppendLog($"[Lỗi] Không tìm thấy file nguồn gốc của giọng '{name}': {source}", "error");
            return;
        }

        IsVoiceBusy = true;
        _currentCts = new CancellationTokenSource();
        var ct = _currentCts.Token;
        AppendLog($"Dùng {cand.Label} làm mẫu giọng '{name}'...");
        try
        {
            var args = new List<string>
            {
                "extract", "--name", name, "--source", source,
                "--start", cand.StartSeconds.ToString("0.##", System.Globalization.CultureInfo.InvariantCulture),
                "--duration", duration.ToString("0.##", System.Globalization.CultureInfo.InvariantCulture),
            };
            if (separated) args.Add("--separate");
            if (!string.IsNullOrWhiteSpace(gender)) { args.Add("--gender"); args.Add(gender); }
            if (!string.IsNullOrWhiteSpace(description)) { args.Add("--description"); args.Add(description); }

            var ok = await _pipeline.RunManageVoiceAsync(args, ct);
            if (ok)
            {
                AppendLog($"Đã đổi mẫu giọng '{name}' sang {cand.Label}.");
                await LoadVoicesAsync();
                RefreshVoiceCandidates();
            }
            else AppendLog("[Lỗi] Đổi mẫu giọng thất bại", "error");
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi] {ex.Message}", "error");
        }
        finally
        {
            IsVoiceBusy = false;
            _currentCts = null;
        }
    }

    // === Đổi tên / xoá giọng ===
    [ObservableProperty] private bool _isRenamingVoice;
    [ObservableProperty] private string _renameVoiceText = "";

    [RelayCommand]
    private void BeginRenameVoice()
    {
        if (string.IsNullOrWhiteSpace(SelectedVoice)) return;
        RenameVoiceText = SelectedVoice;
        IsRenamingVoice = true;
    }

    [RelayCommand]
    private void CancelRenameVoice() => IsRenamingVoice = false;

    [RelayCommand]
    private async Task ConfirmRenameVoiceAsync()
    {
        var oldName = SelectedVoice;
        var newName = (RenameVoiceText ?? "").Trim();
        if (string.IsNullOrWhiteSpace(oldName) || string.IsNullOrEmpty(newName)) return;
        if (IsVoiceBusy || _currentCts != null)
        {
            AppendLog("Đang có thao tác khác chạy, vui lòng đợi hoặc nhấn Hủy.", "warning");
            return;
        }

        IsVoiceBusy = true;
        _currentCts = new CancellationTokenSource();
        try
        {
            var ok = await _pipeline.RunManageVoiceAsync(new[] { "rename", oldName, newName }, _currentCts.Token);
            if (ok)
            {
                // Tên thật sau khi script chuẩn hoá (chữ thường, bỏ ký tự đặc biệt)
                // Giống manage_voice._sanitize_name: bỏ dấu tiếng Việt trước khi thay ký tự lạ
                var folded = new string(newName.ToLowerInvariant().Replace('đ', 'd').Normalize(System.Text.NormalizationForm.FormD)
                    .Where(c => System.Globalization.CharUnicodeInfo.GetUnicodeCategory(c) != System.Globalization.UnicodeCategory.NonSpacingMark)
                    .ToArray());
                var finalName = System.Text.RegularExpressions.Regex.Replace(
                    System.Text.RegularExpressions.Regex.Replace(folded, "[^a-z0-9_-]", "_"), "_+", "_").Trim('_');
                IsRenamingVoice = false;
                SelectedVoice = "";
                await LoadVoicesAsync();
                if (VoiceList.Contains(finalName)) SelectedVoice = finalName;
                AppendLog($"Đã đổi tên giọng: {oldName} → {finalName}");
            }
            else AppendLog("[Lỗi] Đổi tên giọng thất bại (tên trùng hoặc không hợp lệ?)", "error");
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi] {ex.Message}", "error");
        }
        finally
        {
            IsVoiceBusy = false;
            _currentCts = null;
        }
    }

    [RelayCommand]
    private async Task DeleteVoiceAsync()
    {
        var name = SelectedVoice;
        if (string.IsNullOrWhiteSpace(name)) return;
        if (IsVoiceBusy || _currentCts != null)
        {
            AppendLog("Đang có thao tác khác chạy, vui lòng đợi hoặc nhấn Hủy.", "warning");
            return;
        }
        if (string.Equals(name, ActiveVoiceName, StringComparison.OrdinalIgnoreCase))
        {
            AppendLog($"Không xoá được '{name}' vì đang là giọng chính. Hãy đặt giọng khác làm giọng chính trước.", "warning");
            return;
        }

        var confirm = System.Windows.MessageBox.Show(
            $"Xoá giọng '{name}'?\n\nSẽ xoá file mẫu (.wav, .json) và các đoạn nghe thử của giọng này. Không hoàn tác được.",
            "Xoá giọng", System.Windows.MessageBoxButton.YesNo, System.Windows.MessageBoxImage.Warning);
        if (confirm != System.Windows.MessageBoxResult.Yes) return;

        IsVoiceBusy = true;
        _currentCts = new CancellationTokenSource();
        try
        {
            var ok = await _pipeline.RunManageVoiceAsync(new[] { "delete", name }, _currentCts.Token);
            if (ok)
            {
                IsRenamingVoice = false;
                SelectedVoice = "";
                await LoadVoicesAsync();
                AppendLog($"Đã xoá giọng: {name}");
            }
            else AppendLog("[Lỗi] Xoá giọng thất bại", "error");
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi] {ex.Message}", "error");
        }
        finally
        {
            IsVoiceBusy = false;
            _currentCts = null;
        }
    }
}
