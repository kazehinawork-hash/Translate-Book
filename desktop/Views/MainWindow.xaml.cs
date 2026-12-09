using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;
using Wpf.Ui.Appearance;
using Wpf.Ui.Controls;

namespace TranslateBook.Views
{
    public partial class MainWindow : FluentWindow
    {
        private readonly Wpf.Ui.SnackbarService _snackbarService = new();
        private readonly List<ViewModels.MainViewModel.LogEntry> _logHistory = new();
        private bool _autoScrollPaused;
        private ScrollViewer? _logScrollViewer;
        private bool _autoCollapsedLog;
        private bool _userForcedLogAtNarrow;
        private bool _isProgrammaticLogToggle;
        private ViewModels.MainViewModel? _subscribedVm;

        // Cached brushes for log entry colors (avoids allocating a new SolidColorBrush per line)
        private static readonly SolidColorBrush BrushError = new(Color.FromRgb(0xff, 0x52, 0x52));
        private static readonly SolidColorBrush BrushWarning = new(Color.FromRgb(0xff, 0xb7, 0x4d));
        private static readonly SolidColorBrush BrushSuccess = new(Color.FromRgb(0x69, 0xf0, 0xae));
        private static readonly SolidColorBrush BrushInfo = new(Color.FromRgb(0x40, 0xc4, 0xff));
        private static readonly SolidColorBrush BrushMusic = new(Color.FromRgb(0xe0, 0x82, 0xff));
        private static readonly SolidColorBrush BrushDefault = new(Color.FromRgb(0xd0, 0xd8, 0xe0));

        // Debounce timer for log filter: waits 200ms after last keystroke before re-rendering
        private DispatcherTimer? _logFilterDebounce;

        public MainWindow()
        {
            InitializeComponent();
            try
            {
                var iconUri = new Uri("pack://application:,,,/app_icon.png", UriKind.RelativeOrAbsolute);
                Icon = new System.Windows.Media.Imaging.BitmapImage(iconUri);
            }
            catch (Exception ex)
            {
                System.Diagnostics.Debug.WriteLine($"[MainWindow.Icon] {ex.Message}");
            }
            SystemThemeWatcher.Watch(this, WindowBackdropType.Acrylic, true);
            _snackbarService.SetSnackbarPresenter(SnackbarPresenter);
            PreviewKeyDown += MainWindow_PreviewKeyDown;
            Loaded += MainWindow_Loaded;
            SizeChanged += MainWindow_SizeChanged;
            Closing += MainWindow_Closing;
        }

        private void MainWindow_PreviewKeyDown(object sender, System.Windows.Input.KeyEventArgs e)
        {
            if (e.Key == System.Windows.Input.Key.F
                && (Keyboard.Modifiers & ModifierKeys.Control) == ModifierKeys.Control)
            {
                e.Handled = true;
                NavigateToBooks();
                GlobalSearchBox?.Focus();
                GlobalSearchBox?.SelectAll();
                return;
            }

            if (ShouldHandleGlobalPlayPause(
                    e.Key,
                    Keyboard.Modifiers,
                    Keyboard.FocusedElement as DependencyObject,
                    Services.AudioPlayerService.Instance.HasActiveSession))
            {
                Services.AudioPlayerService.Instance.TogglePlayPause();
                e.Handled = true;
            }
        }

        public static bool ShouldHandleGlobalPlayPause(
            Key key,
            ModifierKeys modifiers,
            DependencyObject? focusedElement,
            bool hasActiveSession)
        {
            if (!hasActiveSession || key != Key.Space)
                return false;
            if ((modifiers & ModifierKeys.Control) == ModifierKeys.Control)
                return true;
            if (modifiers != ModifierKeys.None)
                return false;
            return !IsInteractiveInputFocused(focusedElement);
        }

