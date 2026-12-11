using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using TranslateBook.Models;
using TranslateBook.Services;

namespace TranslateBook.ViewModels;

public partial class MainViewModel
{
    public ObservableCollection<QaBookSummary> QaBooks { get; } = new();

    [ObservableProperty] private QaBookSummary? _selectedQaBook;
    [ObservableProperty] private QaChapterReport? _selectedQaChapter;
    [ObservableProperty] private bool _hasQaData;
    [ObservableProperty] private string _duplicateSummaryText = "Chưa có dữ liệu kiểm lặp. Bấm 'Kiểm khối lặp' để chạy.";
    [ObservableProperty] private string _duplicateDetailsText = "";
    [ObservableProperty] private bool _hasDuplicateDetails;
    [ObservableProperty] private string _qaPlayerStatus = "";
    [ObservableProperty] private bool _isQaPlaying;

    private Dictionary<string, DuplicateBookSummary> _duplicateMap = new(StringComparer.OrdinalIgnoreCase);
    private System.Windows.Media.MediaPlayer? _qaAudioPlayer;

    partial void OnSelectedQaBookChanged(QaBookSummary? value)
    {
        UpdateDuplicateSummaryForSelectedBook(value);
    }

    private void UpdateDuplicateSummaryForSelectedBook(QaBookSummary? book)
    {
        if (book == null)
        {
            DuplicateSummaryText = _duplicateMap.Count == 0
                ? "Chưa có báo cáo kiểm lặp (working/qa/duplicate_passages.md)."
                : $"Toàn kho có {_duplicateMap.Count} sách có khối lặp (>= 300 ký tự). Chọn 1 sách để xem chi tiết.";
            DuplicateDetailsText = "";
            HasDuplicateDetails = false;
            return;
        }

        if (_duplicateMap.TryGetValue(book.Slug, out var dup))
        {
            DuplicateSummaryText = $"⚠️ Phát hiện {dup.BlockCount} khối lặp ({dup.TotalChars:N0} ký tự, {dup.Chapters.Count} chương ảnh hưởng).";
            DuplicateDetailsText = dup.Chapters.Count > 0
                ? $"File: {dup.FilePath}\nChương bị ảnh hưởng ({dup.Chapters.Count}):\n• " + string.Join("\n• ", dup.Chapters)
                : $"File: {dup.FilePath}\n(Mở working/qa/duplicate_passages.md để xem chi tiết từng đoạn.)";
            HasDuplicateDetails = true;
        }
        else
        {
            DuplicateSummaryText = $"✅ Không phát hiện khối lặp (>= 300 ký tự) trong bản dịch của '{book.Slug}'.";
            DuplicateDetailsText = "";
            HasDuplicateDetails = false;
        }
    }

