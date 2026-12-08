using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Media;
using System.Windows.Threading;
using CommunityToolkit.Mvvm.ComponentModel;

namespace TranslateBook.Services;

public interface IMediaPlayerAdapter : IDisposable
{
    double Volume { get; set; }
    double SpeedRatio { get; set; }
    double PositionSeconds { get; set; }
    double? NaturalDurationSeconds { get; }

    event EventHandler? MediaOpened;
    event EventHandler? MediaEnded;
    event EventHandler<Exception?>? MediaFailed;

    void Open(Uri source);
    void Play();
    void Pause();
    void Stop();
    void Close();
}

public interface IBookmarkStore
{
    AudioPlaybackBookmark? Load(string bookKey);
    void Save(string bookKey, AudioPlaybackBookmark bookmark);
}

public sealed class JsonAudioBookmarkStore : IBookmarkStore
{
    private readonly string? _filePath;

    public JsonAudioBookmarkStore(string? filePath = null)
    {
        _filePath = filePath;
    }

    public AudioPlaybackBookmark? Load(string bookKey) =>
        AudioBookmarkService.LoadBookmark(bookKey, _filePath);

    public void Save(string bookKey, AudioPlaybackBookmark bookmark) =>
        AudioBookmarkService.SaveBookmark(bookKey, bookmark, _filePath);
}

public sealed class WpfMediaPlayerAdapter : IMediaPlayerAdapter
{
    private readonly MediaPlayer _player = new();

    public WpfMediaPlayerAdapter()
    {
        _player.MediaOpened += (s, e) => MediaOpened?.Invoke(this, EventArgs.Empty);
        _player.MediaEnded += (s, e) => MediaEnded?.Invoke(this, EventArgs.Empty);
        _player.MediaFailed += (s, e) => MediaFailed?.Invoke(this, e.ErrorException);
    }

    public double Volume
    {
        get => _player.Volume;
        set => _player.Volume = Math.Clamp(value, 0.0, 1.0);
    }

    public double SpeedRatio
    {
        get => _player.SpeedRatio;
        set => _player.SpeedRatio = Math.Clamp(value, 0.5, 2.5);
    }

    public double PositionSeconds
    {
        get => _player.Source != null ? _player.Position.TotalSeconds : 0;
        set
        {
            if (_player.Source != null)
                _player.Position = TimeSpan.FromSeconds(Math.Max(0, value));
        }
    }

    public double? NaturalDurationSeconds =>
        _player.NaturalDuration.HasTimeSpan
            ? _player.NaturalDuration.TimeSpan.TotalSeconds
            : null;

    public event EventHandler? MediaOpened;
    public event EventHandler? MediaEnded;
    public event EventHandler<Exception?>? MediaFailed;

    public void Open(Uri source) => _player.Open(source);
    public void Play() => _player.Play();
    public void Pause() => _player.Pause();
    public void Stop() => _player.Stop();
    public void Close() => _player.Close();

    public void Dispose()
    {
        try
        {
            _player.Stop();
            _player.Close();
        }
        catch { }
    }
}

public sealed class AudioBookRequest
{
    public string BookKey { get; init; } = "";
    public string BookSlug { get; init; } = "";
    public string BookTitle { get; init; } = "";
    public string BookInitial { get; init; } = "?";
    public string CoverPath { get; init; } = "";
    public string BookFileOrFolderPath { get; init; } = "";
    public string EpubPath { get; init; } = "";
    public string MdPath { get; init; } = "";
    public IReadOnlyList<string>? TocTitles { get; init; }
}

/// <summary>
/// Dịch vụ phát audiobook dùng chung (singleton trên UI thread) cho cả Mini-Player ở MainWindow
/// và thanh BookAudioBar bên trong EpubPreviewWindow / MdPreviewWindow.
/// </summary>
public sealed partial class AudioPlayerService : ObservableObject, IDisposable
{
    private static readonly Lazy<AudioPlayerService> LazyInstance =
        new(() => new AudioPlayerService());

