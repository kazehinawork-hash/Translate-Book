using System.Collections.Generic;

namespace TranslateBook.Models;

public class ApiConfig
{
    public string ActiveProvider { get; set; } = "custom_1";
    public Dictionary<string, ProviderConfig> Providers { get; set; } = new()
    {
        ["gemini"] = new() { Model = "gemini-3.6-flash" },
        ["deepseek"] = new() { Model = "deepseek-chat", BaseUrl = "https://api.deepseek.com/v1" },
        ["custom_1"] = new() { Model = "minimax/minimax-m3-free", BaseUrl = "https://api.commandcode.ai/provider/v1" },
        ["custom_2"] = new() { Model = "deepseek/deepseek-chat", BaseUrl = "https://api.commandcode.ai/provider/v1" },
        ["custom_3"] = new() { Model = "qwen/qwen-2.5-72b-instruct", BaseUrl = "https://api.commandcode.ai/provider/v1" },
        ["custom_4"] = new() { Model = "claude-3-5-sonnet", BaseUrl = "https://api.commandcode.ai/provider/v1" },
        ["custom_5"] = new() { Model = "gpt-4o-mini", BaseUrl = "https://api.commandcode.ai/provider/v1" },
    };

    /// <summary>Cấu hình Audiobook lưu cùng file config (tương thích ngược JSON).</summary>
    public AudioSettings Audio { get; set; } = new();
}

public class ProviderConfig
{
    public string ApiKey { get; set; } = "";
    public string Model { get; set; } = "";
    public string BaseUrl { get; set; } = "";
    public string Name { get; set; } = ""; // Tên gợi nhớ do người dùng đặt (ví dụ: Key chính, Key dự phòng...)
}

public class AudioSettings
{
    public bool UseGpu { get; set; } = true;
    public int BatchSize { get; set; } = 32;
    public double Temperature { get; set; } = 0.3;
    public int TopK { get; set; } = 10;
    public string Bitrate { get; set; } = "128k";
    public bool ReadTitles { get; set; } = true;
    public bool MergeChapters { get; set; } = false;
    public bool ForceRegenerate { get; set; } = false;
    public bool MusicAuto { get; set; } = true;
    public double MusicVolume { get; set; } = 0.15;

    // Tuỳ chọn pipeline VieNeu 3.8.6 + ASR QA
    public bool AsrCheck { get; set; } = false;
    public double AsrCerMax { get; set; } = 0.15;
    public int AsrRetries { get; set; } = 2;
    public string RefDenoise { get; set; } = "auto";
    public string ModelDir { get; set; } = "";
    public string OutDir { get; set; } = "";

    // Chế độ giao diện Audiobook cho người mới (mặc định Cơ bản) & Preset chất lượng
    public bool IsAdvancedMode { get; set; } = false;
    public string QualityPreset { get; set; } = "standard";
}
