using System.ComponentModel;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using Microsoft.Win32;

namespace TranslateBook.Views;

public partial class AudioPage : Page
{
    private ViewModels.MainViewModel? _subscribedVm;

    public AudioPage()
    {
        InitializeComponent();
        Unloaded += AudioPage_Unloaded;
    }

    private void AudioPage_Unloaded(object sender, RoutedEventArgs e)
    {
        if (_subscribedVm != null)
        {
            _subscribedVm.PropertyChanged -= Vm_PropertyChanged;
            _subscribedVm = null;
        }
    }

    private void Page_Loaded(object sender, RoutedEventArgs e)
    {
        if (DataContext == null)
            DataContext = Window.GetWindow(this)?.DataContext;

        if (DataContext is ViewModels.MainViewModel vm)
        {
            if (_subscribedVm != null && !ReferenceEquals(_subscribedVm, vm))
                _subscribedVm.PropertyChanged -= Vm_PropertyChanged;
            if (!ReferenceEquals(_subscribedVm, vm))
            {
                vm.PropertyChanged += Vm_PropertyChanged;
                _subscribedVm = vm;
            }
            ScrollToSelectedAudioBook();
        }
    }

    private void BrowseVoiceSource_Click(object sender, RoutedEventArgs e)
    {
        if (DataContext is not ViewModels.MainViewModel vm) return;
        var dlg = new OpenFileDialog
        {
            Title = "Chọn file audio nguồn để clone giọng",
            Filter = "Audio (*.mp3;*.wav;*.m4a;*.flac)|*.mp3;*.wav;*.m4a;*.flac|Tất cả|*.*",
        };
        if (dlg.ShowDialog() == true)
            vm.VoiceSourcePath = dlg.FileName;
    }

    private void Vm_PropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(ViewModels.MainViewModel.SelectedAudioBook))
            ScrollToSelectedAudioBook();
    }

    private void ScrollToSelectedAudioBook()
    {
        if (DataContext is not ViewModels.MainViewModel vm
            || vm.SelectedAudioBook == null
            || AudioBooksItemsControl == null)
            return;

        Dispatcher.InvokeAsync(() =>
        {
            if (AudioBooksItemsControl.ItemContainerGenerator.ContainerFromItem(vm.SelectedAudioBook) is FrameworkElement container)
                container.BringIntoView();
        }, DispatcherPriority.Loaded);
    }

    private void BrowseModelDir_Click(object sender, RoutedEventArgs e)
    {
        if (DataContext is not ViewModels.MainViewModel vm) return;
        var dlg = new OpenFolderDialog { Title = "Chọn thư mục Model LoRA (--model-dir)" };
        if (dlg.ShowDialog() == true)
            vm.AudioModelDir = dlg.FolderName;
    }

    private void BrowseOutDir_Click(object sender, RoutedEventArgs e)
    {
        if (DataContext is not ViewModels.MainViewModel vm) return;
        var dlg = new OpenFolderDialog { Title = "Chọn thư mục xuất thử nghiệm (--out-dir)" };
        if (dlg.ShowDialog() == true)
            vm.AudioOutDir = dlg.FolderName;
    }

    private void ClearOutDir_Click(object sender, RoutedEventArgs e)
    {
        if (DataContext is ViewModels.MainViewModel vm)
            vm.AudioOutDir = "";
    }

    /// <summary>Số cột thẻ sách theo độ rộng: &lt;560 → 1, &lt;900 → 2, còn lại 3.</summary>
    private void AudioBooksItemsControl_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (!e.WidthChanged) return;
        int cols = e.NewSize.Width < 560 ? 1 : (e.NewSize.Width < 900 ? 2 : 3);
        if (AudioBooksItemsControl.Tag is int cur && cur == cols) return;
        AudioBooksItemsControl.Tag = cols;
        var panel = new FrameworkElementFactory(typeof(System.Windows.Controls.Primitives.UniformGrid));
        panel.SetValue(System.Windows.Controls.Primitives.UniformGrid.ColumnsProperty, cols);
        AudioBooksItemsControl.ItemsPanel = new ItemsPanelTemplate(panel);
    }
}