    public static AudioPlayerService Instance => LazyInstance.Value;

    private readonly IMediaPlayerAdapter _player;
    private readonly IBookmarkStore _bookmarks;
    private readonly Func<string, bool> _fileExists;
    private readonly Func<string, List<AudioTrackInfo>> _trackLoader;
    private readonly Action<Action> _runOnUi;
    private readonly DispatcherTimer? _timer;

    private List<AudioTrackInfo> _tracks = new();
    private IReadOnlyList<string> _tocTitles = Array.Empty<string>();
    private double _pendingSeekSeconds;
    private bool _pendingAutoPlay;
    private bool _isDraggingSlider;
    private bool _isDisposed;
    private DateTime _lastBookmarkSaveUtc = DateTime.MinValue;

    public event EventHandler<AudioTrackInfo>? TrackChanged;
    public event EventHandler<string>? PlaybackWarning;

    [ObservableProperty] private bool _hasActiveSession;
    [ObservableProperty] private string _bookKey = "";
    [ObservableProperty] private string _bookSlug = "";
    [ObservableProperty] private string _bookTitle = "";
    [ObservableProperty] private string _bookInitial = "?";
    [ObservableProperty] private string _coverPath = "";
    [ObservableProperty] private string _bookFileOrFolderPath = "";
    [ObservableProperty] private string _epubPath = "";
    [ObservableProperty] private string _mdPath = "";
    [ObservableProperty] private int _currentTrackIndex = -1;
    [ObservableProperty] private int _totalTracks;
    [ObservableProperty] private AudioTrackInfo? _currentTrack;
    [ObservableProperty] private string _currentChapterName = "";
    [ObservableProperty] private string _trackCounterText = "";
    [ObservableProperty] private double _positionSeconds;
    [ObservableProperty] private double _durationSeconds;
    [ObservableProperty] private bool _hasDuration;
    [ObservableProperty] private string _currentTimeText = "00:00";
    [ObservableProperty] private string _totalTimeText = "--:--";
    [ObservableProperty] private bool _isPlaying;
    [ObservableProperty] private double _speedRatio = 1.0;
    [ObservableProperty] private double _volume = 0.8;
    [ObservableProperty] private string _statusNotice = "";

    public IReadOnlyList<AudioTrackInfo> Tracks => _tracks;
    public bool CanGoPrevious => HasActiveSession && CurrentTrackIndex > 0;
    public bool CanGoNext => HasActiveSession && CurrentTrackIndex >= 0 && CurrentTrackIndex < _tracks.Count - 1;

