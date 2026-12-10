using System;
using System.Collections.Generic;
using System.Threading;
using System.Windows.Controls;
using System.Windows.Input;
using TranslateBook.Services;
using TranslateBook.Views;
using Xunit;

namespace TranslateBook.Tests;

public class AudioPlayerServiceTests
{
    private sealed class FakeMediaPlayerAdapter : IMediaPlayerAdapter
    {
        public double Volume { get; set; } = 0.8;
        public double SpeedRatio { get; set; } = 1.0;
        public double PositionSeconds { get; set; }
        public double? NaturalDurationSeconds { get; set; } = 120.0;
        public bool AutoRaiseMediaOpenedOnOpen { get; set; } = true;

        public List<Uri> OpenedUris { get; } = new();
        public int PlayCalls { get; private set; }
        public int PauseCalls { get; private set; }
        public int StopCalls { get; private set; }
        public int CloseCalls { get; private set; }
        public bool Disposed { get; private set; }

        public event EventHandler? MediaOpened;
        public event EventHandler? MediaEnded;
        public event EventHandler<Exception?>? MediaFailed;

        public void Open(Uri source)
        {
            OpenedUris.Add(source);
            PositionSeconds = 0;
            if (AutoRaiseMediaOpenedOnOpen)
                MediaOpened?.Invoke(this, EventArgs.Empty);
        }

        public void Play() => PlayCalls++;
        public void Pause() => PauseCalls++;
        public void Stop() => StopCalls++;
        public void Close() => CloseCalls++;
        public void Dispose() => Disposed = true;

        public void RaiseMediaOpened() => MediaOpened?.Invoke(this, EventArgs.Empty);
        public void RaiseMediaEnded() => MediaEnded?.Invoke(this, EventArgs.Empty);
        public void RaiseMediaFailed(Exception ex) => MediaFailed?.Invoke(this, ex);
    }

    private sealed class InMemoryBookmarkStore : IBookmarkStore
    {
        public Dictionary<string, AudioPlaybackBookmark> Map { get; } = new(StringComparer.OrdinalIgnoreCase);

        public AudioPlaybackBookmark? Load(string bookKey) =>
            Map.TryGetValue(bookKey, out var bm) ? bm : null;

        public void Save(string bookKey, AudioPlaybackBookmark bookmark)
        {
            Map[bookKey] = new AudioPlaybackBookmark
            {
                TrackIndex = bookmark.TrackIndex,
                PositionSeconds = bookmark.PositionSeconds,
                SpeedRatio = bookmark.SpeedRatio,
                UpdatedAtUtc = bookmark.UpdatedAtUtc
            };
        }
    }

    private static List<AudioTrackInfo> MakeTracks(string slug, int count)
    {
        var list = new List<AudioTrackInfo>(count);
        for (int i = 0; i < count; i++)
        {
            list.Add(new AudioTrackInfo
            {
                Index = i,
                FilePath = $@"E:\fake\{slug}\ch{i + 1:D2}.mp3",
                ChapterNumber = i + 1,
                SidecarTitle = $"Chương {i + 1}"
            });
        }
        return list;
    }

    [Fact]
    public void AudioPlayerService_OpensAtFirstTrackWithoutBookmark_AndRestoresSavedBookmark()
    {
        var player = new FakeMediaPlayerAdapter { NaturalDurationSeconds = 180 };
        var store = new InMemoryBookmarkStore();
        using var svc = new AudioPlayerService(
            player: player,
            bookmarks: store,
            fileExists: _ => true,
            trackLoader: path => path.Contains("rung-na-uy") ? MakeTracks("rung-na-uy", 3) : new List<AudioTrackInfo>(),
            runOnUi: a => a(),
            enableTimer: false);

        var ok = svc.LoadOrResumeBook(new AudioBookRequest
        {
            BookKey = "rung-na-uy",
            BookSlug = "rung-na-uy",
            BookTitle = "Rừng Na-uy",
            BookFileOrFolderPath = @"E:\fake\rung-na-uy"
        }, autoPlay: true);

        Assert.True(ok);
        Assert.True(svc.HasActiveSession);
        Assert.Equal(0, svc.CurrentTrackIndex);
        Assert.Equal("Phần 1/3 (ch01.mp3)", svc.TrackCounterText);
        Assert.True(svc.IsPlaying);
        Assert.Equal(180, svc.DurationSeconds);

        // Chuyển sang chương 2, tua đến giây 55 và đổi tốc độ 1.25x, sau đó đóng session
        svc.NextTrack();
        Assert.Equal(1, svc.CurrentTrackIndex);
        svc.SeekTo(55);
        svc.SetSpeedRatio(1.25);
        svc.StopAndCloseSession();

        Assert.False(svc.HasActiveSession);
        Assert.False(svc.IsPlaying);

        // Mở lại lần 2 -> phải khôi phục đúng chương 2 (index 1), giây 55, tốc độ 1.25x
        player.AutoRaiseMediaOpenedOnOpen = false;
        var ok2 = svc.LoadOrResumeBook(new AudioBookRequest
        {
            BookKey = "rung-na-uy",
            BookSlug = "rung-na-uy",
            BookTitle = "Rừng Na-uy",
            BookFileOrFolderPath = @"E:\fake\rung-na-uy"
        }, autoPlay: true);

        Assert.True(ok2);
        Assert.Equal(1, svc.CurrentTrackIndex);
        Assert.Equal(55, svc.PositionSeconds);
        // MediaOpened đến bất đồng bộ sau đó vẫn phải giữ vị trí seek 55s
        player.RaiseMediaOpened();
        Assert.Equal(55, player.PositionSeconds);
        Assert.Equal(1.25, svc.SpeedRatio);
    }

