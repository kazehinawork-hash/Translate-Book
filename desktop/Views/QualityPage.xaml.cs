using System.Windows;
using System.Windows.Controls;

namespace TranslateBook.Views;

public partial class QualityPage : Page
{
    public QualityPage()
    {
        InitializeComponent();
    }

    private void Page_Loaded(object sender, RoutedEventArgs e)
    {
        if (DataContext == null || DataContext is not ViewModels.MainViewModel)
        {
            var win = Window.GetWindow(this);
            if (win?.DataContext is ViewModels.MainViewModel winVm)
                DataContext = winVm;
            else if (Application.Current?.MainWindow?.DataContext is ViewModels.MainViewModel appVm)
                DataContext = appVm;
        }

        if (DataContext is ViewModels.MainViewModel vm && vm.QaBooks.Count == 0)
        {
            _ = vm.RefreshQualityDataCommand.ExecuteAsync(null);
        }
    }
}
