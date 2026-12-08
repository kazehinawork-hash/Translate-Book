using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Globalization;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using TranslateBook.Services;
using Wpf.Ui.Controls;

namespace TranslateBook.Views.Controls;

public partial class BookAudioBar : UserControl
{
    private AudioPlayerService _service = AudioPlayerService.Instance;
    private AudioBookRequest? _localRequest;
    private List<AudioTrackInfo> _localTracks = new();
    private IReadOnlyList<string> _tocTitles = Array.Empty<string>();
    private string _bookKey = "";
    private bool _isDraggingSlider;
    private bool _isSyncingUi;

    public event EventHandler? CreateAudioRequested;
    public event EventHandler<AudioTrackInfo>? TrackChanged;

    public bool HasAudio => _localTracks.Count > 0;
    public bool IsPlaying => IsBoundToSharedBook && _service.IsPlaying;
    private bool IsBoundToSharedBook => _service.IsSameBook(_bookKey);

    public BookAudioBar()
    {
        InitializeComponent();
    }

    public void Initialize(string bookKey, string bookFileOrFolderPath, IReadOnlyList<string>? tocTitles = null, bool autoPlay = false)
        => Initialize(bookKey, "", bookFileOrFolderPath, "", tocTitles, autoPlay, null);

    public void Initialize(
        string bookKey,
        string bookTitle,
        string bookFileOrFolderPath,
        string coverPath = "",
        IReadOnlyList<string>? tocTitles = null,
        bool autoPlay = false,
        AudioPlayerService? sharedService = null)
    {
        UnsubscribeService();
        if (sharedService != null)
            _service = sharedService;

        var rootFolder = ReaderAudioHelper.ResolveBookRootFolder(bookFileOrFolderPath);
        _bookKey = ReaderAudioHelper.BuildBookAudioKey(bookKey, bookFileOrFolderPath);
        _tocTitles = tocTitles ?? Array.Empty<string>();
        _localTracks = ReaderAudioHelper.LoadTracksForBook(bookFileOrFolderPath);

        string displayTitle = !string.IsNullOrWhiteSpace(bookTitle)
            ? bookTitle
            : Path.GetFileName(rootFolder);
        if (string.IsNullOrWhiteSpace(displayTitle))
            displayTitle = _bookKey;

        string epubPath = "";
        if (!string.IsNullOrEmpty(bookFileOrFolderPath) && bookFileOrFolderPath.EndsWith(".epub", StringComparison.OrdinalIgnoreCase))
            epubPath = bookFileOrFolderPath;
        else if (!string.IsNullOrEmpty(rootFolder) && Directory.Exists(rootFolder))
        {
            var foundEpubs = Directory.GetFiles(rootFolder, "*.epub");
            if (foundEpubs.Length > 0) epubPath = foundEpubs[0];
        }

        string mdPath = "";
        if (!string.IsNullOrEmpty(bookFileOrFolderPath) && bookFileOrFolderPath.EndsWith(".md", StringComparison.OrdinalIgnoreCase))
            mdPath = bookFileOrFolderPath;
        else if (!string.IsNullOrEmpty(rootFolder))
        {
            var viMd = Path.Combine(rootFolder, "final", "vi.md");
            var tamMd = Path.Combine(rootFolder, "final", "tamngu.md");
            if (File.Exists(viMd)) mdPath = viMd;
            else if (File.Exists(tamMd)) mdPath = tamMd;
        }

        _localRequest = new AudioBookRequest
        {
            BookKey = _bookKey,
            BookSlug = _bookKey,
            BookTitle = displayTitle,
            BookInitial = string.IsNullOrWhiteSpace(displayTitle) ? "?" : displayTitle[..1].ToUpperInvariant(),
            CoverPath = coverPath ?? "",
            BookFileOrFolderPath = !string.IsNullOrEmpty(rootFolder) ? rootFolder : bookFileOrFolderPath,
            EpubPath = epubPath,
            MdPath = mdPath,
            TocTitles = _tocTitles
        };

        if (_localTracks.Count == 0)
        {
            NoAudioPanel.Visibility = Visibility.Visible;
            PlayerPanel.Visibility = Visibility.Collapsed;
            return;
        }

        NoAudioPanel.Visibility = Visibility.Collapsed;
        PlayerPanel.Visibility = Visibility.Visible;

        _service.PropertyChanged += Service_PropertyChanged;
        _service.TrackChanged += Service_TrackChanged;

        if (_service.IsSameBook(_bookKey))
        {
            // Mở cửa sổ đọc cùng cuốn sách đang nghe: điều khiển chung AudioPlayerService, không tạo MediaPlayer thứ 2
            _service.UpdateBookMetadata(_localRequest);
            if (autoPlay && !_service.IsPlaying)
                _service.Play();
        }
        else if (!_service.HasActiveSession || !_service.IsPlaying || autoPlay)
        {
            // Chưa nghe gì, hoặc sách kia đang tạm dừng, hoặc user bấm yêu cầu phát ngay sách này -> nạp luôn vào dịch vụ chung
            _service.LoadOrResumeBook(_localRequest, autoPlay);
        }

        RefreshUiState();
    }