    [Fact]
    public void AudioPlayerService_SameBookAttach_DoesNotInterruptOrDuplicatePlayback()
    {
        var player = new FakeMediaPlayerAdapter();
        var store = new InMemoryBookmarkStore();
        using var svc = new AudioPlayerService(
            player: player,
            bookmarks: store,
            fileExists: _ => true,
            trackLoader: _ => MakeTracks("dac-nhan-tam", 5),
            runOnUi: a => a(),
            enableTimer: false);

        svc.LoadOrResumeBook(new AudioBookRequest
        {
            BookKey = "dac-nhan-tam",
            BookSlug = "dac-nhan-tam",
            BookTitle = "Đắc Nhân Tâm",
            BookFileOrFolderPath = @"E:\fake\dac-nhan-tam"
        }, autoPlay: true);

        player.PositionSeconds = 42;
        int opensBefore = player.OpenedUris.Count;
        int playsBefore = player.PlayCalls;

        // Mở cửa sổ đọc cùng cuốn đang phát -> KHÔNG mở lại MediaPlayer, giữ nguyên đang phát
        svc.LoadOrResumeBook(new AudioBookRequest
        {
            BookKey = "dac-nhan-tam",
            BookSlug = "dac-nhan-tam",
            BookTitle = "Đắc Nhân Tâm",
            BookFileOrFolderPath = @"E:\fake\dac-nhan-tam",
            TocTitles = new[] { "Lời tựa", "Chương 1" }
        }, autoPlay: false);

        Assert.Equal(opensBefore, player.OpenedUris.Count);
        Assert.Equal(playsBefore, player.PlayCalls);
        Assert.Equal(42, player.PositionSeconds);
        Assert.True(svc.IsPlaying);
    }

    [Fact]
    public void AudioPlayerService_LastChapterEnds_StopsCleanlyWithoutLooping()
    {
        var player = new FakeMediaPlayerAdapter();
        var store = new InMemoryBookmarkStore();
        using var svc = new AudioPlayerService(
            player: player,
            bookmarks: store,
            fileExists: _ => true,
            trackLoader: _ => MakeTracks("short-book", 2),
            runOnUi: a => a(),
            enableTimer: false);

        svc.LoadOrResumeBook(new AudioBookRequest
        {
            BookKey = "short-book",
            BookTitle = "Short",
            BookFileOrFolderPath = @"E:\fake\short-book"
        }, autoPlay: true);

        // Hết chương 1 -> tự sang chương 2 và tiếp tục phát
        player.RaiseMediaEnded();
        Assert.Equal(1, svc.CurrentTrackIndex);
        Assert.True(svc.IsPlaying);

        // Hết chương cuối (chương 2) -> dừng gọn, không lặp vô hạn
        int opensBeforeEnd = player.OpenedUris.Count;
        player.RaiseMediaEnded();
        Assert.False(svc.IsPlaying);
        Assert.Equal(0, svc.PositionSeconds);
        Assert.Equal(opensBeforeEnd, player.OpenedUris.Count);
        Assert.True(player.StopCalls >= 1);
    }

    [Fact]
    public void AudioPlayerService_MissingMp3MidPlayback_SkipsOrStopsGracefully()
    {
        var player = new FakeMediaPlayerAdapter();
        var store = new InMemoryBookmarkStore();
        var missing = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            @"E:\fake\gap\ch02.mp3"
        };

        using var svc = new AudioPlayerService(
            player: player,
            bookmarks: store,
            fileExists: p => !missing.Contains(p),
            trackLoader: _ => MakeTracks("gap", 3),
            runOnUi: a => a(),
            enableTimer: false);

        var warnings = new List<string>();
        svc.PlaybackWarning += (_, msg) => warnings.Add(msg);

        svc.LoadOrResumeBook(new AudioBookRequest
        {
            BookKey = "gap",
            BookTitle = "Gap Test",
            BookFileOrFolderPath = @"E:\fake\gap"
        }, autoPlay: true);

        Assert.Equal(0, svc.CurrentTrackIndex);
        // Khi Next hoặc hết chương 1 -> bỏ qua ch02.mp3 thiếu, nhảy tới ch03.mp3 (index 2) và phát cảnh báo
        svc.NextTrack();
        Assert.Equal(2, svc.CurrentTrackIndex);
        Assert.Single(warnings);