        public static bool IsInteractiveInputFocused(DependencyObject? element)
        {
            var cur = element;
            while (cur != null)
            {
                if (cur is System.Windows.Controls.Primitives.TextBoxBase
                    || cur is System.Windows.Controls.PasswordBox
                    || cur is System.Windows.Controls.ComboBox
                    || cur is System.Windows.Controls.Primitives.ButtonBase
                    || cur is System.Windows.Controls.Slider)
                {
                    return true;
                }

                cur = VisualTreeHelper.GetParent(cur) ?? LogicalTreeHelper.GetParent(cur);
            }
            return false;
        }

        /// <summary>Mờ dần ngắn khi chuyển trang (chỉ đổi Opacity, không tốn GPU).</summary>
        private void NavView_Navigated(NavigationView sender, NavigatedEventArgs args)
        {
            if (args.Page is not FrameworkElement page) return;
            page.Opacity = 0;
            page.BeginAnimation(UIElement.OpacityProperty, new System.Windows.Media.Animation.DoubleAnimation(0, 1,
                TimeSpan.FromMilliseconds(160))
            {
                EasingFunction = new System.Windows.Media.Animation.QuadraticEase { EasingMode = System.Windows.Media.Animation.EasingMode.EaseOut },
                FillBehavior = System.Windows.Media.Animation.FillBehavior.Stop
            });
            page.Opacity = 1; // giá trị cuối sau khi animation dừng
        }

        private void MainWindow_Loaded(object sender, RoutedEventArgs e)
        {
            if (NavView.SelectedItem is NavigationViewItem item && item.TargetPageType != null)
                NavView.Navigate(item.TargetPageType);
            else
                NavView.Navigate(typeof(BooksPage));

            AttachLogScrollTracking();

            if (DataContext is ViewModels.MainViewModel vm)
            {
                _subscribedVm = vm;
                // Xả log khởi động trước rồi mới đăng ký LogBatchAdded để tránh hiển thị lặp 2 lần
                vm.FlushPendingLogs();
                ReplayLogHistory(vm.LogText);
                vm.LogBatchAdded += OnLogBatchAdded;
                vm.LogCleared += OnLogCleared;
                vm.PropertyChanged += Vm_PropertyChanged;
                vm.NavigateToAudiobookRequested += OnNavigateToAudiobookRequested;
                Services.AudioPlayerService.Instance.PlaybackWarning += AudioService_PlaybackWarning;
                ApplyResponsiveLogPanel(ActualWidth);
            }
        }

        private void AudioService_PlaybackWarning(object? sender, string message)
        {
            Dispatcher.InvokeAsync(() =>
            {
                if (DataContext is ViewModels.MainViewModel vm)
                    vm.AppendLog($"[Audio] {message}", "warning");
                ShowSnackbar(message, isError: true);
            });
        }

        private void MiniPlayerBar_OpenReaderRequested(object? sender, EventArgs e)
        {
            if (DataContext is ViewModels.MainViewModel vm)
                vm.OpenMiniPlayerReaderCommand.Execute(null);
        }

        private void OnNavigateToAudiobookRequested(Models.BookStatus? book)
        {
            Dispatcher.InvokeAsync(() =>
            {
                NavView.Navigate(typeof(AudioPage));
                Activate();
            });
        }

        private void MainWindow_SizeChanged(object sender, SizeChangedEventArgs e)
        {
            if (IsLoaded && e.WidthChanged)
                ApplyResponsiveLogPanel(e.NewSize.Width);
        }

        private void Vm_PropertyChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
        {
            if (e.PropertyName != nameof(ViewModels.MainViewModel.LogExpanded)) return;
            if (_isProgrammaticLogToggle || sender is not ViewModels.MainViewModel vm) return;

            if (ActualWidth < 1160)
            {
                _userForcedLogAtNarrow = vm.LogExpanded;
                _autoCollapsedLog = false;
                if (vm.LogExpanded && vm.LogPanelColumnWidth.Value > 260)
                {
                    vm.LogPanelColumnWidth = new GridLength(260);
                }
            }
        }

