using System;
using System.ComponentModel;
using System.Globalization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using TranslateBook.Services;
using Wpf.Ui.Controls;

namespace TranslateBook.Views.Controls;

public partial class MiniAudioPlayerBar : UserControl
{
    public AudioPlayerService Player => AudioPlayerService.Instance;

    public event EventHandler? OpenReaderRequested;

    private bool _isDraggingSlider;
    private bool _isSyncingUi;

    public MiniAudioPlayerBar()
    {
        InitializeComponent();
        DataContext = this;
        Loaded += MiniAudioPlayerBar_Loaded;
        Unloaded += MiniAudioPlayerBar_Unloaded;
    }

    private void MiniAudioPlayerBar_Loaded(object sender, RoutedEventArgs e)
    {
        Player.PropertyChanged -= Player_PropertyChanged;
        Player.PropertyChanged += Player_PropertyChanged;
        SyncAllFromPlayer();
        UpdateResponsiveLayout(ActualWidth);
    }

    private void MiniAudioPlayerBar_Unloaded(object sender, RoutedEventArgs e)
    {
        Player.PropertyChanged -= Player_PropertyChanged;
    }

    private void MiniAudioPlayerBar_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (e.WidthChanged)
            UpdateResponsiveLayout(e.NewSize.Width);
    }

    private void UpdateResponsiveLayout(double width)
    {
        if (width <= 0) return;
        bool isNarrow = width < 1120;
        if (InfoColumn != null)
            InfoColumn.Width = new GridLength(isNarrow ? 168 : 225);
        if (WideAudioControls != null)
            WideAudioControls.Visibility = isNarrow ? Visibility.Collapsed : Visibility.Visible;
        if (BtnNarrowOptions != null)
            BtnNarrowOptions.Visibility = isNarrow ? Visibility.Visible : Visibility.Collapsed;
        if (TxtOpenReaderLabel != null)
            TxtOpenReaderLabel.Text = isNarrow ? "Đọc" : "Mở trình đọc";
    }

    private void Player_PropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (!Dispatcher.CheckAccess())
        {
            Dispatcher.InvokeAsync(() => Player_PropertyChanged(sender, e));
            return;
        }

        switch (e.PropertyName)
        {
            case nameof(AudioPlayerService.HasActiveSession):
                Visibility = Player.HasActiveSession ? Visibility.Visible : Visibility.Collapsed;
                if (!Player.HasActiveSession && NarrowOptionsPopup != null)
                    NarrowOptionsPopup.IsOpen = false;
                break;
            case nameof(AudioPlayerService.IsPlaying):
                IconPlayPause.Symbol = Player.IsPlaying ? SymbolRegular.Pause24 : SymbolRegular.Play24;
                break;
            case nameof(AudioPlayerService.DurationSeconds):
                ProgressSlider.Maximum = Player.DurationSeconds > 0 ? Player.DurationSeconds : 100;
                break;
            case nameof(AudioPlayerService.PositionSeconds):
                if (!_isDraggingSlider)
                {
                    _isSyncingUi = true;
                    ProgressSlider.Value = Math.Clamp(Player.PositionSeconds, 0, ProgressSlider.Maximum);
                    _isSyncingUi = false;
                }
                break;
            case nameof(AudioPlayerService.SpeedRatio):
                SyncSpeedCombos(Player.SpeedRatio);
                break;
            case nameof(AudioPlayerService.Volume):
                SyncVolumeSliders(Player.Volume);
                break;
        }
    }

    private void SyncAllFromPlayer()
    {
        Visibility = Player.HasActiveSession ? Visibility.Visible : Visibility.Collapsed;
        IconPlayPause.Symbol = Player.IsPlaying ? SymbolRegular.Pause24 : SymbolRegular.Play24;
        ProgressSlider.Maximum = Player.DurationSeconds > 0 ? Player.DurationSeconds : 100;
        if (!_isDraggingSlider)
        {
            _isSyncingUi = true;
            ProgressSlider.Value = Math.Clamp(Player.PositionSeconds, 0, ProgressSlider.Maximum);
            _isSyncingUi = false;
        }
        SyncSpeedCombos(Player.SpeedRatio);
        SyncVolumeSliders(Player.Volume);
    }

    private void SyncSpeedCombos(double speed)
    {
        _isSyncingUi = true;
        try
        {
            SelectComboBySpeed(CmbSpeed, speed);
            SelectComboBySpeed(CmbSpeedPopup, speed);
        }
        finally
        {
            _isSyncingUi = false;
        }
    }

    private static void SelectComboBySpeed(ComboBox? combo, double speed)
    {
        if (combo == null) return;
        foreach (ComboBoxItem item in combo.Items)
        {
            if (double.TryParse(item.Tag?.ToString(), NumberStyles.Float, CultureInfo.InvariantCulture, out double v)
                && Math.Abs(v - speed) < 0.05)
            {
                combo.SelectedItem = item;
                break;
            }
        }
    }

    private void SyncVolumeSliders(double vol)
    {
        _isSyncingUi = true;
        try
        {
            if (VolumeSlider != null) VolumeSlider.Value = vol;
            if (VolumeSliderPopup != null) VolumeSliderPopup.Value = vol;
        }
        finally
        {
            _isSyncingUi = false;
        }
    }

    private void BtnPrev_Click(object sender, RoutedEventArgs e) => Player.PreviousTrack();
    private void BtnNext_Click(object sender, RoutedEventArgs e) => Player.NextTrack();
    private void BtnPlayPause_Click(object sender, RoutedEventArgs e) => Player.TogglePlayPause();
    private void BtnSkipBack_Click(object sender, RoutedEventArgs e) => Player.SkipSeconds(-15);
    private void BtnSkipForward_Click(object sender, RoutedEventArgs e) => Player.SkipSeconds(15);

    private void ProgressSlider_DragStarted(object sender, DragStartedEventArgs e)
    {
        _isDraggingSlider = true;
        Player.SetDraggingSlider(true);
    }

    private void ProgressSlider_DragCompleted(object sender, DragCompletedEventArgs e)
    {
        _isDraggingSlider = false;
        Player.SetDraggingSlider(false);
        Player.SeekTo(ProgressSlider.Value);
    }

    private void ProgressSlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (_isSyncingUi) return;
        if (_isDraggingSlider)
            Player.PreviewDragPosition(ProgressSlider.Value);
    }

    private void CmbSpeed_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_isSyncingUi) return;
        ApplyComboSpeed(CmbSpeed);
    }

    private void CmbSpeedPopup_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_isSyncingUi) return;
        ApplyComboSpeed(CmbSpeedPopup);
    }

    private void ApplyComboSpeed(ComboBox? combo)
    {
        if (combo?.SelectedItem is ComboBoxItem item
            && double.TryParse(item.Tag?.ToString(), NumberStyles.Float, CultureInfo.InvariantCulture, out double speed))
        {
            Player.SetSpeedRatio(speed);
        }
    }

    private void VolumeSlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (_isSyncingUi || VolumeSlider == null) return;
        Player.SetVolume(VolumeSlider.Value);
    }

    private void VolumeSliderPopup_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (_isSyncingUi || VolumeSliderPopup == null) return;
        Player.SetVolume(VolumeSliderPopup.Value);
    }

    private void BtnNarrowOptions_Click(object sender, RoutedEventArgs e)
    {
        if (NarrowOptionsPopup != null)
            NarrowOptionsPopup.IsOpen = !NarrowOptionsPopup.IsOpen;
    }

    private void BtnOpenReader_Click(object sender, RoutedEventArgs e)
    {
        OpenReaderRequested?.Invoke(this, EventArgs.Empty);
    }

    private void BtnClose_Click(object sender, RoutedEventArgs e)
    {
        Player.StopAndCloseSession();
    }
}