        // Khi các file còn lại bị xóa giữa chừng và bấm Play -> tự dọn tắt Mini-Player gọn, không ném exception
        missing.Add(@"E:\fake\gap\ch01.mp3");
        missing.Add(@"E:\fake\gap\ch03.mp3");
        svc.Play();
        Assert.False(svc.HasActiveSession);
        Assert.False(svc.IsPlaying);
        Assert.True(warnings.Count >= 2);
    }

    [Fact]
    public void AudioPlayerService_PeriodicTick_SavesBookmarkEvery3Seconds()
    {
        var player = new FakeMediaPlayerAdapter { NaturalDurationSeconds = 200 };
        var store = new InMemoryBookmarkStore();
        using var svc = new AudioPlayerService(
            player: player,
            bookmarks: store,
            fileExists: _ => true,
            trackLoader: _ => MakeTracks("tick-book", 2),
            runOnUi: a => a(),
            enableTimer: false);

        svc.LoadOrResumeBook(new AudioBookRequest
        {
            BookKey = "tick-book",
            BookTitle = "Tick",
            BookFileOrFolderPath = @"E:\fake\tick-book"
        }, autoPlay: true);

        // Phải sau thời điểm lưu bookmark lúc nạp sách (dùng đồng hồ thật) -> tránh test phụ thuộc ngày chạy.
        var t0 = DateTime.UtcNow.AddMinutes(1);
        player.PositionSeconds = 12;
        svc.TickProgress(t0);
        Assert.Equal("00:12", svc.CurrentTimeText);

        player.PositionSeconds = 37;
        svc.TickProgress(t0.AddSeconds(4));
        Assert.Equal(37, store.Map["tick-book"].PositionSeconds);
    }

    [Fact]
    public void ReaderAudioHelper_FormattingAndTrackTitleResolution_AreConsistent()
    {
        Assert.Equal("00:00", ReaderAudioHelper.FormatDuration(-5));
        Assert.Equal("01:05", ReaderAudioHelper.FormatDuration(65));
        Assert.Equal("01:01:01", ReaderAudioHelper.FormatDuration(3661));

        var trackWithSidecar = new AudioTrackInfo { Index = 0, FilePath = "ch01.mp3", ChapterNumber = 1, SidecarTitle = "Mở đầu" };
        Assert.Equal("Mở đầu", ReaderAudioHelper.ResolveTrackDisplayTitle(trackWithSidecar, new[] { "Khác" }));

        var trackNoSidecar = new AudioTrackInfo { Index = 1, FilePath = "ch02.mp3", ChapterNumber = 2, SidecarTitle = "" };
        Assert.Equal("Chương 2: Đi tìm lẽ sống", ReaderAudioHelper.ResolveTrackDisplayTitle(trackNoSidecar, new[] { "Chương 1", "Chương 2: Đi tìm lẽ sống" }));

        Assert.Equal("Phần 2/10 (ch02.mp3)", ReaderAudioHelper.FormatTrackCounter(trackNoSidecar, 10));
    }

    [Fact]
    public void MainWindow_ShouldHandleGlobalPlayPause_RespectsFocusAndModifiers()
    {
        // Khi chưa có phiên audio -> không bao giờ nuốt Space / Ctrl+Space
        Assert.False(MainWindow.ShouldHandleGlobalPlayPause(Key.Space, ModifierKeys.None, null, hasActiveSession: false));
        Assert.False(MainWindow.ShouldHandleGlobalPlayPause(Key.Space, ModifierKeys.Control, null, hasActiveSession: false));

        // Khi có phiên audio & không focus ô nhập -> Space & Ctrl+Space đều hợp lệ
        Assert.True(MainWindow.ShouldHandleGlobalPlayPause(Key.Space, ModifierKeys.None, null, hasActiveSession: true));
        Assert.True(MainWindow.ShouldHandleGlobalPlayPause(Key.Space, ModifierKeys.Control, null, hasActiveSession: true));

        // Khi focus ở TextBox / ComboBox / Button -> chặn Space trần, chỉ nhận Ctrl+Space
        bool textBoxBlockedSpace = false;
        bool textBoxAllowsCtrlSpace = false;
        bool buttonBlockedSpace = false;
        var sta = new Thread(() =>
        {
            var tb = new TextBox();
            var btn = new Button();
            textBoxBlockedSpace = !MainWindow.ShouldHandleGlobalPlayPause(Key.Space, ModifierKeys.None, tb, true);
            textBoxAllowsCtrlSpace = MainWindow.ShouldHandleGlobalPlayPause(Key.Space, ModifierKeys.Control, tb, true);
            buttonBlockedSpace = !MainWindow.ShouldHandleGlobalPlayPause(Key.Space, ModifierKeys.None, btn, true);
        });
        sta.SetApartmentState(ApartmentState.STA);
        sta.Start();
        sta.Join();

        Assert.True(textBoxBlockedSpace);
        Assert.True(textBoxAllowsCtrlSpace);
        Assert.True(buttonBlockedSpace);
    }
}