        private void ApplyResponsiveLogPanel(double windowWidth)
        {
            if (_subscribedVm == null || windowWidth <= 0) return;

            if (windowWidth < 1160)
            {
                if (_subscribedVm.LogExpanded && !_userForcedLogAtNarrow)
                {
                    _isProgrammaticLogToggle = true;
                    try
                    {
                        _subscribedVm.LogExpanded = false;
                        _autoCollapsedLog = true;
                    }
                    finally { _isProgrammaticLogToggle = false; }
                }
            }
            else
            {
                _userForcedLogAtNarrow = false;
                if (_autoCollapsedLog && !_subscribedVm.LogExpanded)
                {
                    _isProgrammaticLogToggle = true;
                    try
                    {
                        _subscribedVm.LogExpanded = true;
                        _autoCollapsedLog = false;
                    }
                    finally { _isProgrammaticLogToggle = false; }
                }
            }
        }

        private void AttachLogScrollTracking()
        {
            if (LogBox == null) return;
            _logScrollViewer ??= FindVisualChild<ScrollViewer>(LogBox);
            if (_logScrollViewer != null)
            {
                _logScrollViewer.ScrollChanged -= LogScrollViewer_ScrollChanged;
                _logScrollViewer.ScrollChanged += LogScrollViewer_ScrollChanged;
            }
        }

        private void LogScrollViewer_ScrollChanged(object sender, ScrollChangedEventArgs e)
        {
            if (_logScrollViewer == null) return;
            if (_logScrollViewer.ExtentHeight <= _logScrollViewer.ViewportHeight)
            {
                SetAutoScrollPaused(false);
                return;
            }

            bool atBottom = _logScrollViewer.VerticalOffset + _logScrollViewer.ViewportHeight >= _logScrollViewer.ExtentHeight - 24;
            if (e.ExtentHeightChange == 0)
            {
                // Người dùng chủ động cuộn lên hoặc kéo xuống đáy
                SetAutoScrollPaused(!atBottom);
            }
        }

        private void SetAutoScrollPaused(bool paused)
        {
            if (_autoScrollPaused == paused) return;
            _autoScrollPaused = paused;
            if (BtnScrollToEnd != null)
                BtnScrollToEnd.Visibility = paused ? Visibility.Visible : Visibility.Collapsed;
        }

        private static T? FindVisualChild<T>(DependencyObject parent) where T : DependencyObject
        {
            for (int i = 0; i < VisualTreeHelper.GetChildrenCount(parent); i++)
            {
                var child = VisualTreeHelper.GetChild(parent, i);
                if (child is T typed) return typed;
                var nested = FindVisualChild<T>(child);
                if (nested != null) return nested;
            }
            return null;
        }

        private void ReplayLogHistory(string logText)
        {
            if (string.IsNullOrEmpty(logText) || LogBox == null) return;
            foreach (var line in logText.Split('\n'))
            {
                if (string.IsNullOrWhiteSpace(line)) continue;
                var level = line.Contains("[ERR]") ? "error"
                    : line.Contains("[WARN]") ? "warning" : "info";
                var entry = new ViewModels.MainViewModel.LogEntry(line.TrimEnd('\r'), level);
                _logHistory.Add(entry);
                if (_logHistory.Count > 2000)
                    _logHistory.RemoveAt(0);
                if (FilterApplies(entry))
                    AppendLogEntryToDocument(entry);
            }
            if (!_autoScrollPaused)
                LogBox.ScrollToEnd();
        }

        private void OnLogBatchAdded(IReadOnlyList<ViewModels.MainViewModel.LogEntry> batch)
        {
            if (batch == null || batch.Count == 0) return;

            bool shouldExpand = false;
            bool appendedAny = false;
            LogBox?.BeginChange();
            try
            {
                foreach (var entry in batch)
                {
                    _logHistory.Add(entry);
                    if (entry.Level == "error" || entry.Text.Contains("Bắt đầu") || entry.Text.Contains("Đang tạo"))
                        shouldExpand = true;
                    if (FilterApplies(entry))
                    {
                        AppendLogEntryToDocument(entry);
                        appendedAny = true;
                    }
                }
            }
            finally
            {
                LogBox?.EndChange();
            }

            if (_logHistory.Count > 2000)
                _logHistory.RemoveRange(0, _logHistory.Count - 2000);

            if (shouldExpand && DataContext is ViewModels.MainViewModel vm && !vm.LogExpanded)
                vm.LogExpanded = true;

            if (appendedAny && LogBox != null && !_autoScrollPaused)
                LogBox.ScrollToEnd();
        }

