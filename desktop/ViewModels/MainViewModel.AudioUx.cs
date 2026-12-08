using System;
using System.Collections.ObjectModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using TranslateBook.Models;
using TranslateBook.Services;
using TranslateBook.Views;

namespace TranslateBook.ViewModels;

public partial class MainViewModel
{
    private bool _isApplyingPreset;
    private bool _hasDetectedGpu = true;
    private string _detectedGpuName = "";

    public event Action<BookStatus?>? NavigateToAudiobookRequested;

    // === Chế độ Cơ bản / Nâng cao & Preset ===
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsAudioBasicMode))]
    [NotifyPropertyChangedFor(nameof(EffectiveAudioVoice))]
    [NotifyPropertyChangedFor(nameof(EffectiveAudioUseGpu))]
    private bool _isAudioAdvancedMode;

    public bool IsAudioBasicMode => !IsAudioAdvancedMode;

    partial void OnIsAudioAdvancedModeChanged(bool value)
    {
        SaveAudioConfigSafe();
    }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsPresetStandard))]
    [NotifyPropertyChangedFor(nameof(IsPresetFast))]
    [NotifyPropertyChangedFor(nameof(IsPresetHigh))]
    [NotifyPropertyChangedFor(nameof(IsPresetCustom))]
    [NotifyPropertyChangedFor(nameof(AudioQualityPresetLabel))]
    private string _audioQualityPreset = AudioQualityPresetHelper.Standard;

    public bool IsPresetStandard => AudioQualityPreset == AudioQualityPresetHelper.Standard;
    public bool IsPresetFast => AudioQualityPreset == AudioQualityPresetHelper.Fast;
    public bool IsPresetHigh => AudioQualityPreset == AudioQualityPresetHelper.High;
    public bool IsPresetCustom => AudioQualityPreset == AudioQualityPresetHelper.Custom;
    public string AudioQualityPresetLabel => AudioQualityPresetHelper.GetPresetDisplayName(AudioQualityPreset);

    // === Tự phát hiện GPU cho chế độ Cơ bản ===
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(ShowNoGpuNotice))]
    [NotifyPropertyChangedFor(nameof(EffectiveAudioUseGpu))]
    private bool _hasDetectedGpuFlag = true;

    public bool ShowNoGpuNotice => !HasDetectedGpuFlag;

    [ObservableProperty] private string _basicGpuStatusText = "Đang tự động dùng tăng tốc phần cứng (GPU)";

    // === Giọng khuyên dùng & lựa chọn ở chế độ Cơ bản ===
    public ObservableCollection<VoiceProfile> VoiceProfiles { get; } = new();

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasAnyVoices))]
    [NotifyPropertyChangedFor(nameof(HasNoVoices))]
    private int _voiceProfileCount;

    public bool HasAnyVoices => VoiceProfileCount > 0;
    public bool HasNoVoices => VoiceProfileCount == 0;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsBasicVoiceRecommended))]
    [NotifyPropertyChangedFor(nameof(EffectiveAudioVoice))]
    private string _recommendedVoiceName = "";

    [ObservableProperty] private string _recommendedVoiceSummary = "Đang quét danh sách giọng đọc...";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsBasicVoiceRecommended))]
    [NotifyPropertyChangedFor(nameof(BasicVoiceCardTitle))]
    [NotifyPropertyChangedFor(nameof(BasicVoiceCardSummary))]
    [NotifyPropertyChangedFor(nameof(EffectiveAudioVoice))]
    private string _basicSelectedVoice = "";

    [ObservableProperty] private bool _isChoosingOtherVoice;

    public bool IsBasicVoiceRecommended =>
        !string.IsNullOrWhiteSpace(RecommendedVoiceName)
        && string.Equals(BasicSelectedVoice, RecommendedVoiceName, StringComparison.OrdinalIgnoreCase);

    public string BasicVoiceCardTitle => !string.IsNullOrWhiteSpace(BasicSelectedVoice)
        ? BasicSelectedVoice
        : (!string.IsNullOrWhiteSpace(RecommendedVoiceName) ? RecommendedVoiceName : "Chưa có giọng đọc");

    public string BasicVoiceCardSummary
    {
        get
        {
            var prof = VoiceProfiles.FirstOrDefault(v =>
                string.Equals(v.Name, BasicSelectedVoice, StringComparison.OrdinalIgnoreCase));
            if (prof != null)
                return VoiceRecommender.BuildFriendlySummary(prof);
            return RecommendedVoiceSummary;
        }
    }

    public string EffectiveAudioVoice => IsAudioBasicMode
        ? (!string.IsNullOrWhiteSpace(BasicSelectedVoice) ? BasicSelectedVoice : SelectedVoice)
        : SelectedVoice;

    public bool EffectiveAudioUseGpu => IsAudioBasicMode ? _hasDetectedGpu : AudioUseGpu;

    [ObservableProperty] private BookStatus? _selectedAudioBook;

    partial void OnSelectedAudioBookChanged(BookStatus? value)
    {
        foreach (var b in OutputBooks)
            b.IsSelectedTarget = ReferenceEquals(b, value);
    }

    partial void OnBasicSelectedVoiceChanged(string value)
    {
        OnPropertyChanged(nameof(BasicVoiceCardTitle));
        OnPropertyChanged(nameof(BasicVoiceCardSummary));
    }

    [RelayCommand]
    private void SetAudioMode(string? mode)
    {
        IsAudioAdvancedMode = string.Equals(mode, "advanced", StringComparison.OrdinalIgnoreCase);
    }

    [RelayCommand]
    private void SwitchToAdvancedMode()
    {
        IsAudioAdvancedMode = true;
    }

    [RelayCommand]
    private void ToggleChooseOtherVoice()
    {
        IsChoosingOtherVoice = !IsChoosingOtherVoice;
    }

    [RelayCommand]
    private void SelectAudioPreset(string? presetKey)
    {
        if (string.IsNullOrWhiteSpace(presetKey)) return;

        var s = BuildCurrentAudioSettings();
        AudioQualityPresetHelper.ApplyPreset(presetKey, s);

        _isApplyingPreset = true;
        try
        {
            AudioBatchSize = s.BatchSize;
            AudioTemperature = s.Temperature;
            AudioTopK = s.TopK;
            AudioBitrate = s.Bitrate;
            AudioMusicAuto = s.MusicAuto;
            AudioMusicVolume = s.MusicVolume;
            AudioReadTitles = s.ReadTitles;
            AudioRefDenoise = s.RefDenoise;
            AudioAsrCheck = s.AsrCheck;
            AudioAsrCerMax = s.AsrCerMax;
            AudioAsrRetries = s.AsrRetries;
            AudioQualityPreset = s.QualityPreset;
        }
        finally
        {
            _isApplyingPreset = false;
        }

        SaveAudioConfigSafe();
        AppendLog($"Đã chọn mức chất lượng Audio: {AudioQualityPresetLabel}");
    }

    private AudioSettings BuildCurrentAudioSettings() => new()
    {
        UseGpu = AudioUseGpu,
        BatchSize = AudioBatchSize,
        Temperature = AudioTemperature,
        TopK = AudioTopK,
        Bitrate = AudioBitrate,
        ReadTitles = AudioReadTitles,
        MergeChapters = AudioMergeChapters,
        ForceRegenerate = AudioForceRegenerate,
        MusicAuto = AudioMusicAuto,
        MusicVolume = AudioMusicVolume,
        AsrCheck = AudioAsrCheck,
        AsrCerMax = AudioAsrCerMax,
        AsrRetries = AudioAsrRetries,
        RefDenoise = AudioRefDenoise,
        ModelDir = AudioModelDir,
        OutDir = AudioOutDir,
        IsAdvancedMode = IsAudioAdvancedMode,
        QualityPreset = AudioQualityPreset
    };

    private void OnAudioAdvancedSettingChanged()
    {
        if (_isLoadingAudioConfig || _isApplyingPreset) return;
        AudioQualityPreset = AudioQualityPresetHelper.DetectPreset(BuildCurrentAudioSettings());
        SaveAudioConfigSafe();
    }

    private void UpdateVoiceRecommendationState(System.Collections.Generic.List<VoiceProfile> profiles)
    {
        var rec = VoiceRecommender.Recommend(profiles);
        VoiceProfiles.Clear();
        foreach (var p in rec.RankedVoices)
            VoiceProfiles.Add(p);

        VoiceProfileCount = VoiceProfiles.Count;
        RecommendedVoiceName = rec.Voice?.Name ?? "";
        RecommendedVoiceSummary = rec.Voice != null
            ? VoiceRecommender.BuildFriendlySummary(rec.Voice)
            : rec.Reason;

        // Ở chế độ Cơ bản mặc định chọn giọng khuyên dùng (không tự ghi đè core/voices/active.json)
        if (string.IsNullOrWhiteSpace(BasicSelectedVoice)
            || !VoiceProfiles.Any(v => string.Equals(v.Name, BasicSelectedVoice, StringComparison.OrdinalIgnoreCase)))
        {
            BasicSelectedVoice = RecommendedVoiceName;
        }

        OnPropertyChanged(nameof(BasicVoiceCardTitle));
        OnPropertyChanged(nameof(BasicVoiceCardSummary));
        OnPropertyChanged(nameof(IsBasicVoiceRecommended));
    }

    [RelayCommand]
    private async Task PreviewBasicVoiceAsync()
    {
        var voice = !string.IsNullOrWhiteSpace(BasicSelectedVoice) ? BasicSelectedVoice : RecommendedVoiceName;
        if (string.IsNullOrWhiteSpace(voice))
        {
            ShowSnackbarSafe("Chưa có giọng đọc nào. Hãy chuyển sang Nâng cao để tạo giọng mẫu.", isError: true);
            return;
        }

        // Ưu tiên phát ngay file nghe thử hoặc mẫu gốc nếu đã có sẵn
        var previewWav = Path.Combine(_projectRoot, "output", "voice_preview", $"preview_{voice}.wav");
        var refWav = Path.Combine(_projectRoot, "core", "voices", $"{voice}.wav");
        var existing = File.Exists(previewWav) ? previewWav : (File.Exists(refWav) ? refWav : "");
        if (!string.IsNullOrEmpty(existing))
        {
            try
            {
                Process.Start(new ProcessStartInfo { FileName = existing, UseShellExecute = true });
                AppendLog($"🔊 Đang phát mẫu giọng: {voice}");
                return;
            }
            catch (Exception ex)
            {
                AppendLog($"[Cảnh báo] Không mở được trình phát mẫu giọng: {ex.Message}", "warning");
            }
        }

        // Nếu chưa có WAV sẵn thì tạo qua PreviewVoiceAsync
        var prev = SelectedVoice;
        SelectedVoice = voice;
        try
        {
            await PreviewVoiceAsync();
        }
        finally
        {
            SelectedVoice = prev;
        }
    }

    /// <summary>
    /// Nút "Tạo audio" ở chế độ Cơ bản: sách 0 MP3 chạy thẳng (force=false),
    /// sách đã có MP3 luôn mở hộp thoại xác nhận 3 lựa chọn (không bao giờ ghi đè ngầm).
    /// </summary>
    [RelayCommand]
    private async Task CreateBasicAudioAsync(BookStatus? book)
    {
        if (book == null) return;
        await ExecuteAudiobookGenerationAsync(book, isAdvancedInvocation: false, userIntentForce: false);
    }

    [RelayCommand]
    private void NavigateToAudiobookForBook(BookStatus? book)
    {
        if (book != null)
        {
            SelectedAudioBook = null;
            SelectedAudioBook = book;
        }
        NavigateToAudiobookRequested?.Invoke(book);
    }

    [RelayCommand]
    private void ListenOrCreateAudio(BookStatus? book)
    {
        if (book == null) return;
        if (!book.HasAudio)
        {
            NavigateToAudiobookForBook(book);
            return;
        }

        var bookFolder = !string.IsNullOrWhiteSpace(book.FolderPath) && Directory.Exists(book.FolderPath)
            ? book.FolderPath
            : Path.Combine(_projectRoot, "output", "books", book.Title);

        var epubPath = FindPreviewEpub(bookFolder);
        var mdPath = ResolveBestMdPath(book, out _, out _);
        var key = ReaderAudioHelper.BuildBookAudioKey(book.Slug, bookFolder);

        var ok = AudioPlayerService.Instance.LoadOrResumeBook(new AudioBookRequest
        {
            BookKey = key,
            BookSlug = book.Slug,
            BookTitle = book.DisplayTitle,
            BookInitial = book.Initial,
            CoverPath = book.CoverPath ?? "",
            BookFileOrFolderPath = bookFolder,
            EpubPath = epubPath ?? "",
            MdPath = mdPath ?? ""
        }, autoPlay: true);

        if (ok)
        {
            AppendLog($"🎧 Đang phát trên Mini-Player: {book.DisplayTitle}");
        }
        else
        {
            var msg = $"Không tìm thấy file MP3 hợp lệ trong '{book.DisplayTitle}'.";
            AppendLog($"[Cảnh báo] {msg}", "warning");
            ShowSnackbarSafe(msg, isError: true);
        }
    }

    [RelayCommand]
    private void OpenMiniPlayerReader()
    {
        var svc = AudioPlayerService.Instance;
        if (!svc.HasActiveSession) return;

        var app = Application.Current;
        if (app == null) return;

        var book = OutputBooks.FirstOrDefault(b =>
            (!string.IsNullOrWhiteSpace(svc.BookSlug) && string.Equals(b.Slug, svc.BookSlug, StringComparison.OrdinalIgnoreCase))
            || (!string.IsNullOrWhiteSpace(svc.BookFileOrFolderPath) && string.Equals(b.FolderPath, svc.BookFileOrFolderPath, StringComparison.OrdinalIgnoreCase)));

        var epubPath = svc.EpubPath;
        if ((string.IsNullOrEmpty(epubPath) || !File.Exists(epubPath)) && !string.IsNullOrWhiteSpace(svc.BookFileOrFolderPath))
            epubPath = FindPreviewEpub(svc.BookFileOrFolderPath);

        if (!string.IsNullOrEmpty(epubPath) && File.Exists(epubPath))
        {
            app.Dispatcher.InvokeAsync(() =>
            {
                try
                {
                    var win = new EpubPreviewWindow(epubPath, autoStartAudio: false);
                    if (book != null)
                        win.RequestCreateAudio += (_, _) => NavigateToAudiobookForBook(book);
                    if (app.MainWindow != null) win.Owner = app.MainWindow;
                    win.Show();
                    AppendLog($"📖 Đang mở trình đọc EPUB (đồng bộ Mini-Player): {svc.BookTitle}");
                }
                catch (Exception ex)
                {
                    AppendLog($"[Lỗi] Mở trình đọc EPUB: {ex.Message}", "error");
                }
            });
            return;
        }

        if (book != null)
        {
            OpenMdPreviewForBook(book, autoStartAudio: false);
            return;
        }

        if (!string.IsNullOrEmpty(svc.MdPath) && File.Exists(svc.MdPath))
        {
            app.Dispatcher.InvokeAsync(() =>
            {
                try
                {
                    var win = new MdPreviewWindow(svc.MdPath, svc.BookTitle, svc.BookSlug, autoStartAudio: false);
                    if (app.MainWindow != null) win.Owner = app.MainWindow;
                    win.Show();
                }
                catch (Exception ex)
                {
                    AppendLog($"[Lỗi] Mở Trình đọc MD: {ex.Message}", "error");
                }
            });
        }
    }

    private void OpenMdPreviewForBook(BookStatus book, bool autoStartAudio)
    {
        var app = Application.Current;
        if (app == null) return;

        string mdPath = ResolveBestMdPath(book, out string srcText, out string pinyinText);
        if (string.IsNullOrEmpty(mdPath) || !File.Exists(mdPath))
        {
            var msg = $"Chưa có bản dịch cho cuốn '{book.DisplayTitle}'. Hãy dịch trước khi đọc.";
            AppendLog($"[Thông báo] {msg}", "warning");
            ShowSnackbarSafe(msg, isError: true);
            return;
        }

        app.Dispatcher.InvokeAsync(() =>
        {
            try
            {
                var window = new MdPreviewWindow(mdPath, book.DisplayTitle, book.Slug, autoStartAudio: autoStartAudio);
                window.RequestCreateAudio += (_, _) => NavigateToAudiobookForBook(book);
                if (app.MainWindow != null) window.Owner = app.MainWindow;
                if (!string.IsNullOrEmpty(srcText))
                    window.SetSourceContent(srcText, pinyinText);
                window.Show();
                AppendLog(autoStartAudio
                    ? $"🎧 Đang mở trình nghe & đọc sách: {book.DisplayTitle}"
                    : $"👁️ Đang mở Trình đọc E-Reader cho cuốn: {book.DisplayTitle}");
            }
            catch (Exception ex)
            {
                AppendLog($"[Lỗi] Mở Trình đọc: {ex.Message}", "error");
            }
        });
    }

    private string ResolveBestMdPath(BookStatus book, out string srcText, out string pinyinText)
    {
        srcText = "";
        pinyinText = "";
        string mdPath = "";

        var possibleDirs = new[]
        {
            Path.Combine(_projectRoot, "output", "books", book.Title, "final"),
            Path.Combine(_projectRoot, "output", "books", book.Slug, "final"),
            Path.Combine(_projectRoot, "output", "books", Path.GetFileNameWithoutExtension(book.FilePath ?? ""), "final")
        };

        foreach (var dir in possibleDirs)
        {
            if (string.IsNullOrWhiteSpace(dir)) continue;
            var viMd = Path.Combine(dir, "vi.md");
            var tamnguMd = Path.Combine(dir, "tamngu.md");
            if (File.Exists(viMd)) { mdPath = viMd; break; }
            if (File.Exists(tamnguMd)) { mdPath = tamnguMd; break; }
        }

        if (string.IsNullOrEmpty(mdPath))
        {
            var qaViMd = Path.Combine(_projectRoot, "working", "qa", book.Slug, "vi_only.md");
            var rawMd = Path.Combine(_projectRoot, "working", "extracted", book.Slug, "raw.md");
            var samplePreviewMd = Path.Combine(_projectRoot, "output", "samples", $"{book.Slug}_preview.md");
            if (File.Exists(qaViMd)) mdPath = qaViMd;
            else if (File.Exists(samplePreviewMd)) mdPath = samplePreviewMd;
            else if (File.Exists(rawMd)) mdPath = rawMd;
        }

        var progressDir = Path.Combine(_projectRoot, "working", "progress", book.Slug);
        if (Directory.Exists(progressDir))
        {
            try
            {
                var pFiles = Directory.GetFiles(progressDir, "chunk_*.json").OrderBy(x => x).ToList();
                var sList = new System.Collections.Generic.List<string>();
                var pList = new System.Collections.Generic.List<string>();
                var vList = new System.Collections.Generic.List<string>();
                foreach (var pf in pFiles)
                {
                    using var doc = System.Text.Json.JsonDocument.Parse(File.ReadAllText(pf));
                    if (doc.RootElement.TryGetProperty("original_text", out var ot) && !string.IsNullOrEmpty(ot.GetString()))
                        sList.Add(ot.GetString()!);
                    else if (doc.RootElement.TryGetProperty("source_text", out var st) && !string.IsNullOrEmpty(st.GetString()))
                        sList.Add(st.GetString()!);

                    if (doc.RootElement.TryGetProperty("pinyin_text", out var pt) && !string.IsNullOrEmpty(pt.GetString()))
                        pList.Add(pt.GetString()!);

                    if (doc.RootElement.TryGetProperty("translated_text", out var tt) && !string.IsNullOrEmpty(tt.GetString()))
                        vList.Add(tt.GetString()!);
                }
                srcText = string.Join("\n\n", sList);
                pinyinText = string.Join("\n\n", pList);

                if (string.IsNullOrEmpty(mdPath) && vList.Count > 0)
                {
                    var tempDir = Path.Combine(_projectRoot, "working", "qa", book.Slug);
                    Directory.CreateDirectory(tempDir);
                    mdPath = Path.Combine(tempDir, "preview_combined.md");
                    File.WriteAllText(mdPath, string.Join("\n\n", vList), new System.Text.UTF8Encoding(false));
                }
            }
            catch (Exception ex) { LogSwallowed("ResolveBestMdPath.ReadChunks", ex, warn: true, AppendLog); }
        }

        return mdPath;
    }
}