    [RelayCommand]
    private async Task RefreshQualityDataAsync()
    {
        if (string.IsNullOrWhiteSpace(_projectRoot)) return;
        try
        {
            var prevSlug = SelectedQaBook?.Slug;
            var (books, dups) = await Task.Run(() =>
            {
                var qa = QaReportService.LoadAllBooksQa(_projectRoot);
                var dupMap = QaReportService.ParseDuplicatePassagesMd(_projectRoot);
                return (qa, dupMap);
            });

            _duplicateMap = dups;
            QaBooks.Clear();
            foreach (var b in books)
                QaBooks.Add(b);

            HasQaData = QaBooks.Count > 0;
            if (!string.IsNullOrEmpty(prevSlug))
                SelectedQaBook = QaBooks.FirstOrDefault(b => string.Equals(b.Slug, prevSlug, StringComparison.OrdinalIgnoreCase));
            SelectedQaBook ??= QaBooks.FirstOrDefault();

            UpdateDuplicateSummaryForSelectedBook(SelectedQaBook);
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi tải dữ liệu QA] {ex.Message}", "error");
        }
    }

    [RelayCommand]
    private async Task ScanAllQaAsync()
    {
        if (_currentCts != null)
        {
            AppendLog("Đang có thao tác khác chạy, vui lòng đợi hoặc nhấn Hủy.", "warning");
            return;
        }
        var confirm = MessageBox.Show(
            "Quét ASR QA cho TẤT CẢ sách đã có audiobook (faster-whisper, GPU)." + Environment.NewLine + Environment.NewLine +
            "⚠️ Có thể mất rất lâu (vài chục phút đến vài giờ tuỳ số sách)." + Environment.NewLine + Environment.NewLine +
            "Bạn có muốn tiếp tục không?",
            "Xác nhận quét toàn kho",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question);
        if (confirm != MessageBoxResult.Yes) return;

        IsQaBusy = true;
        BusyMessage = "Đang quét ASR QA toàn kho...";
        _currentCts = new CancellationTokenSource();
        var ct = _currentCts.Token;
        AppendLog("🔎 Bắt đầu quét ASR QA toàn kho (--scan-all --has-audio-only --gpu)");
        try
        {
            var ok = await _pipeline.RunAsrCheckAsync(new[] { "--scan-all", "--has-audio-only", "--gpu" }, ct);
            AppendLog(ok ? "✅ Quét ASR QA toàn kho hoàn tất" : "[Cảnh báo] Quét toàn kho kết thúc với mã lỗi",
                ok ? "info" : "warning");
            await RefreshQualityDataAsync();
        }
        catch (OperationCanceledException) { AppendLog("Đã hủy quét ASR QA toàn kho", "warning"); }
        catch (Exception ex) { AppendLog($"[Lỗi quét ASR QA] {ex.Message}", "error"); }
        finally
        {
            IsQaBusy = false;
            BusyMessage = "";
            _currentCts = null;
        }
    }

    [RelayCommand]
    private async Task ScanBookQaAsync(QaBookSummary? book)
    {
        book ??= SelectedQaBook;
        if (book == null) return;
        if (_currentCts != null)
        {
            AppendLog("Đang có thao tác khác chạy, vui lòng đợi hoặc nhấn Hủy.", "warning");
            return;
        }

        var confirm = MessageBox.Show(
            $"Quét ASR QA toàn bộ audiobook cho cuốn '{book.Title}' ({book.Slug}) dùng faster-whisper.\n\n" +
            "⚠️ Quá trình này tốn nhiều thời gian (có thể mất vài phút cho mỗi chương).\n\nBạn có muốn tiếp tục không?",
            "Xác nhận quét ASR QA",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question);
        if (confirm != MessageBoxResult.Yes) return;

        IsQaBusy = true;
        BusyMessage = $"Đang quét ASR QA: {book.Slug}...";
        _currentCts = new CancellationTokenSource();
        var ct = _currentCts.Token;

        AppendLog($"🔎 Bắt đầu quét ASR QA: {book.Slug} (--scan --gpu)");
        try
        {
            var ok = await _pipeline.RunAsrCheckAsync(new[] { "--slug", book.Slug, "--scan", "--gpu" }, ct);
            AppendLog(ok
                ? $"✅ Quét ASR QA hoàn tất: {book.Slug}"
                : $"[Cảnh báo] Quét ASR QA kết thúc với mã lỗi: {book.Slug}", ok ? "info" : "warning");
            await RefreshQualityDataAsync();
        }
        catch (OperationCanceledException)
        {
            AppendLog($"Đã hủy quét ASR QA: {book.Slug}", "warning");
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi quét ASR QA] {ex.Message}", "error");
        }
        finally
        {
            IsQaBusy = false;
            BusyMessage = "";
            _currentCts = null;
        }
    }

    [RelayCommand]
    private async Task ConfirmBookQaAsync(QaBookSummary? book)
    {
        book ??= SelectedQaBook;
        if (book == null) return;
        if (_currentCts != null)
        {
            AppendLog("Đang có thao tác khác chạy, vui lòng đợi hoặc nhấn Hủy.", "warning");
            return;
        }

        var confirm = MessageBox.Show(
            $"Chạy xác nhận cục bộ (--confirm-only --gpu) cho các đoạn lỗi nặng của '{book.Title}'?\n\n" +
            "⚠️ Quá trình này sẽ chạy Whisper trên các đoạn nghi vấn và có thể mất vài phút.",
            "Xác nhận chạy lại lượt kiểm",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question);
        if (confirm != MessageBoxResult.Yes) return;

        IsQaBusy = true;
        BusyMessage = $"Đang xác nhận lại lỗi QA: {book.Slug}...";
        _currentCts = new CancellationTokenSource();
        var ct = _currentCts.Token;

        AppendLog($"🔎 Bắt đầu xác nhận lại QA: {book.Slug} (--confirm-only --gpu)");
        try
        {
            var ok = await _pipeline.RunAsrCheckAsync(new[] { "--confirm-only", "--slug", book.Slug, "--gpu" }, ct);
            AppendLog(ok
                ? $"✅ Xác nhận lại QA hoàn tất: {book.Slug}"
                : $"[Cảnh báo] Xác nhận lại QA kết thúc với mã lỗi: {book.Slug}", ok ? "info" : "warning");
            await RefreshQualityDataAsync();
        }
        catch (OperationCanceledException)
        {
            AppendLog($"Đã hủy xác nhận lại QA: {book.Slug}", "warning");
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi xác nhận QA] {ex.Message}", "error");
        }
        finally
        {
            IsQaBusy = false;
            BusyMessage = "";
            _currentCts = null;
        }
    }

    [RelayCommand]
    private async Task CheckDuplicatesForBookAsync(QaBookSummary? book)
    {
        book ??= SelectedQaBook;
        if (_currentCts != null)
        {
            AppendLog("Đang có thao tác khác chạy, vui lòng đợi hoặc nhấn Hủy.", "warning");
            return;
        }

        IsQaBusy = true;
        BusyMessage = book != null
            ? $"Đang kiểm khối lặp: {book.Slug}..."
            : "Đang kiểm khối lặp toàn kho...";
        _currentCts = new CancellationTokenSource();
        var ct = _currentCts.Token;

        AppendLog(book != null
            ? $"🔍 Kiểm tra khối lặp (>= 300 ký tự): {book.Slug}"
            : "🔍 Kiểm tra khối lặp toàn kho (--all)");
        try
        {
            var ok = await _pipeline.RunDuplicateCheckAsync(book?.Slug, ct);
            AppendLog(ok ? "✅ Kiểm khối lặp hoàn tất." : "[Cảnh báo] Kiểm khối lặp trả về mã lỗi.", ok ? "info" : "warning");
            await RefreshQualityDataAsync();
            await LoadBooksAsync();
        }
        catch (OperationCanceledException)
        {
            AppendLog("Đã hủy kiểm khối lặp.", "warning");
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi kiểm khối lặp] {ex.Message}", "error");
        }
        finally
        {
            IsQaBusy = false;
            BusyMessage = "";
            _currentCts = null;
        }
    }

    [RelayCommand]
    private void OpenMp3AtTimestamp(QaChapterReport? chapter)
    {
        chapter ??= SelectedQaChapter;
        if (chapter == null) return;
        if (string.IsNullOrWhiteSpace(chapter.Mp3Path) || !File.Exists(chapter.Mp3Path))
        {
            AppendLog($"[Lỗi] Không tìm thấy file MP3: {chapter.Mp3Path}", "warning");
            ShowSnackbarSafe($"Không tìm thấy file MP3 cho {chapter.ChapterCode}", isError: true);
            return;
        }

        double seekSec = Math.Max(0, (chapter.WorstTimestampSeconds ?? 0) - 2.0);
        try
        {
            if (AudioPlayerService.Instance.IsPlaying)
                AudioPlayerService.Instance.Pause();

            _qaAudioPlayer ??= new System.Windows.Media.MediaPlayer();
            _qaAudioPlayer.Stop();
            _qaAudioPlayer.Open(new Uri(chapter.Mp3Path));
            _qaAudioPlayer.Position = TimeSpan.FromSeconds(seekSec);
            _qaAudioPlayer.Play();
            IsQaPlaying = true;
            var tsLabel = TimeSpan.FromSeconds(seekSec).ToString(@"mm\:ss");
            QaPlayerStatus = $"Đang phát {chapter.ChapterCode}.mp3 tại {tsLabel}";
            AppendLog($"🔊 Phát {chapter.ChapterCode}.mp3 tại {tsLabel} ({chapter.WorstReason})");
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi phát MP3 tích hợp] {ex.Message} — mở bằng trình phát mặc định.", "warning");
            try
            {
                Process.Start(new ProcessStartInfo { FileName = chapter.Mp3Path, UseShellExecute = true });
            }
            catch (Exception ex2)
            {
                AppendLog($"[Lỗi mở MP3] {ex2.Message}", "error");
            }
        }
    }

    [RelayCommand]
    private void StopQaAudioPlayer()
    {
        try
        {
            _qaAudioPlayer?.Stop();
            IsQaPlaying = false;
            QaPlayerStatus = "";
        }
        catch (Exception ex)
        {
            LogSwallowed("StopQaAudioPlayer", ex);
        }
    }

    [RelayCommand]
    private async Task RegenChapterFromQaAsync(QaChapterReport? chapter)
    {
        chapter ??= SelectedQaChapter;
        var book = SelectedQaBook;
        if (chapter == null || book == null) return;
        if (_currentCts != null)
        {
            AppendLog("Đang có thao tác khác chạy, vui lòng đợi hoặc nhấn Hủy.", "warning");
            return;
        }

        var confirm = MessageBox.Show(
            $"Tạo lại chương {chapter.Chapter} ({chapter.ChapterCode}) cho sách '{book.Title}' bằng --force?\n\n" +
            $"Lưu ý: File {chapter.ChapterCode}.mp3 cũ sẽ bị ghi đè.",
            "Xác nhận tạo lại chương",
            MessageBoxButton.YesNo,
            MessageBoxImage.Warning);
        if (confirm != MessageBoxResult.Yes) return;

        IsVoiceBusy = true;
        BusyMessage = $"Đang tạo lại {book.Slug} {chapter.ChapterCode}...";
        _currentCts = new CancellationTokenSource();
        var ct = _currentCts.Token;

        AppendLog($"🔄 Tạo lại chương {chapter.Chapter} cho {book.Slug} (--chapter {chapter.Chapter} --force)");
        try
        {
            var ok = await _pipeline.RunAudiobookAsync(
                book.Slug,
                AudioTemperature.ToString("0.0", CultureInfo.InvariantCulture),
                AudioTopK.ToString(CultureInfo.InvariantCulture),
                AudioBitrate,
                AudioReadTitles,
                merge: false,
                force: true,
                chapters: chapter.Chapter.ToString(CultureInfo.InvariantCulture),
                useGpu: EffectiveAudioUseGpu,
                batchSize: AudioBatchSize,
                musicAuto: AudioMusicAuto,
                musicVolume: AudioMusicVolume,
                isSample: false,
                sampleChars: 400,
                asrCheck: AudioAsrCheck,
                asrCerMax: AudioAsrCerMax,
                asrRetries: AudioAsrRetries,
                refDenoise: AudioRefDenoise,
                modelDir: IsModelDirSupported ? AudioModelDir : null,
                outDir: AudioOutDir,
                voice: EffectiveAudioVoice,
                ct: ct);

            AppendLog(ok
                ? $"✅ Tạo lại {chapter.ChapterCode} thành công."
                : $"[Lỗi] Tạo lại {chapter.ChapterCode} thất bại.", ok ? "info" : "error");
            await LoadBooksAsync();
        }
        catch (OperationCanceledException)
        {
            AppendLog($"Đã hủy tạo lại {chapter.ChapterCode}.", "warning");
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi tạo lại chương] {ex.Message}", "error");
        }
        finally
        {
            IsVoiceBusy = false;
            BusyMessage = "";
            _currentCts = null;
        }
    }

    [RelayCommand]
    private async Task FixMetadataMismatchAsync(BookStatus? book)
    {
        if (_currentCts != null)
        {
            AppendLog("Đang có thao tác khác chạy, vui lòng đợi hoặc nhấn Hủy.", "warning");
            return;
        }

        IsQaBusy = true;
        BusyMessage = "Đang kiểm tra metadata bị lệch...";
        _currentCts = new CancellationTokenSource();
        var ct = _currentCts.Token;
        var capturedLines = new List<string>();

        void Capture(string line)
        {
            lock (capturedLines) capturedLines.Add(line);
        }

        _pipeline.OutputReceived += Capture;
        try
        {
            await _pipeline.RunAsrCheckAsync(new[] { "--fix-metadata" }, ct);
        }
        catch (OperationCanceledException)
        {
            AppendLog("Đã hủy kiểm tra metadata.", "warning");
            return;
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi kiểm tra metadata] {ex.Message}", "error");
            return;
        }
        finally
        {
            _pipeline.OutputReceived -= Capture;
            IsQaBusy = false;
            BusyMessage = "";
            _currentCts = null;
        }

        string previewText;
        lock (capturedLines)
        {
            previewText = capturedLines.Count > 0
                ? string.Join("\n", capturedLines.TakeLast(25))
                : "Không phát hiện sách lệch metadata.";
        }

        var confirm = MessageBox.Show(
            $"Kết quả kiểm tra đồng bộ metadata (--fix-metadata):\n\n{previewText}\n\n" +
            "Bạn có muốn xác nhận ghi sửa has_audio vào metadata.json (--fix-metadata --yes) không?",
            "Xác nhận đồng bộ Metadata",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question);

        if (confirm != MessageBoxResult.Yes) return;

        IsQaBusy = true;
        BusyMessage = "Đang đồng bộ metadata.json...";
        _currentCts = new CancellationTokenSource();
        try
        {
            var ok = await _pipeline.RunAsrCheckAsync(new[] { "--fix-metadata", "--yes" }, _currentCts.Token);
            AppendLog(ok ? "✅ Đã đồng bộ metadata.json thành công." : "[Lỗi] Đồng bộ metadata thất bại.", ok ? "info" : "error");
            await LoadBooksAsync();
            await RefreshQualityDataAsync();
        }
        catch (Exception ex)
        {
            AppendLog($"[Lỗi đồng bộ metadata] {ex.Message}", "error");
        }
        finally
        {
            IsQaBusy = false;
            BusyMessage = "";
            _currentCts = null;
        }
    }
}