        private void OnLogCleared()
        {
            _logHistory.Clear();
            LogBox?.Document.Blocks.Clear();
            SetAutoScrollPaused(false);
        }

        private static string ClassifyEffectiveLevel(ViewModels.MainViewModel.LogEntry entry)
        {
            if (entry.Level == "error" || entry.Text.Contains("[ERR]") || entry.Text.Contains("[Lỗi]") || entry.Text.Contains("Failed") || entry.Text.Contains("❌"))
                return "error";
            if (entry.Level == "warning" || entry.Text.Contains("[WARN]") || entry.Text.Contains("[Cảnh báo]") || entry.Text.Contains("⚠️"))
                return "warning";
            return "info";
        }

        private bool FilterApplies(ViewModels.MainViewModel.LogEntry entry)
        {
            if (DataContext is not ViewModels.MainViewModel vm) return true;

            var lvlFilter = vm.LogLevelFilter ?? "all";
            if (lvlFilter != "all")
            {
                var eff = ClassifyEffectiveLevel(entry);
                if (!string.Equals(eff, lvlFilter, StringComparison.OrdinalIgnoreCase))
                    return false;
            }

            var filter = vm.LogFilter?.Trim() ?? "";
            return string.IsNullOrEmpty(filter) ||
                   entry.Text.Contains(filter, StringComparison.OrdinalIgnoreCase);
        }

        private void AppendLogEntryToDocument(ViewModels.MainViewModel.LogEntry entry)
        {
            if (LogBox == null) return;
            if (_logScrollViewer == null) AttachLogScrollTracking();

            var para = new Paragraph { Margin = new Thickness(0, 1, 0, 1), LineHeight = 16 };

            Brush textBrush;
            FontWeight weight = FontWeights.Normal;
            var effLevel = ClassifyEffectiveLevel(entry);

            if (effLevel == "error")
            {
                textBrush = BrushError;
                weight = FontWeights.SemiBold;
            }
            else if (effLevel == "warning")
            {
                textBrush = BrushWarning;
            }
            else if (entry.Text.Contains("Hoàn thành") || entry.Text.Contains("hoàn tất") || entry.Text.Contains("✅") || entry.Text.Contains("OK"))
            {
                textBrush = BrushSuccess;
                weight = FontWeights.SemiBold;
            }
            else if (entry.Text.Contains("Bắt đầu") || entry.Text.Contains("Đang tạo") || entry.Text.Contains("Chapter") || entry.Text.Contains("Chương") || entry.Text.Contains("RTF"))
            {
                textBrush = BrushInfo;
            }
            else if (entry.Text.Contains("🎵") || entry.Text.Contains("Nhạc nền") || entry.Text.Contains("giọng"))
            {
                textBrush = BrushMusic;
            }
            else
            {
                textBrush = BrushDefault;
            }

            var textRun = new Run(entry.Text) { Foreground = textBrush, FontWeight = weight };
            para.Inlines.Add(textRun);

            if (LogBox.Document.Blocks.Count > 800)
            {
                LogBox.Document.Blocks.Remove(LogBox.Document.Blocks.FirstBlock);
            }

            LogBox.Document.Blocks.Add(para);
        }

