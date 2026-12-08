using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using TranslateBook.Models;

namespace TranslateBook.Services;

public static class ConfigService
{
    private const string DpapiPrefix = "dpapi:";
    private static readonly byte[] DpapiEntropy = Encoding.UTF8.GetBytes("TranslateBook.ApiKey.v1");

    private static readonly string ConfigDir = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
        ".translate_book");
    private static readonly string ConfigFile = Path.Combine(ConfigDir, "config.json");

    private static readonly JsonSerializerOptions JsonOpts = new() { WriteIndented = true };

    public static string GetConfigFilePath() => ConfigFile;

    /// <summary>Che API key khi hiển thị trong log/thông báo lỗi (abcd…wxyz).</summary>
    public static string MaskApiKey(string? key)
    {
        if (string.IsNullOrWhiteSpace(key)) return "(trống)";
        var t = key.Trim();
        if (t.Length <= 8) return new string('*', t.Length);
        return $"{t[..4]}…{t[^4..]}";
    }

    public static string ProtectString(string? plainText)
    {
        if (string.IsNullOrEmpty(plainText)) return "";
        if (plainText.StartsWith(DpapiPrefix, StringComparison.Ordinal))
            return plainText;

        var bytes = Encoding.UTF8.GetBytes(plainText);
        var protectedBytes = ProtectedData.Protect(bytes, DpapiEntropy, DataProtectionScope.CurrentUser);
        return DpapiPrefix + Convert.ToBase64String(protectedBytes);
    }

    public static string UnprotectString(string? storedValue)
    {
        if (string.IsNullOrEmpty(storedValue)) return "";
        if (!storedValue.StartsWith(DpapiPrefix, StringComparison.Ordinal))
            return storedValue;

        try
        {
            var b64 = storedValue[DpapiPrefix.Length..];
            var protectedBytes = Convert.FromBase64String(b64);
            var plainBytes = ProtectedData.Unprotect(protectedBytes, DpapiEntropy, DataProtectionScope.CurrentUser);
            return Encoding.UTF8.GetString(plainBytes);
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[ConfigService.UnprotectString] Giải mã DPAPI thất bại: {ex.Message}");
            return "";
        }
    }

    public static ApiConfig Load() => LoadFrom(ConfigFile);

    public static ApiConfig LoadFrom(string configFilePath)
    {
        var dir = Path.GetDirectoryName(configFilePath);
        if (!string.IsNullOrEmpty(dir))
            Directory.CreateDirectory(dir);

        if (File.Exists(configFilePath))
        {
            try
            {
                var json = File.ReadAllText(configFilePath, Encoding.UTF8);
                var cfg = JsonSerializer.Deserialize<ApiConfig>(json) ?? new ApiConfig();
                cfg.Audio ??= new AudioSettings();
                if (cfg.Providers != null)
                {
                    foreach (var kv in cfg.Providers)
                    {
                        if (kv.Value != null && !string.IsNullOrEmpty(kv.Value.ApiKey))
                        {
                            kv.Value.ApiKey = UnprotectString(kv.Value.ApiKey);
                        }
                    }
                }
                return cfg;
            }
            catch (Exception ex)
            {
                Debug.WriteLine($"[ConfigService.LoadFrom] Lỗi đọc cấu hình, sao lưu .bak: {ex.Message}");
                var backup = configFilePath + ".bak." + DateTime.Now.ToString("yyyyMMdd-HHmmss");
                try { File.Copy(configFilePath, backup, overwrite: true); } catch { }
                try { File.Delete(configFilePath); } catch { }
                var fallback = new ApiConfig();
                WriteAtomic(configFilePath, JsonSerializer.Serialize(fallback, JsonOpts));
                return fallback;
            }
        }
        return new ApiConfig();
    }

    public static void Save(ApiConfig config) => SaveTo(config, ConfigFile, encryptApiKeysWithDpapi: false);

    /// <summary>
    /// Lưu cấu hình nguyên tử (file tạm + File.Move overwrite).
    /// Lưu ý: Mặc định giữ ApiKey plaintext để giữ tương thích với scripts/audiobook/suggest_music.py
    /// vốn đọc trực tiếp ~/.translate_book/config.json; chỉ bật encryptApiKeysWithDpapi=true khi
    /// phía Python cũng đã hỗ trợ giải mã hoặc dùng tách cấu hình.
    /// </summary>
    public static void SaveTo(ApiConfig config, string configFilePath, bool encryptApiKeysWithDpapi = false)
    {
        var dir = Path.GetDirectoryName(configFilePath);
        if (!string.IsNullOrEmpty(dir))
            Directory.CreateDirectory(dir);

        // Clone nhẹ để không làm biến đổi ApiKey đang giữ trong đối tượng truyền vào
        var toWrite = new ApiConfig
        {
            ActiveProvider = config.ActiveProvider,
            Audio = config.Audio ?? new AudioSettings(),
            Providers = new Dictionary<string, ProviderConfig>()
        };

        if (config.Providers != null)
        {
            foreach (var (k, v) in config.Providers)
            {
                if (v == null) continue;
                var plainKey = UnprotectString(v.ApiKey);
                toWrite.Providers[k] = new ProviderConfig
                {
                    ApiKey = encryptApiKeysWithDpapi ? ProtectString(plainKey) : plainKey,
                    Model = v.Model,
                    BaseUrl = v.BaseUrl,
                    Name = v.Name
                };
            }
        }

        var json = JsonSerializer.Serialize(toWrite, JsonOpts);
        WriteAtomic(configFilePath, json);
    }

    private static void WriteAtomic(string targetPath, string content)
    {
        var tempPath = targetPath + ".tmp." + Guid.NewGuid().ToString("N");
        File.WriteAllText(tempPath, content, new UTF8Encoding(false));
        File.Move(tempPath, targetPath, overwrite: true);
    }

    public static ProviderConfig? GetProvider(string name)
    {
        var config = Load();
        return config.Providers.GetValueOrDefault(name);
    }
}
