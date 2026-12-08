using System;
using System.IO;

namespace TranslateBook.Services;

public static class ProjectHelper
{
    public const string RootEnvVar = "TRANSLATE_BOOK_ROOT";

    /// <summary>Thông báo lỗi chi tiết nếu lần tìm ProjectRoot gần nhất thất bại.</summary>
    public static string LastFindError { get; private set; } = "";

    public static bool IsValidProjectRoot(string? candidate)
    {
        if (string.IsNullOrWhiteSpace(candidate) || !Directory.Exists(candidate))
            return false;

        return File.Exists(Path.Combine(candidate, "AGENTS.md"))
            && Directory.Exists(Path.Combine(candidate, "scripts"));
    }

    public static string FindProjectRoot(string? configuredRootOverride = null)
    {
        LastFindError = "";

        // 1. Ưu tiên cấu hình truyền vào (nếu có)
        if (!string.IsNullOrWhiteSpace(configuredRootOverride))
        {
            var full = Path.GetFullPath(configuredRootOverride.Trim());
            if (IsValidProjectRoot(full))
                return full;
        }

        // 2. Biến môi trường TRANSLATE_BOOK_ROOT
        var envRoot = Environment.GetEnvironmentVariable(RootEnvVar);
        if (!string.IsNullOrWhiteSpace(envRoot))
        {
            var full = Path.GetFullPath(envRoot.Trim());
            if (IsValidProjectRoot(full))
                return full;

            LastFindError = $"Biến môi trường {RootEnvVar}='{envRoot}' không hợp lệ (thiếu AGENTS.md hoặc thư mục scripts/).";
            return "";
        }

        // 3. Đi ngược lên từ thư mục chạy exe và thư mục làm việc hiện tại
        foreach (var startDir in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
        {
            var dir = startDir;
            while (!string.IsNullOrEmpty(dir))
            {
                if (IsValidProjectRoot(dir))
                    return dir;

                // Hỗ trợ trường hợp chạy trong desktop/ (kiểm tra thư mục cha chứa AGENTS.md + scripts/)
                if (File.Exists(Path.Combine(dir, "TranslateBook.csproj")))
                {
                    var parent = Path.GetDirectoryName(dir);
                    if (IsValidProjectRoot(parent))
                        return parent!;
                }

                dir = Path.GetDirectoryName(dir);
            }
        }

        LastFindError = $"Không tìm thấy thư mục gốc dự án (chứa AGENTS.md và scripts/) từ '{AppContext.BaseDirectory}'. Hãy đặt biến môi trường {RootEnvVar}.";
        return "";
    }
}