        private void MainWindow_Closing(object? sender, System.ComponentModel.CancelEventArgs e)
        {
            Services.AudioPlayerService.Instance.PlaybackWarning -= AudioService_PlaybackWarning;
            Services.AudioPlayerService.Instance.Shutdown();
            if (DataContext is ViewModels.MainViewModel vm)
            {
                vm.LogBatchAdded -= OnLogBatchAdded;
                vm.LogCleared -= OnLogCleared;
                vm.PropertyChanged -= Vm_PropertyChanged;
                vm.NavigateToAudiobookRequested -= OnNavigateToAudiobookRequested;
                vm.KillCurrentProcess();
            }
        }

        private void ClearLogButton_Click(object sender, RoutedEventArgs e)
        {
            if (DataContext is ViewModels.MainViewModel vm)
                vm.ClearLog();
        }

        private void CopyLogButton_Click(object sender, RoutedEventArgs e)
        {
            if (LogBox != null)
            {
                var text = new TextRange(LogBox.Document.ContentStart, LogBox.Document.ContentEnd).Text;
                if (!string.IsNullOrEmpty(text))
                    System.Windows.Clipboard.SetText(text.TrimEnd('\r', '\n'));
            }
        }

        private void CopyErrorsButton_Click(object sender, RoutedEventArgs e)
        {
            var errLines = _logHistory
                .Where(entry =>
                {
                    var lvl = ClassifyEffectiveLevel(entry);
                    return lvl == "error" || lvl == "warning";
                })
                .TakeLast(200)
                .Select(x => x.Text)
                .ToList();

            if (errLines.Count == 0)
            {
                ShowSnackbar("Không có dòng lỗi hoặc cảnh báo nào trong nhật ký hiện tại.");
                return;
            }

            System.Windows.Clipboard.SetText(string.Join(Environment.NewLine, errLines));
            ShowSnackbar($"Đã chép {errLines.Count} dòng lỗi/cảnh báo vào Clipboard.");
        }

        private void SaveLogButton_Click(object sender, RoutedEventArgs e)
        {
            try
            {
                var logsDir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "TranslateBook", "logs");
                Directory.CreateDirectory(logsDir);

                var fileName = $"{DateTime.Now:yyyyMMdd-HHmmss}.log";
                var outPath = Path.Combine(logsDir, fileName);
                var lines = _logHistory.Select(x => x.Text);
                File.WriteAllLines(outPath, lines, new UTF8Encoding(false));

                // Giữ tối đa 20 file log gần nhất
                var oldFiles = new DirectoryInfo(logsDir)
                    .EnumerateFiles("*.log")
                    .OrderByDescending(f => f.CreationTimeUtc)
                    .Skip(20)
                    .ToList();
                foreach (var old in oldFiles)
                {
                    try { old.Delete(); }
                    catch (Exception ex) { System.Diagnostics.Debug.WriteLine($"[SaveLog.Cleanup] {ex.Message}"); }
                }

                ShowSnackbar($"Đã lưu log: {fileName}");
            }
            catch (Exception ex)
            {
                ShowSnackbar($"Lỗi lưu log: {ex.Message}", isError: true);
            }
        }

        private void ScrollToEndButton_Click(object sender, RoutedEventArgs e)
        {
            SetAutoScrollPaused(false);
            LogBox?.ScrollToEnd();
        }

        private void LogFilterBox_TextChanged(object sender, TextChangedEventArgs e)
        {
            ScheduleLogRebuild();
        }

        private void LogLevelFilter_SelectionChanged(object sender, SelectionChangedEventArgs e)
        {
            if (IsLoaded)
                ScheduleLogRebuild();
        }

        private void ScheduleLogRebuild()
        {
            if (LogBox == null || DataContext is not ViewModels.MainViewModel) return;

            if (_logFilterDebounce == null)
            {
                _logFilterDebounce = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(200) };
                _logFilterDebounce.Tick += (s, args) =>
                {
                    _logFilterDebounce.Stop();
                    RebuildLogFromHistory();
                };
            }

