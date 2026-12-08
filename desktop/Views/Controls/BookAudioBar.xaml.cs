using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;
using TranslateBook.Services;
using Wpf.Ui.Controls;

namespace TranslateBook.Views.Controls;

public partial class BookAudioBar : UserControl
{
    private MediaPlayer? _mediaPlayer;
    private DispatcherTimer? _timer;
    private List<AudioTrackInfo> _tracks = new();
    private IReadOnlyList<string> _tocTitles = Array.Empty<string>();
    private string _bookKey = "";
    private int _currentTrackIndex = -1;
    private bool _isDraggingSlider;
    private bool _isPlaying;
    private double _speedRatio = 1.0;
    private double _pendingSeekSeconds;
    private bool _pendingAutoPlay;
    private DateTime _lastBookmarkSaveUtc = DateTime.MinValue;

    public event EventHandler? CreateAudioRequested;
    public event EventHandler<AudioTrackInfo>? TrackChanged;

    public bool HasAudio => _tracks.Count > 0;
    public bool IsPlaying => _isPlaying;

    public BookAudioBar()
    {
        InitializeComponent();
    }

    public void Initialize(string bookKey, string bookFileOrFolderPath, IReadOnlyList<string>? tocTitles = null, bool autoPlay = false)
    {
        DisposePlayerOnly();

        _bookKey = string.IsNullOrWhiteSpace(bookKey) ? bookFileOrFolderPath : bookKey;
        _tocTitles = tocTitles ?? Array.Empty<string>();
        _tracks = ReaderAudioHelper.LoadTracksForBook(bookFileOrFolderPath);

        if (_tracks.Count == 0)
        {
            NoAudioPanel.Visibility = Visibility.Visible;
            PlayerPanel.Visibility = Visibility.Collapsed;
            return;
        }

        NoAudioPanel.Visibility = Visibility.Collapsed;
        PlayerPanel.Visibility = Visibility.Visible;

        _mediaPlayer = new MediaPlayer();
        _mediaPlayer.MediaEnded += MediaPlayer_MediaEnded;
        _mediaPlayer.MediaOpened += MediaPlayer_MediaOpened;

        _timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(400) };
        _timer.Tick += Timer_Tick;

        VolumeSlider.Value = 0.8;
        _mediaPlayer.Volume = 0.8;

        var bookmark = AudioBookmarkService.LoadBookmark(_bookKey);
        var (initialIndex, initialPos, initialSpeed) = ReaderAudioHelper.SelectInitialTrack(_tracks.Count, bookmark);
        SelectSpeedItem(initialSpeed);