    public AudioPlayerService(
        IMediaPlayerAdapter? player = null,
        IBookmarkStore? bookmarks = null,
        Func<string, bool>? fileExists = null,
        Func<string, List<AudioTrackInfo>>? trackLoader = null,
        Action<Action>? runOnUi = null,
        bool enableTimer = true)
    {
        _player = player ?? new WpfMediaPlayerAdapter();
        _bookmarks = bookmarks ?? new JsonAudioBookmarkStore();
        _fileExists = fileExists ?? File.Exists;
        _trackLoader = trackLoader ?? ReaderAudioHelper.LoadTracksForBook;
        _runOnUi = runOnUi ?? DefaultRunOnUi;

        _player.MediaOpened += Player_MediaOpened;
        _player.MediaEnded += Player_MediaEnded;
        _player.MediaFailed += Player_MediaFailed;
        _player.Volume = Volume;
        _player.SpeedRatio = SpeedRatio;

        if (enableTimer)
        {
            _timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(400) };
            _timer.Tick += (_, _) => TickProgress(DateTime.UtcNow);
        }
    }

    public bool IsSameBook(string? bookKey)
    {
        if (!HasActiveSession || string.IsNullOrWhiteSpace(BookKey) || string.IsNullOrWhiteSpace(bookKey))
            return false;
        return string.Equals(BookKey.Trim(), bookKey.Trim(), StringComparison.OrdinalIgnoreCase);
    }

    /// <summary>
    /// Nạp sách vào dịch vụ dùng chung (hoặc giữ nguyên nếu đã nạp đúng cuốn này).
    /// </summary>
    public bool LoadOrResumeBook(AudioBookRequest request, bool autoPlay = true)
    {
        bool ok = false;
        RunOnUi(() => ok = LoadOrResumeBookCore(request, autoPlay));
        return ok;
    }

    private bool LoadOrResumeBookCore(AudioBookRequest request, bool autoPlay)
    {
        if (_isDisposed || request == null) return false;

        var key = ReaderAudioHelper.BuildBookAudioKey(
            string.IsNullOrWhiteSpace(request.BookKey) ? request.BookSlug : request.BookKey,
            request.BookFileOrFolderPath);
        if (string.IsNullOrWhiteSpace(key)) return false;

        // Nếu đang ở đúng cuốn sách này -> không làm gián đoạn MediaPlayer hiện tại
        if (IsSameBook(key) && _tracks.Count > 0)
        {
            UpdateBookMetadata(request);
            if (autoPlay && !IsPlaying)
                PlayCore();
            return true;
        }

        // Lưu bookmark của cuốn cũ trước khi chuyển cuốn mới (không để 2 nguồn phát cùng lúc)
        if (HasActiveSession)
            SaveBookmarkNow();

        var loadedTracks = _trackLoader(request.BookFileOrFolderPath);
        if (loadedTracks == null || loadedTracks.Count == 0)
            return false;

        StopPlaybackInternal(clearSession: false);

        _tracks = loadedTracks;
        _tocTitles = request.TocTitles ?? Array.Empty<string>();
        BookKey = key;
        BookSlug = string.IsNullOrWhiteSpace(request.BookSlug) ? key : request.BookSlug;
        BookTitle = string.IsNullOrWhiteSpace(request.BookTitle) ? key : request.BookTitle;
        BookInitial = string.IsNullOrWhiteSpace(request.BookInitial)
            ? BookTitle[..1].ToUpperInvariant()
            : request.BookInitial;
        CoverPath = request.CoverPath ?? "";
        BookFileOrFolderPath = request.BookFileOrFolderPath ?? "";
        EpubPath = request.EpubPath ?? "";
        MdPath = request.MdPath ?? "";
        TotalTracks = _tracks.Count;
        HasActiveSession = true;
        StatusNotice = "";

        var bookmark = _bookmarks.Load(BookKey);
        var (initialIdx, initialPos, initialSpeed) = ReaderAudioHelper.SelectInitialTrack(_tracks.Count, bookmark);
        SpeedRatio = initialSpeed;
        _player.SpeedRatio = SpeedRatio;
        _player.Volume = Volume;

        return LoadTrackCore(initialIdx, seekSeconds: initialPos, autoPlayTrack: autoPlay);
    }

    public void UpdateBookMetadata(AudioBookRequest request)
    {
        RunOnUi(() =>
        {
            if (request == null || !HasActiveSession) return;
            if (!string.IsNullOrWhiteSpace(request.BookTitle)) BookTitle = request.BookTitle;
            if (!string.IsNullOrWhiteSpace(request.BookInitial)) BookInitial = request.BookInitial;
            if (!string.IsNullOrWhiteSpace(request.CoverPath)) CoverPath = request.CoverPath;
            if (!string.IsNullOrWhiteSpace(request.BookFileOrFolderPath)) BookFileOrFolderPath = request.BookFileOrFolderPath;
            if (!string.IsNullOrWhiteSpace(request.EpubPath)) EpubPath = request.EpubPath;
            if (!string.IsNullOrWhiteSpace(request.MdPath)) MdPath = request.MdPath;
            if (request.TocTitles != null && request.TocTitles.Count > 0)
            {
                _tocTitles = request.TocTitles;
                if (CurrentTrack != null)
                    UpdateTrackLabels(CurrentTrack);
            }
        });
    }

    public void UpdateTocTitles(IReadOnlyList<string>? tocTitles)
    {
        RunOnUi(() =>
        {
            _tocTitles = tocTitles ?? Array.Empty<string>();
            if (CurrentTrack != null)
                UpdateTrackLabels(CurrentTrack);
        });
    }

    public void Play() => RunOnUi(PlayCore);

    private void PlayCore()
    {
        if (!HasActiveSession || _tracks.Count == 0) return;
        if (CurrentTrack == null || !_fileExists(CurrentTrack.FilePath))
        {
            int nextValid = FindNextExistingTrackIndex(Math.Max(0, CurrentTrackIndex));
            if (nextValid < 0)
            {
                HandleNoPlayableTracks("Không còn file audio hợp lệ để phát.");
                return;
            }
            LoadTrackCore(nextValid, seekSeconds: 0, autoPlayTrack: true);
            return;
        }

        try
        {
            _player.SpeedRatio = SpeedRatio;
            _player.Volume = Volume;
            _player.Play();
            _timer?.Start();
            IsPlaying = true;
            StatusNotice = "";
        }
        catch (Exception ex)
        {
            IsPlaying = false;
            NotifyWarning($"Không thể phát audio: {ex.Message}");
        }
    }

    public void Pause() => RunOnUi(PauseCore);

    private void PauseCore()
    {
        if (!HasActiveSession) return;
        try
        {
            _player.Pause();
            _timer?.Stop();
            IsPlaying = false;
            SaveBookmarkNow();
        }
        catch (Exception ex)
        {
            NotifyWarning($"Lỗi tạm dừng: {ex.Message}");
        }
    }

    public void TogglePlayPause() => RunOnUi(() =>
    {
        if (!HasActiveSession) return;
        if (IsPlaying) PauseCore();
        else PlayCore();
    });

    public void SkipSeconds(double delta) => RunOnUi(() =>
    {
        if (!HasActiveSession || !HasDuration || DurationSeconds <= 0) return;
        var target = Math.Clamp(_player.PositionSeconds + delta, 0, Math.Max(0, DurationSeconds - 0.3));
        _player.PositionSeconds = target;
        PositionSeconds = target;
        CurrentTimeText = ReaderAudioHelper.FormatDuration(target);
        SaveBookmarkNow();
    });

    public void SetDraggingSlider(bool isDragging) => RunOnUi(() => _isDraggingSlider = isDragging);

    public void PreviewDragPosition(double seconds) => RunOnUi(() =>
    {
        var clamped = Math.Max(0, seconds);
        PositionSeconds = clamped;
        CurrentTimeText = ReaderAudioHelper.FormatDuration(clamped);
    });

    public void SeekTo(double seconds) => RunOnUi(() =>
    {
        if (!HasActiveSession) return;
        double max = DurationSeconds > 0 ? Math.Max(0, DurationSeconds - 0.3) : Math.Max(0, seconds);
        var clamped = Math.Clamp(seconds, 0, max);
        if (HasDuration)
            _player.PositionSeconds = clamped;
        else
            _pendingSeekSeconds = clamped;

        PositionSeconds = clamped;
        CurrentTimeText = ReaderAudioHelper.FormatDuration(clamped);
        SaveBookmarkNow();
    });

    public void PreviousTrack() => RunOnUi(() =>
    {
        if (!HasActiveSession || CurrentTrackIndex <= 0) return;
        bool keepPlaying = IsPlaying;
        int requested = CurrentTrackIndex - 1;
        int target = FindPreviousExistingTrackIndex(requested);
        if (target < 0)
        {
            HandleNoPlayableTracks("Không còn file audio hợp lệ trước đó.");
            return;
        }
        if (target != requested)
            NotifyWarning($"Bỏ qua '{Path.GetFileName(_tracks[requested].FilePath)}' (không còn trên đĩa), chuyển sang '{Path.GetFileName(_tracks[target].FilePath)}'.");
        if (LoadTrackCore(target, seekSeconds: 0, autoPlayTrack: keepPlaying))
            TrackChanged?.Invoke(this, _tracks[target]);
    });

    public void NextTrack() => RunOnUi(() =>
    {
        if (!HasActiveSession || CurrentTrackIndex >= _tracks.Count - 1) return;
        bool keepPlaying = IsPlaying;
        int nextIdx = CurrentTrackIndex + 1;
        if (LoadTrackCore(nextIdx, seekSeconds: 0, autoPlayTrack: keepPlaying) && CurrentTrack != null)
            TrackChanged?.Invoke(this, CurrentTrack);
    });

    public void SyncToChapter(string? chapterTitle, int? tocIndexHint = null) => RunOnUi(() =>
    {
        if (!HasActiveSession || _tracks.Count == 0) return;
        int matched = ReaderAudioHelper.MatchTrackIndex(chapterTitle, tocIndexHint, _tracks);
        if (matched >= 0 && matched < _tracks.Count && matched != CurrentTrackIndex)
        {
            bool keepPlaying = IsPlaying;
            if (LoadTrackCore(matched, seekSeconds: 0, autoPlayTrack: keepPlaying))
                TrackChanged?.Invoke(this, _tracks[matched]);
        }
    });

    public void SetSpeedRatio(double speed) => RunOnUi(() =>
    {
        var clamped = Math.Clamp(speed, 0.5, 2.5);
        if (Math.Abs(SpeedRatio - clamped) < 0.01) return;
        SpeedRatio = clamped;
        _player.SpeedRatio = clamped;
        if (HasActiveSession)
            SaveBookmarkNow();
    });

    public void SetVolume(double volume) => RunOnUi(() =>
    {
        var clamped = Math.Clamp(volume, 0.0, 1.0);
        Volume = clamped;
        _player.Volume = clamped;
    });

    public void StopAndCloseSession() => RunOnUi(() =>
    {
        if (HasActiveSession)
            SaveBookmarkNow();
        StopPlaybackInternal(clearSession: true);
    });

    public void StopAndHideIfBook(string? slug, string? folderPath = null) => RunOnUi(() =>
    {
        if (!HasActiveSession) return;
        bool slugMatch = !string.IsNullOrWhiteSpace(slug) &&
                         (string.Equals(BookKey, slug.Trim(), StringComparison.OrdinalIgnoreCase) ||
                          string.Equals(BookSlug, slug.Trim(), StringComparison.OrdinalIgnoreCase));
        bool pathMatch = !string.IsNullOrWhiteSpace(folderPath) &&
                         !string.IsNullOrWhiteSpace(BookFileOrFolderPath) &&
                         string.Equals(
                             Path.GetFullPath(BookFileOrFolderPath.TrimEnd(Path.DirectorySeparatorChar)),
                             Path.GetFullPath(folderPath.TrimEnd(Path.DirectorySeparatorChar)),
                             StringComparison.OrdinalIgnoreCase);

        if (slugMatch || pathMatch)
        {
            StopPlaybackInternal(clearSession: true);
        }
    });

    public void Shutdown() => RunOnUi(() =>
    {
        if (HasActiveSession)
            SaveBookmarkNow();
        StopPlaybackInternal(clearSession: true);
    });

    public void TickProgress(DateTime utcNow)
    {
        if (!HasActiveSession || _isDraggingSlider) return;
        if (!HasDuration) return;

        var pos = _player.PositionSeconds;
        PositionSeconds = pos;
        CurrentTimeText = ReaderAudioHelper.FormatDuration(pos);

        if (IsPlaying && (utcNow - _lastBookmarkSaveUtc).TotalSeconds >= 3.0)
            SaveBookmarkNow(utcNow);
    }

    private bool LoadTrackCore(int index, double seekSeconds, bool autoPlayTrack)
    {
        if (index < 0 || index >= _tracks.Count) return false;

        int resolvedIndex = index;
        if (!_fileExists(_tracks[resolvedIndex].FilePath))
        {
            var missingName = Path.GetFileName(_tracks[resolvedIndex].FilePath);
            resolvedIndex = FindNextExistingTrackIndex(index + 1);
            if (resolvedIndex < 0)
            {
                HandleNoPlayableTracks($"File '{missingName}' bị thiếu hoặc đã xóa, không còn chương khả dụng.");
                return false;
            }
            seekSeconds = 0;
            NotifyWarning($"Bỏ qua '{missingName}' (không còn trên đĩa), chuyển sang '{Path.GetFileName(_tracks[resolvedIndex].FilePath)}'.");
        }

        var track = _tracks[resolvedIndex];
        CurrentTrackIndex = resolvedIndex;
        CurrentTrack = track;
        _pendingSeekSeconds = Math.Max(0, seekSeconds);
        _pendingAutoPlay = autoPlayTrack;

        DurationSeconds = 0;
        HasDuration = false;
        TotalTimeText = "--:--";
        PositionSeconds = _pendingSeekSeconds;
        CurrentTimeText = ReaderAudioHelper.FormatDuration(_pendingSeekSeconds);
        UpdateTrackLabels(track);
        NotifyNavStatesChanged();

        try
        {
            _player.Open(new Uri(track.FilePath));
            _player.SpeedRatio = SpeedRatio;
            if (!autoPlayTrack)
            {
                _timer?.Stop();
                IsPlaying = false;
            }
            SaveBookmarkNow();
            return true;
        }
        catch (Exception ex)
        {
            _timer?.Stop();
            IsPlaying = false;
            NotifyWarning($"Lỗi mở file '{Path.GetFileName(track.FilePath)}': {ex.Message}");
            return false;
        }
    }

    private void Player_MediaOpened(object? sender, EventArgs e) => RunOnUi(() =>
    {
        if (!HasActiveSession) return;
        _player.SpeedRatio = SpeedRatio;
        _player.Volume = Volume;

        var nat = _player.NaturalDurationSeconds;
        if (nat.HasValue && nat.Value > 0)
        {
            DurationSeconds = nat.Value;
            HasDuration = true;
            TotalTimeText = ReaderAudioHelper.FormatDuration(nat.Value);

            if (_pendingSeekSeconds > 0 && _pendingSeekSeconds < nat.Value - 1.0)
            {
                _player.PositionSeconds = _pendingSeekSeconds;
                PositionSeconds = _pendingSeekSeconds;
                CurrentTimeText = ReaderAudioHelper.FormatDuration(_pendingSeekSeconds);
            }
            _pendingSeekSeconds = 0;
        }

        if (_pendingAutoPlay)
        {
            _pendingAutoPlay = false;
            _player.Play();
            _timer?.Start();
            IsPlaying = true;
        }
    });

    private void Player_MediaEnded(object? sender, EventArgs e) => RunOnUi(() =>
    {
        if (!HasActiveSession) return;

        if (CurrentTrackIndex < _tracks.Count - 1)
        {
            int nextIdx = CurrentTrackIndex + 1;
            if (LoadTrackCore(nextIdx, seekSeconds: 0, autoPlayTrack: true) && CurrentTrack != null)
            {
                TrackChanged?.Invoke(this, CurrentTrack);
                return;
            }
        }

        // Chương cuối hoàn tất: dừng gọn, không lặp vô hạn
        _timer?.Stop();
        try { _player.Stop(); } catch { }
        IsPlaying = false;
        _pendingAutoPlay = false;
        PositionSeconds = 0;
        CurrentTimeText = "00:00";
        SaveBookmarkNow();
    });

    private void Player_MediaFailed(object? sender, Exception? err) => RunOnUi(() =>
    {
        _timer?.Stop();
        IsPlaying = false;
        _pendingAutoPlay = false;
        var msg = err?.Message ?? "Không thể giải mã hoặc đọc file audio.";
        NotifyWarning(msg);
    });

    private int FindNextExistingTrackIndex(int startIndex)
    {
        for (int i = Math.Max(0, startIndex); i < _tracks.Count; i++)
        {
            if (_fileExists(_tracks[i].FilePath))
                return i;
        }
        return -1;
    }

    private int FindPreviousExistingTrackIndex(int startIndex)
    {
        for (int i = Math.Min(_tracks.Count - 1, startIndex); i >= 0; i--)
        {
            if (_fileExists(_tracks[i].FilePath))
                return i;
        }
        return -1;
    }

    private void HandleNoPlayableTracks(string reason)
    {
        NotifyWarning(reason);
        StopPlaybackInternal(clearSession: true);
    }

    private void UpdateTrackLabels(AudioTrackInfo track)
    {
        CurrentChapterName = ReaderAudioHelper.ResolveTrackDisplayTitle(track, _tocTitles);
        TrackCounterText = ReaderAudioHelper.FormatTrackCounter(track, _tracks.Count);
    }

    private void NotifyNavStatesChanged()
    {
        OnPropertyChanged(nameof(CanGoPrevious));
        OnPropertyChanged(nameof(CanGoNext));
    }

    private void StopPlaybackInternal(bool clearSession)
    {
        _timer?.Stop();
        _pendingAutoPlay = false;
        _pendingSeekSeconds = 0;
        _isDraggingSlider = false;
        try
        {
            _player.Stop();
            _player.Close();
        }
        catch { }

        IsPlaying = false;
        if (clearSession)
        {
            _tracks = new List<AudioTrackInfo>();
            _tocTitles = Array.Empty<string>();
            HasActiveSession = false;
            BookKey = "";
            BookSlug = "";
            BookTitle = "";
            BookInitial = "?";
            CoverPath = "";
            BookFileOrFolderPath = "";
            EpubPath = "";
            MdPath = "";
            CurrentTrackIndex = -1;
            TotalTracks = 0;
            CurrentTrack = null;
            CurrentChapterName = "";
            TrackCounterText = "";
            PositionSeconds = 0;
            DurationSeconds = 0;
            HasDuration = false;
            CurrentTimeText = "00:00";
            TotalTimeText = "--:--";
            StatusNotice = "";
            NotifyNavStatesChanged();
        }
    }

    private void SaveBookmarkNow(DateTime? utcNow = null)
    {
        if (string.IsNullOrWhiteSpace(BookKey) || _tracks.Count == 0 || CurrentTrackIndex < 0)
            return;

        _lastBookmarkSaveUtc = utcNow ?? DateTime.UtcNow;
        double pos = _pendingSeekSeconds > 0
            ? _pendingSeekSeconds
            : PositionSeconds;

        _bookmarks.Save(BookKey, new AudioPlaybackBookmark
        {
            TrackIndex = CurrentTrackIndex,
            PositionSeconds = Math.Max(0, pos),
            SpeedRatio = SpeedRatio
        });
    }

    private void NotifyWarning(string msg)
    {
        StatusNotice = msg;
        PlaybackWarning?.Invoke(this, msg);
    }

    private void RunOnUi(Action action) => _runOnUi(action);

    private static void DefaultRunOnUi(Action action)
    {
        var disp = Application.Current?.Dispatcher;
        if (disp == null || disp.CheckAccess())
            action();
        else
            disp.Invoke(action);
    }

    public void Dispose()
    {
        if (_isDisposed) return;
        _isDisposed = true;
        Shutdown();
        _player.Dispose();
    }
}