    public void UpdateTocTitles(IReadOnlyList<string> tocTitles)
    {
        _tocTitles = tocTitles ?? Array.Empty<string>();
        if (_localRequest != null)
        {
            _localRequest = new AudioBookRequest
            {
                BookKey = _localRequest.BookKey,
                BookSlug = _localRequest.BookSlug,
                BookTitle = _localRequest.BookTitle,
                BookInitial = _localRequest.BookInitial,
                CoverPath = _localRequest.CoverPath,
                BookFileOrFolderPath = _localRequest.BookFileOrFolderPath,
                EpubPath = _localRequest.EpubPath,
                MdPath = _localRequest.MdPath,
                TocTitles = _tocTitles
            };
        }

        if (IsBoundToSharedBook)
            _service.UpdateTocTitles(_tocTitles);
        else
            RefreshUiState();
    }

    public void SyncToChapter(string? chapterTitle, int? tocIndexHint = null)
    {
        if (_localTracks.Count == 0) return;
        EnsureBoundToSharedBook(autoPlay: _service.IsPlaying || IsBoundToSharedBook);
        _service.SyncToChapter(chapterTitle, tocIndexHint);
    }

    public bool HandleShortcutKey(Key key)
    {
        if (_localTracks.Count == 0) return false;

        switch (key)
        {
            case Key.Space:
                TogglePlayPause();
                return true;
            case Key.Left:
                SkipSeconds(-15);
                return true;
            case Key.Right:
                SkipSeconds(15);
                return true;
            default:
                return false;
        }
    }

    public void TogglePlayPause()
    {
        if (_localTracks.Count == 0) return;
        if (!IsBoundToSharedBook)
        {
            EnsureBoundToSharedBook(autoPlay: true);
            return;
        }
        _service.TogglePlayPause();
    }

    public void SkipSeconds(double delta)
    {
        if (_localTracks.Count == 0 || !IsBoundToSharedBook) return;
        _service.SkipSeconds(delta);
    }

    /// <summary>
    /// Đóng cửa sổ đọc CHỈ ngắt lắng nghe giao diện BookAudioBar — KHÔNG dừng AudioPlayerService để Mini-Player phát tiếp.
    /// </summary>
    public void Dispose()
    {
        UnsubscribeService();
    }

    private void UnsubscribeService()
    {
        _service.PropertyChanged -= Service_PropertyChanged;
        _service.TrackChanged -= Service_TrackChanged;
    }

    private void EnsureBoundToSharedBook(bool autoPlay)
    {
        if (_localRequest == null || IsBoundToSharedBook) return;
        _service.LoadOrResumeBook(_localRequest, autoPlay);
        RefreshUiState();
    }