            _logFilterDebounce.Stop();
            _logFilterDebounce.Start();
        }

        /// <summary>Re-renders the LogBox from _logHistory, applying the current keyword &amp; level filters.</summary>
        private void RebuildLogFromHistory()
        {
            if (LogBox == null || DataContext is not ViewModels.MainViewModel) return;
            LogBox.Document.Blocks.Clear();
            foreach (var entry in _logHistory)
            {
                if (FilterApplies(entry))
                    AppendLogEntryToDocument(entry);
            }
            if (!_autoScrollPaused)
                LogBox.ScrollToEnd();
        }

        public void NavigateToBooks()
        {
            NavView.Navigate(typeof(BooksPage));
        }

        private void GlobalSearch_KeyDown(object sender, System.Windows.Input.KeyEventArgs e)
        {
            if (e.Key != System.Windows.Input.Key.Enter) return;
            e.Handled = true;
            NavigateToBooks();
        }

        public void ShowSnackbar(string message, bool isError = false)
        {
            _snackbarService.Show(
                isError ? "Lỗi" : "Thành công",
                message,
                isError ? ControlAppearance.Danger : ControlAppearance.Success,
                isError
                    ? new SymbolIcon { Symbol = SymbolRegular.ErrorCircle24 }
                    : new SymbolIcon { Symbol = SymbolRegular.Checkmark24 },
                TimeSpan.FromSeconds(3));
        }

        private void Window_DragEnter(object sender, DragEventArgs e)
        {
            if (e.Data.GetDataPresent(DataFormats.FileDrop))
            {
                e.Effects = DragDropEffects.Copy;
                if (DragDropOverlay != null) DragDropOverlay.Visibility = Visibility.Visible;
            }
            else
            {
                e.Effects = DragDropEffects.None;
            }
        }

        private void Window_DragLeave(object sender, DragEventArgs e)
        {
            if (DragDropOverlay != null) DragDropOverlay.Visibility = Visibility.Collapsed;
        }

        private void Window_Drop(object sender, DragEventArgs e)
        {
            if (DragDropOverlay != null) DragDropOverlay.Visibility = Visibility.Collapsed;

            if (e.Data.GetDataPresent(DataFormats.FileDrop))
            {
                var files = (string[]?)e.Data.GetData(DataFormats.FileDrop);
                if (files == null || files.Length == 0) return;

                var projectRoot = Services.ProjectHelper.FindProjectRoot();
                if (string.IsNullOrEmpty(projectRoot))
                {
                    ShowSnackbar(Services.ProjectHelper.LastFindError, isError: true);
                    return;
                }

                var chuaLamDir = Path.Combine(projectRoot, "input", "chua-lam");
                Directory.CreateDirectory(chuaLamDir);

                int copied = 0;
                foreach (var f in files)
                {
                    var ext = Path.GetExtension(f).ToLowerInvariant();
                    if (ext is ".pdf" or ".epub" or ".docx" or ".txt")
                    {
                        var dest = Path.Combine(chuaLamDir, Path.GetFileName(f));
                        try
                        {
                            File.Copy(f, dest, overwrite: true);
                            copied++;
                        }
                        catch (Exception ex)
                        {
                            if (DataContext is ViewModels.MainViewModel vmErr)
                                vmErr.AppendLog($"[Cảnh báo] Không chép được {Path.GetFileName(f)}: {ex.Message}", "warning");
                        }
                    }
                }

                if (copied > 0)
                {
                    NavigateToBooks();
                    if (DataContext is ViewModels.MainViewModel vm)
                    {
                        vm.LoadBooksSafe();
                        vm.AppendLog($"📥 Đã thêm {copied} file sách mới vào input/chua-lam/ thành công!");
                    }
                    ShowSnackbar($"Đã thêm {copied} sách mới vào danh sách!");
                }
                else
                {
                    ShowSnackbar("Vui lòng thả file sách định dạng .epub, .pdf hoặc .docx", true);
                }
            }
        }

        private void ApiStatusCard_MouseLeftButtonUp(object sender, MouseButtonEventArgs e)
        {
            NavView.Navigate(typeof(ApiPage));
        }
    }
}
