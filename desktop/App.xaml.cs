using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Threading;
using Wpf.Ui.Appearance;

namespace TranslateBook;

public partial class App : Application
{
    private static readonly string LocalAppData = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "TranslateBook");

    private static DateTime _lastErrorDialogUtc = DateTime.MinValue;
    private static int _isShowingErrorDialog = 0;

    public App()
    {
        Directory.CreateDirectory(LocalAppData);

        this.DispatcherUnhandledException += OnDispatcherUnhandledException;
        AppDomain.CurrentDomain.UnhandledException += OnCurrentDomainUnhandledException;
        TaskScheduler.UnobservedTaskException += OnUnobservedTaskException;
    }

    private static string GetAppVersion()
    {
        return Assembly.GetExecutingAssembly().GetName().Version?.ToString() ?? "unknown";
    }

    private static string AppendCrashLog(string source, Exception ex)
    {
        var logPath = Path.Combine(LocalAppData, "crash.log");
        try
        {
            var entry = $"[{source}] {DateTimeOffset.Now:yyyy-MM-dd HH:mm:ss zzz} | v{GetAppVersion()}\n{ex}\n\n";
            File.AppendAllText(logPath, entry);
        }
        catch
        {
            // Tránh throw thứ cấp khi không ghi được đĩa
        }
        return logPath;
    }

    private void OnDispatcherUnhandledException(object sender, DispatcherUnhandledExceptionEventArgs e)
    {
        var logPath = AppendCrashLog("UI Thread", e.Exception);
        // Tránh crash ứng dụng và chặn vòng lặp vô hạn
        e.Handled = true;

        // Chống spam hộp thoại: tối đa 1 lần mỗi 5 giây và không chồng chéo
        var now = DateTime.UtcNow;
        if ((now - _lastErrorDialogUtc).TotalSeconds < 5)
            return;
        if (Interlocked.CompareExchange(ref _isShowingErrorDialog, 1, 0) != 0)
            return;

        try
        {
            _lastErrorDialogUtc = now;
            if (MainWindow is Views.MainWindow mw && mw.IsLoaded)
            {
                mw.ShowSnackbar($"Lỗi giao diện: {e.Exception.Message} (đã ghi crash.log)", isError: true);
            }

            var choice = MessageBox.Show(
                $"Ứng dụng gặp lỗi không mong muốn:\n\n{e.Exception.Message}\n\nChi tiết đã được lưu vào:\n{logPath}\n\nBạn có muốn mở file crash.log để xem chi tiết không?",
                "Translate Book — Cảnh báo lỗi",
                MessageBoxButton.YesNo,
                MessageBoxImage.Warning);

            if (choice == MessageBoxResult.Yes && File.Exists(logPath))
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = logPath,
                    UseShellExecute = true
                });
            }
        }
        catch
        {
            // Tránh exception thứ cấp trong handler
        }
        finally
        {
            Interlocked.Exchange(ref _isShowingErrorDialog, 0);
        }
    }

    private static void OnCurrentDomainUnhandledException(object sender, UnhandledExceptionEventArgs e)
    {
        if (e.ExceptionObject is Exception ex)
        {
            AppendCrashLog("AppDomain", ex);
        }
    }

    private static void OnUnobservedTaskException(object? sender, UnobservedTaskExceptionEventArgs e)
    {
        AppendCrashLog("UnobservedTask", e.Exception);
        e.SetObserved();
    }

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        // Đồng bộ giao diện với theme hệ thống (dark/light) một lần.
        ApplicationThemeManager.ApplySystemTheme();
    }

    protected override void OnExit(ExitEventArgs e)
    {
        try
        {
            Services.AudioPlayerService.Instance.Dispose();
        }
        catch { }
        base.OnExit(e);
    }
}