        _pendingAutoPlay = autoPlay;
        LoadTrack(initialIndex, seekSeconds: initialPos, autoPlayTrack: autoPlay);
    }

    public void UpdateTocTitles(IReadOnlyList<string> tocTitles)
    {
        _tocTitles = tocTitles ?? Array.Empty<string>();
        if (_currentTrackIndex >= 0 && _currentTrackIndex < _tracks.Count)
            UpdateTrackLabels(_tracks[_currentTrackIndex]);
    }

    public void SyncToChapter(string? chapterTitle, int? tocIndexHint = null)
    {
        if (_tracks.Count == 0) return;

        int matched = ReaderAudioHelper.MatchTrackIndex(chapterTitle, tocIndexHint, _tracks);
        if (matched >= 0 && matched < _tracks.Count && matched != _currentTrackIndex)
        {
            bool keepPlaying = _isPlaying;
            LoadTrack(matched, seekSeconds: 0, autoPlayTrack: keepPlaying);
        }
    }

    public bool HandleShortcutKey(Key key)
    {
        if (_tracks.Count == 0) return false;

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
        if (_mediaPlayer == null || _timer == null || _tracks.Count == 0) return;

        if (_isPlaying)
        {
            _mediaPlayer.Pause();
            _timer.Stop();
            _isPlaying = false;
            IconPlayPause.Symbol = SymbolRegular.Play24;
            SaveBookmarkNow();
        }
        else
        {
            _mediaPlayer.SpeedRatio = _speedRatio;
            _mediaPlayer.Play();
            _timer.Start();
            _isPlaying = true;
            IconPlayPause.Symbol = SymbolRegular.Pause24;
        }
    }

    public void SkipSeconds(double delta)
    {
        if (_mediaPlayer == null || _mediaPlayer.Source == null || !_mediaPlayer.NaturalDuration.HasTimeSpan) return;
        var total = _mediaPlayer.NaturalDuration.TimeSpan.TotalSeconds;
        var target = Math.Clamp(_mediaPlayer.Position.TotalSeconds + delta, 0, Math.Max(0, total - 0.3));
        _mediaPlayer.Position = TimeSpan.FromSeconds(target);
        AudioSlider.Value = target;
        AudioTimeCurrent.Text = TimeSpan.FromSeconds(target).ToString(@"mm\:ss");
        SaveBookmarkNow();
    }

    public void Dispose()
    {
        SaveBookmarkNow();
        DisposePlayerOnly();
    }

    private void DisposePlayerOnly()
    {
        try
        {
            if (_timer != null)
            {
                _timer.Stop();
                _timer.Tick -= Timer_Tick;
                _timer = null;
            }
            if (_mediaPlayer != null)
            {
                _mediaPlayer.MediaEnded -= MediaPlayer_MediaEnded;
                _mediaPlayer.MediaOpened -= MediaPlayer_MediaOpened;
                _mediaPlayer.Stop();
                _mediaPlayer.Close();
                _mediaPlayer = null;
            }
        }
        catch { }
        _isPlaying = false;
    }

    private void LoadTrack(int index, double seekSeconds = 0, bool autoPlayTrack = false)
    {
        if (index < 0 || index >= _tracks.Count || _mediaPlayer == null) return;

        _currentTrackIndex = index;
        _pendingSeekSeconds = seekSeconds;
        _pendingAutoPlay = autoPlayTrack;

        try
        {
            var track = _tracks[index];
            AudioSlider.Minimum = 0;
            AudioSlider.Maximum = 100;
            AudioSlider.Value = Math.Max(0, seekSeconds);
            AudioTimeTotal.Text = "--:--";
            AudioTimeCurrent.Text = TimeSpan.FromSeconds(Math.Max(0, seekSeconds)).ToString(@"mm\:ss");
            _mediaPlayer.Open(new Uri(track.FilePath));
            _mediaPlayer.SpeedRatio = _speedRatio;
            UpdateTrackLabels(track);

            if (!autoPlayTrack)
            {
                _timer?.Stop();
                _isPlaying = false;
                IconPlayPause.Symbol = SymbolRegular.Play24;
            }
            SaveBookmarkNow();
        }
        catch { }
    }

    private void UpdateTrackLabels(AudioTrackInfo track)
    {
        string display = track.SidecarTitle;
        if (string.IsNullOrWhiteSpace(display) && _tocTitles.Count > 0)
        {
            int tocIdx = ReaderAudioHelper.MatchTocIndexForTrack(track, _tocTitles);
            if (tocIdx >= 0 && tocIdx < _tocTitles.Count)
                display = _tocTitles[tocIdx];
        }
        if (string.IsNullOrWhiteSpace(display))
        {
            display = track.ChapterNumber.HasValue
                ? $"Chương {track.ChapterNumber.Value}"
                : Path.GetFileNameWithoutExtension(track.FilePath);
        }

        AudioChapterName.Text = display;
        AudioTrackCounter.Text = $"Phần {track.Index + 1}/{_tracks.Count} ({Path.GetFileName(track.FilePath)})";
    }

    private void MediaPlayer_MediaOpened(object? sender, EventArgs e)
    {
        if (_mediaPlayer == null) return;
        _mediaPlayer.SpeedRatio = _speedRatio;

        if (_mediaPlayer.NaturalDuration.HasTimeSpan)
        {
            var total = _mediaPlayer.NaturalDuration.TimeSpan.TotalSeconds;
            AudioSlider.Maximum = total;
            AudioTimeTotal.Text = _mediaPlayer.NaturalDuration.TimeSpan.ToString(@"mm\:ss");

            if (_pendingSeekSeconds > 0 && _pendingSeekSeconds < total - 1)
            {
                _mediaPlayer.Position = TimeSpan.FromSeconds(_pendingSeekSeconds);
                AudioSlider.Value = _pendingSeekSeconds;
                AudioTimeCurrent.Text = TimeSpan.FromSeconds(_pendingSeekSeconds).ToString(@"mm\:ss");
            }
            _pendingSeekSeconds = 0;
        }

        if (_pendingAutoPlay)
        {
            _pendingAutoPlay = false;
            _mediaPlayer.Play();
            _timer?.Start();
            _isPlaying = true;
            IconPlayPause.Symbol = SymbolRegular.Pause24;
        }
    }

    private void MediaPlayer_MediaEnded(object? sender, EventArgs e)
    {
        if (_currentTrackIndex < _tracks.Count - 1)
        {
            int nextIdx = _currentTrackIndex + 1;
            LoadTrack(nextIdx, seekSeconds: 0, autoPlayTrack: true);
            TrackChanged?.Invoke(this, _tracks[nextIdx]);
        }
        else
        {
            _mediaPlayer?.Stop();
            _timer?.Stop();
            _isPlaying = false;
            IconPlayPause.Symbol = SymbolRegular.Play24;
            SaveBookmarkNow();
        }
    }

    private void Timer_Tick(object? sender, EventArgs e)
    {
        if (!_isDraggingSlider && _mediaPlayer != null && _mediaPlayer.Source != null && _mediaPlayer.NaturalDuration.HasTimeSpan)
        {
            var pos = _mediaPlayer.Position.TotalSeconds;
            AudioSlider.Value = pos;
            AudioTimeCurrent.Text = _mediaPlayer.Position.ToString(@"mm\:ss");

            if ((DateTime.UtcNow - _lastBookmarkSaveUtc).TotalSeconds >= 2.0)
                SaveBookmarkNow();
        }
    }

    private void SaveBookmarkNow()
    {
        if (string.IsNullOrWhiteSpace(_bookKey) || _tracks.Count == 0 || _currentTrackIndex < 0) return;
        _lastBookmarkSaveUtc = DateTime.UtcNow;
        double pos = _mediaPlayer != null && _mediaPlayer.Source != null ? _mediaPlayer.Position.TotalSeconds : AudioSlider.Value;
        AudioBookmarkService.SaveBookmark(_bookKey, new AudioPlaybackBookmark
        {
            TrackIndex = _currentTrackIndex,
            PositionSeconds = pos,
            SpeedRatio = _speedRatio
        });
    }

    private void SelectSpeedItem(double speed)
    {
        _speedRatio = speed;
        if (CmbSpeed == null) return;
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

    private void BtnPlayPause_Click(object sender, RoutedEventArgs e) => TogglePlayPause();
    private void BtnSkipBack_Click(object sender, RoutedEventArgs e) => SkipSeconds(-15);
    private void BtnSkipForward_Click(object sender, RoutedEventArgs e) => SkipSeconds(15);

    private void BtnPrev_Click(object sender, RoutedEventArgs e)
    {
        if (_currentTrackIndex > 0)
        {
            int idx = _currentTrackIndex - 1;
            LoadTrack(idx, seekSeconds: 0, autoPlayTrack: _isPlaying);
            TrackChanged?.Invoke(this, _tracks[idx]);
        }
    }

    private void BtnNext_Click(object sender, RoutedEventArgs e)
    {
        if (_currentTrackIndex < _tracks.Count - 1)
        {
            int idx = _currentTrackIndex + 1;
            LoadTrack(idx, seekSeconds: 0, autoPlayTrack: _isPlaying);
            TrackChanged?.Invoke(this, _tracks[idx]);
        }
    }

    private void AudioSlider_DragStarted(object sender, DragStartedEventArgs e) => _isDraggingSlider = true;

    private void AudioSlider_DragCompleted(object sender, DragCompletedEventArgs e)
    {
        _isDraggingSlider = false;
        if (_mediaPlayer != null && _mediaPlayer.Source != null)
        {
            _mediaPlayer.Position = TimeSpan.FromSeconds(AudioSlider.Value);
            SaveBookmarkNow();
        }
    }

    private void AudioSlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (_isDraggingSlider && _mediaPlayer != null)
            AudioTimeCurrent.Text = TimeSpan.FromSeconds(AudioSlider.Value).ToString(@"mm\:ss");
    }

    private void VolumeSlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (_mediaPlayer != null)
            _mediaPlayer.Volume = VolumeSlider.Value;
    }

    private void CmbSpeed_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (CmbSpeed?.SelectedItem is ComboBoxItem item
            && double.TryParse(item.Tag?.ToString(), NumberStyles.Float, CultureInfo.InvariantCulture, out double speed))
        {
            _speedRatio = speed;
            if (_mediaPlayer != null)
                _mediaPlayer.SpeedRatio = speed;
            SaveBookmarkNow();
        }
    }

    private void BtnCreateAudio_Click(object sender, RoutedEventArgs e)
    {
        CreateAudioRequested?.Invoke(this, EventArgs.Empty);
    }
}
