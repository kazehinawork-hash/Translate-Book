using System.Collections.Generic;
using System.Windows;
using TranslateBook.Services;
using Wpf.Ui.Controls;

namespace TranslateBook.Views.Controls;

public partial class AudioOverwriteConfirmDialog : FluentWindow
{
    public AudioGenerationChoice SelectedChoice { get; private set; } = AudioGenerationChoice.Cancel;
    public bool IsOverwriteConfirmed => ChkUnderstandOverwrite.IsChecked == true;

    public AudioOverwriteConfirmDialog(
        string bookTitle,
        AudioGenerationPlan plan,
        string targetVoice,
        IReadOnlyList<string>? existingSidecarVoices,
        int totalExistingMp3Count = -1,
        int missingSidecarCount = -1)
    {
        InitializeComponent();

        TxtBookTitle.Text = string.IsNullOrWhiteSpace(plan.ChapterScopeDescription)
            ? bookTitle
            : $"{bookTitle} ({plan.ChapterScopeDescription})";

        TxtDialogHeading.Text = AudioGenerationHelper.BuildDialogHeadingText(plan);
        TxtOverwriteWarning.Text = AudioGenerationHelper.BuildOverwriteWarningText(plan);
        ChkUnderstandOverwrite.Content = AudioGenerationHelper.BuildOverwriteCheckboxText(plan);
        BtnOverwriteAll.Content = AudioGenerationHelper.BuildOverwriteButtonText(plan);

        string effectiveVoice = string.IsNullOrWhiteSpace(targetVoice) ? "giọng mặc định" : targetVoice;
        TxtTargetVoice.Text = $"Giọng sẽ dùng: {effectiveVoice}";

        int effMp3Count = totalExistingMp3Count >= 0 ? totalExistingMp3Count : plan.ExistingMp3Count;
        var mismatchNote = AudioGenerationHelper.BuildVoiceMismatchNotice(
            targetVoice, existingSidecarVoices, effMp3Count, missingSidecarCount);
        if (!string.IsNullOrWhiteSpace(mismatchNote))
        {
            TxtVoiceComparison.Text = mismatchNote;
            TxtVoiceComparison.Visibility = Visibility.Visible;
            if (!mismatchNote.StartsWith("⚠️"))
                TxtVoiceComparison.Foreground = (System.Windows.Media.Brush)FindResource("TextFillColorSecondaryBrush");
        }

        if (plan.CanCreateMissingOnly)
        {
            BtnMissingOnly.Content = plan.MissingChaptersCount > 0
                ? $"Chỉ tạo {plan.MissingChaptersCount} chương còn thiếu"
                : "Chỉ tạo các chương còn thiếu";
            BtnMissingOnly.IsEnabled = true;
        }
        else
        {
            BtnMissingOnly.Content = "Không còn chương thiếu";
            BtnMissingOnly.IsEnabled = false;
            BtnMissingOnly.IsDefault = false;
        }
    }

    private void FinishWithResult(bool? result)
    {
        try { DialogResult = result; } catch { }
        Close();
    }

    private void BtnMissingOnly_Click(object sender, RoutedEventArgs e)
    {
        SelectedChoice = AudioGenerationChoice.MissingOnly;
        FinishWithResult(true);
    }

    private void BtnOverwriteAll_Click(object sender, RoutedEventArgs e)
    {
        if (!IsOverwriteConfirmed) return;
        SelectedChoice = AudioGenerationChoice.OverwriteAll;
        FinishWithResult(true);
    }

    private void BtnCancel_Click(object sender, RoutedEventArgs e)
    {
        SelectedChoice = AudioGenerationChoice.Cancel;
        FinishWithResult(false);
    }
}