    private void Service_PropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (!Dispatcher.CheckAccess())
        {
            Dispatcher.InvokeAsync(() => Service_PropertyChanged(sender, e));
            return;
        }

        if (!IsBoundToSharedBook)
        {
            if (e.PropertyName is nameof(AudioPlayerService.HasActiveSession)
                or nameof(AudioPlayerService.BookKey)
                or nameof(AudioPlayerService.BookTitle)
                or nameof(AudioPlayerService.IsPlaying))
            {
                RefreshUiState();
            }
            return;
        }

        switch (e.PropertyName)
        {
            case nameof(AudioPlayerService.IsPlaying):
                IconPlayPause.Symbol = _service.IsPlaying ? SymbolRegular.Pause24 : SymbolRegular.Play24;
                break;
            case nameof(AudioPlayerService.DurationSeconds):
                AudioSlider.Maximum = _service.DurationSeconds > 0 ? _service.DurationSeconds : 100;
                break;
            case nameof(AudioPlayerService.TotalTimeText):
                AudioTimeTotal.Text = _service.TotalTimeText;
                break;
            case nameof(AudioPlayerService.PositionSeconds):
                if (!_isDraggingSlider)
                {
                    _isSyncingUi = true;
                    AudioSlider.Value = Math.Clamp(_service.PositionSeconds, 0, AudioSlider.Maximum);
                    _isSyncingUi = false;
                }
                break;
            case nameof(AudioPlayerService.CurrentTimeText):
                if (!_isDraggingSlider)
                    AudioTimeCurrent.Text = _service.CurrentTimeText;
                break;
            case nameof(AudioPlayerService.CurrentChapterName):
                AudioChapterName.Text = _service.CurrentChapterName;
                break;
            case nameof(AudioPlayerService.TrackCounterText):
                AudioTrackCounter.Text = _service.TrackCounterText;
                break;
            case nameof(AudioPlayerService.SpeedRatio):
                SelectSpeedItem(_service.SpeedRatio);
                break;
            case nameof(AudioPlayerService.Volume):
                _isSyncingUi = true;
                VolumeSlider.Value = _service.Volume;
                _isSyncingUi = false;
                break;
            case nameof(AudioPlayerService.HasActiveSession):
            case nameof(AudioPlayerService.BookKey):
                RefreshUiState();
                break;
        }
    }

    private void Service_TrackChanged(object? sender, AudioTrackInfo track)
    {
        if (!IsBoundToSharedBook) return;
        TrackChanged?.Invoke(this, track);
    }

    private void RefreshUiState()
    {
        if (_localTracks.Count == 0) return;

        if (IsBoundToSharedBook)
        {
            OtherBookBanner.Visibility = Visibility.Collapsed;
            AudioChapterName.Text = _service.CurrentChapterName;
            AudioTrackCounter.Text = _service.TrackCounterText;
            AudioSlider.Minimum = 0;
            AudioSlider.Maximum = _service.DurationSeconds > 0 ? _service.DurationSeconds : 100;
            _isSyncingUi = true;
            AudioSlider.Value = Math.Clamp(_service.PositionSeconds, 0, AudioSlider.Maximum);
            VolumeSlider.Value = _service.Volume;
            _isSyncingUi = false;
            AudioTimeCurrent.Text = _service.CurrentTimeText;
            AudioTimeTotal.Text = _service.TotalTimeText;
            IconPlayPause.Symbol = _service.IsPlaying ? SymbolRegular.Pause24 : SymbolRegular.Play24;
            SelectSpeedItem(_service.SpeedRatio);
        }
        else
        {
            // Đang phát một cuốn khác trong Mini-Player
            if (_service.HasActiveSession)
            {
                OtherBookBanner.Visibility = Visibility.Visible;
                TxtOtherBookNotice.Text = $"🔊 Mini-Player đang phát: \"{_service.BookTitle}\"";
            }
            else
            {
                OtherBookBanner.Visibility = Visibility.Collapsed;
            }

            var bm = AudioBookmarkService.LoadBookmark(_bookKey);
            var (idx, pos, spd) = ReaderAudioHelper.SelectInitialTrack(_localTracks.Count, bm);
            var previewTrack = _localTracks[idx];
            AudioChapterName.Text = ReaderAudioHelper.ResolveTrackDisplayTitle(previewTrack, _tocTitles);
            AudioTrackCounter.Text = ReaderAudioHelper.FormatTrackCounter(previewTrack, _localTracks.Count);
            AudioSlider.Minimum = 0;
            AudioSlider.Maximum = 100;
            _isSyncingUi = true;
            AudioSlider.Value = pos;
            VolumeSlider.Value = _service.Volume;
            _isSyncingUi = false;
            AudioTimeCurrent.Text = ReaderAudioHelper.FormatDuration(pos);
            AudioTimeTotal.Text = "--:--";
            IconPlayPause.Symbol = SymbolRegular.Play24;
            SelectSpeedItem(spd);
        }
    }

    private void SelectSpeedItem(double speed)
    {
        if (CmbSpeed == null) return;
        _isSyncingUi = true;
        try
        {
            foreach (ComboBoxItem item in CmbSpeed.Items)
            {
                if (double.TryParse(item.Tag?.ToString(), NumberStyles.Float, CultureInfo.InvariantCulture, out double v)
                    && Math.Abs(v - speed) < 0.05)
                {
                    CmbSpeed.SelectedItem = item;
                    break;
                }
            }
        }
        finally
        {
            _isSyncingUi = false;
        }
    }

    private void BtnSwitchToThisBook_Click(object sender, RoutedEventArgs e)
    {
        EnsureBoundToSharedBook(autoPlay: true);
    }

    private void BtnPlayPause_Click(object sender, RoutedEventArgs e) => TogglePlayPause();
    private void BtnSkipBack_Click(object sender, RoutedEventArgs e) => SkipSeconds(-15);
    private void BtnSkipForward_Click(object sender, RoutedEventArgs e) => SkipSeconds(15);

    private void BtnPrev_Click(object sender, RoutedEventArgs e)
    {
        if (!IsBoundToSharedBook) EnsureBoundToSharedBook(autoPlay: false);
        _service.PreviousTrack();
    }

    private void BtnNext_Click(object sender, RoutedEventArgs e)
    {
        if (!IsBoundToSharedBook) EnsureBoundToSharedBook(autoPlay: false);
        _service.NextTrack();
    }

    private void AudioSlider_DragStarted(object sender, DragStartedEventArgs e)
    {
        _isDraggingSlider = true;
        if (IsBoundToSharedBook)
            _service.SetDraggingSlider(true);
    }

    private void AudioSlider_DragCompleted(object sender, DragCompletedEventArgs e)
    {
        _isDraggingSlider = false;
        if (IsBoundToSharedBook)
        {
            _service.SetDraggingSlider(false);
            _service.SeekTo(AudioSlider.Value);
        }
    }

    private void AudioSlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (_isSyncingUi) return;
        if (_isDraggingSlider)
            AudioTimeCurrent.Text = ReaderAudioHelper.FormatDuration(AudioSlider.Value);
    }

    private void VolumeSlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (_isSyncingUi || VolumeSlider == null) return;
        _service.SetVolume(VolumeSlider.Value);
    }

    private void CmbSpeed_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_isSyncingUi) return;
        if (CmbSpeed?.SelectedItem is ComboBoxItem item
            && double.TryParse(item.Tag?.ToString(), NumberStyles.Float, CultureInfo.InvariantCulture, out double speed))
        {
            if (IsBoundToSharedBook)
                _service.SetSpeedRatio(speed);
        }
    }

    private void BtnCreateAudio_Click(object sender, RoutedEventArgs e)
    {
        CreateAudioRequested?.Invoke(this, EventArgs.Empty);
    }
}
