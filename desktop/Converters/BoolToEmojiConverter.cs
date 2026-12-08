using System;
using System.Globalization;
using System.Windows;
using System.Windows.Data;

namespace TranslateBook.Converters;

/// <summary>Converts a bool to a ✓/✗ emoji-ish glyph for stat tiles.</summary>
public class BoolToEmojiConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture)
        => value is true ? "✓" : "✗";

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture)
        => throw new NotSupportedException();
}

/// <summary>Ánh xạ mã trạng thái QA sang tiếng Việt cho DataGrid.</summary>
public class QaStatusToVietnameseConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture)
        => Services.QaStatusMapper.ToVietnamese(value as string);

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture)
        => throw new NotSupportedException();
}

/// <summary>Converts true -> Collapsed, false -> Visible (hữu ích khi ẩn panel lúc đã có dữ liệu).</summary>
public class InverseBoolToVisibilityConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture)
        => value is true ? Visibility.Collapsed : Visibility.Visible;

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture)
        => throw new NotSupportedException();
}
