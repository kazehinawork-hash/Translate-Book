using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Threading;

namespace TranslateBook.Converters;

/// <summary>Hiệu ứng nhẹ cho giao diện: thanh tiến trình chạy mượt, thẻ hiện lần lượt.</summary>
public static class UiMotion
{
    // ---- Thanh tiến trình mượt: dùng UiMotion.SmoothValue thay cho Value ----
    public static readonly DependencyProperty SmoothValueProperty = DependencyProperty.RegisterAttached(
        "SmoothValue", typeof(double), typeof(UiMotion), new PropertyMetadata(0.0, OnSmoothValueChanged));

    public static double GetSmoothValue(DependencyObject d) => (double)d.GetValue(SmoothValueProperty);
    public static void SetSmoothValue(DependencyObject d, double v) => d.SetValue(SmoothValueProperty, v);

    private static void OnSmoothValueChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        if (d is not System.Windows.Controls.Primitives.RangeBase bar) return;
        double to = (double)e.NewValue;
        // Lần gán đầu (hoặc chưa hiển thị) → đặt thẳng, tránh chạy từ 0 mỗi lần mở trang.
        if (!bar.IsLoaded || Math.Abs(to - bar.Value) < 0.01)
        {
            bar.BeginAnimation(System.Windows.Controls.Primitives.RangeBase.ValueProperty, null);
            bar.Value = to;
            return;
        }
        var anim = new DoubleAnimation(to, TimeSpan.FromMilliseconds(380))
        {
            EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut },
            FillBehavior = FillBehavior.HoldEnd
        };
        bar.BeginAnimation(System.Windows.Controls.Primitives.RangeBase.ValueProperty, anim);
    }

    // ---- Thẻ hiện lần lượt: UiMotion.Stagger="True" trên thẻ ----
    public static readonly DependencyProperty StaggerProperty = DependencyProperty.RegisterAttached(
        "Stagger", typeof(bool), typeof(UiMotion), new PropertyMetadata(false, OnStaggerChanged));

    public static bool GetStagger(DependencyObject d) => (bool)d.GetValue(StaggerProperty);
    public static void SetStagger(DependencyObject d, bool v) => d.SetValue(StaggerProperty, v);

    private static int _burst;
    private static DispatcherTimer? _resetTimer;

    private static void OnStaggerChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        if (d is not FrameworkElement fe) return;
        fe.Loaded -= OnCardLoaded;
        if ((bool)e.NewValue) fe.Loaded += OnCardLoaded;
    }

    private static void OnCardLoaded(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement fe) return;
        // Các thẻ nạp cùng một đợt (trong ~250ms) lệch nhau 45ms, tối đa 10 bậc.
        int step = Math.Min(_burst++, 10);
        _resetTimer ??= new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(250) };
        _resetTimer.Tick -= ResetBurst;
        _resetTimer.Tick += ResetBurst;
        _resetTimer.Stop();
        _resetTimer.Start();

        var begin = TimeSpan.FromMilliseconds(step * 45);
        var ease = new CubicEase { EasingMode = EasingMode.EaseOut };
        var shift = new TranslateTransform(0, 10);
        fe.RenderTransform = shift;
        fe.Opacity = 0;

        var fade = new DoubleAnimation(0, 1, TimeSpan.FromMilliseconds(260)) { BeginTime = begin, EasingFunction = ease, FillBehavior = FillBehavior.Stop };
        fade.Completed += (_, _) => fe.Opacity = 1;
        var slide = new DoubleAnimation(10, 0, TimeSpan.FromMilliseconds(260)) { BeginTime = begin, EasingFunction = ease, FillBehavior = FillBehavior.Stop };
        slide.Completed += (_, _) => fe.RenderTransform = Transform.Identity;
        fe.BeginAnimation(UIElement.OpacityProperty, fade);
        shift.BeginAnimation(TranslateTransform.YProperty, slide);
    }

    private static void ResetBurst(object? s, EventArgs e)
    {
        _burst = 0;
        _resetTimer?.Stop();
    }
}
