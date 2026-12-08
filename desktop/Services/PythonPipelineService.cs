using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace TranslateBook.Services;

public sealed record AudiobookCapabilities(bool SupportsModelDir, bool SupportsOutDir, bool SupportsAsrCheck);

public class PythonPipelineService
{
    private readonly string _projectRoot;
    private readonly string _pythonExe;
    private readonly SemaphoreSlim _processSemaphore = new(1, 1);
    private readonly object _processSync = new();
    private Process? _currentProcess;
    private AudiobookCapabilities? _cachedCapabilities;

    public event Action<string>? OutputReceived;
    public event Action<string>? ErrorReceived;

    public Process? CurrentProcess
    {
        get { lock (_processSync) return _currentProcess; }
        private set { lock (_processSync) _currentProcess = value; }
    }

    public PythonPipelineService(string projectRoot)
    {
        _projectRoot = projectRoot;
        var venvPython = Path.Combine(projectRoot, ".venv", "Scripts", "python.exe");
        _pythonExe = File.Exists(venvPython) ? venvPython : "python";
    }

    public string GetVieneuPythonPath()
    {
        var vieneuPython = Path.Combine(_projectRoot, "working", "venv-vieneu", "Scripts", "python.exe");
        return vieneuPython;
    }

    /// <summary>
    /// Tạo ProcessStartInfo sử dụng ArgumentList riêng lẻ (tránh lỗi thoát dấu cách, dấu nháy, ký tự CJK/Việt, dấu '\' cuối).
    /// </summary>
    public static ProcessStartInfo BuildScriptStartInfo(
        string pythonExe, string scriptFullPath, string workingDirectory, IEnumerable<string> args)
    {
        var psi = new ProcessStartInfo
        {
            FileName = pythonExe,
            WorkingDirectory = workingDirectory,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
            CreateNoWindow = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        psi.ArgumentList.Add("-u");
        psi.ArgumentList.Add(scriptFullPath);
        if (args != null)
        {
            foreach (var arg in args)
            {
                if (arg != null)
                    psi.ArgumentList.Add(arg);
            }
        }
        psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        psi.EnvironmentVariables["PYTHONUTF8"] = "1";
        return psi;
    }

    [Obsolete("Dùng overload RunScriptAsync(string, IEnumerable<string>, ...) để tránh lỗi thoát ký tự dòng lệnh.")]
    public Task<bool> RunScriptAsync(string scriptPath, string args = "",
        CancellationToken ct = default, string? pythonExe = null)
    {
        return RunScriptAsync(scriptPath, SplitCommandLineArgs(args), ct, pythonExe);
    }

    public async Task<bool> RunScriptAsync(string scriptPath, IEnumerable<string> args,
        CancellationToken ct = default, string? pythonExe = null)
    {
        if (!await _processSemaphore.WaitAsync(0, ct))
        {
            ErrorReceived?.Invoke("Đang có script khác chạy, vui lòng đợi.");
            return false;
        }

        try
        {
            var fullPath = Path.Combine(_projectRoot, "scripts", scriptPath);
            if (!File.Exists(fullPath))
            {
                ErrorReceived?.Invoke($"Không tìm thấy script: {fullPath}");
                return false;
            }

            var exe = pythonExe ?? _pythonExe;
            var psi = BuildScriptStartInfo(exe, fullPath, _projectRoot, args);

            using var process = new Process { StartInfo = psi };

            process.OutputDataReceived += (s, e) =>
            {
                if (e.Data != null) OutputReceived?.Invoke(e.Data);
            };
            process.ErrorDataReceived += (s, e) =>
            {
                if (e.Data != null) ErrorReceived?.Invoke(e.Data);
            };

            try
            {
                process.Start();
                CurrentProcess = process;
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();

                await process.WaitForExitAsync(ct);
                return process.ExitCode == 0;
            }
            catch (OperationCanceledException)
            {
                SafeKillAndWait(process);
                return false;
            }
            finally
            {
                lock (_processSync)
                {
                    if (ReferenceEquals(_currentProcess, process))
                        _currentProcess = null;
                }
            }
        }
        finally
        {
            _processSemaphore.Release();
        }
    }

    public void KillCurrentProcess()
    {
        Process? proc;
        lock (_processSync)
        {
            proc = _currentProcess;
            _currentProcess = null;
        }
        SafeKillAndWait(proc);
    }

    private static void SafeKillAndWait(Process? proc)
    {
        if (proc == null) return;
        try
        {
            if (!proc.HasExited)
            {
                proc.Kill(entireProcessTree: true);
                proc.WaitForExit(3000);
            }
        }
        catch (ObjectDisposedException)
        {
            // Process đã dispose
        }
        catch (InvalidOperationException)
        {
            // Process chưa start hoặc đã thoát
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[PythonPipelineService.SafeKillAndWait] {ex.Message}");
        }
    }

    /// <summary>Tách chuỗi tham số kiểu shell sang mảng token cho các caller legacy.</summary>
    public static IReadOnlyList<string> SplitCommandLineArgs(string? commandLine)
    {
        var result = new List<string>();
        if (string.IsNullOrWhiteSpace(commandLine)) return result;

        var current = new StringBuilder();
        bool inQuotes = false;
        bool hasToken = false;

        for (int i = 0; i < commandLine.Length; i++)
        {
            char c = commandLine[i];
            if (c == '"')
            {
                inQuotes = !inQuotes;
                hasToken = true;
            }
            else if (char.IsWhiteSpace(c) && !inQuotes)
            {
                if (hasToken)
                {
                    result.Add(current.ToString());
                    current.Clear();
                    hasToken = false;
                }
            }
            else if (c == '\\' && i + 1 < commandLine.Length && commandLine[i + 1] == '"')
            {
                current.Append('"');
                hasToken = true;
                i++;
            }
            else
            {
                current.Append(c);
                hasToken = true;
            }
        }

        if (hasToken)
            result.Add(current.ToString());

        return result;
    }

    /// <summary>Phát hiện cờ CLI thực tế từ `audiobook_long.py --help` (A4).</summary>
    public async Task<AudiobookCapabilities> DetectAudiobookCapabilitiesAsync(CancellationToken ct = default)
    {
        if (_cachedCapabilities != null)
            return _cachedCapabilities;

        var vieneuPython = GetVieneuPythonPath();
        var scriptPath = Path.Combine(_projectRoot, "scripts", "audiobook", "audiobook_long.py");
        if (!File.Exists(vieneuPython) || !File.Exists(scriptPath))
        {
            return new AudiobookCapabilities(false, false, false);
        }

        try
        {
            var psi = BuildScriptStartInfo(vieneuPython, scriptPath, _projectRoot, new[] { "--help" });
            using var proc = new Process { StartInfo = psi };
            proc.Start();
            var stdoutTask = proc.StandardOutput.ReadToEndAsync(ct);
            var stderrTask = proc.StandardError.ReadToEndAsync(ct);
            await proc.WaitForExitAsync(ct);
            var text = (await stdoutTask) + "\n" + (await stderrTask);

            var caps = new AudiobookCapabilities(
                SupportsModelDir: text.Contains("--model-dir", StringComparison.Ordinal),
                SupportsOutDir: text.Contains("--out-dir", StringComparison.Ordinal),
                SupportsAsrCheck: text.Contains("--asr-check", StringComparison.Ordinal));
            _cachedCapabilities = caps;
            return caps;
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[DetectAudiobookCapabilitiesAsync] {ex.Message}");
            return new AudiobookCapabilities(false, false, false);
        }
    }

    public async Task<List<string>> GetChapterListAsync(string slug, string langHint = "auto")
    {
        var chapters = new List<string>();
        var chunksDir = Path.Combine(_projectRoot, "working", "chunks", slug);
        if (!Directory.Exists(chunksDir)) return chapters;

        try
        {
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var f in Directory.GetFiles(chunksDir, "chunk-*.json").OrderBy(x => x))
            {
                try
                {
                    var json = await File.ReadAllTextAsync(f);
                    using var doc = JsonDocument.Parse(json);
                    if (doc.RootElement.TryGetProperty("chapter", out var ch))
                    {
                        var name = ch.GetString();
                        if (!string.IsNullOrWhiteSpace(name) && seen.Add(name))
                            chapters.Add(name);
                    }
                }
                catch (Exception ex)
                {
                    Debug.WriteLine($"[GetChapterListAsync] Lỗi đọc {f}: {ex.Message}");
                }
            }
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[GetChapterListAsync] Lỗi quét {chunksDir}: {ex.Message}");
        }
        return chapters;
    }

    public static List<string> BuildAudiobookArguments(
        string slug,
        string temperature = "0.3",
        string topK = "10",
        string bitrate = "128k",
        bool readTitles = true,
        bool merge = false,
        bool force = false,
        string chapters = "",
        bool useGpu = true,
        int batchSize = 32,
        bool musicAuto = true,
        double musicVolume = 0.15,
        bool isSample = false,
        int sampleChars = 400,
        bool asrCheck = false,
        double asrCerMax = 0.15,
        int asrRetries = 2,
        string refDenoise = "auto",
        string? modelDir = null,
        string? outDir = null,
        string? voice = null)
    {
        var args = new List<string>
        {
            "--slug", slug,
            "--temperature", temperature,
            "--top-k", topK,
            "--bitrate", bitrate,
        };

        if (!string.IsNullOrWhiteSpace(voice))
        {
            args.Add("--voice");
            args.Add(voice.Trim());
        }

        if (useGpu)
        {
            args.Add("--gpu");
            args.Add("--batch-size");
            args.Add(batchSize.ToString(CultureInfo.InvariantCulture));
        }

        if (musicAuto)
        {
            args.Add("--music-auto");
            args.Add("--music-volume");
            args.Add(musicVolume.ToString("0.00", CultureInfo.InvariantCulture));
        }

        if (!readTitles) args.Add("--no-read-titles");
        if (merge) args.Add("--merge");
        if (force) args.Add("--force");

        if (isSample)
        {
            args.Add("--sample");
            args.Add("--sample-chars");
            args.Add(sampleChars.ToString(CultureInfo.InvariantCulture));
        }
        else if (!string.IsNullOrWhiteSpace(chapters))
        {
            var parsedNums = AudioGenerationHelper.ParseChapterNumbers(chapters);
            if (parsedNums.Count > 0)
            {
                args.Add("--chapter");
                foreach (var n in parsedNums)
                    args.Add(n.ToString(CultureInfo.InvariantCulture));
            }
            else
            {
                var parts = chapters.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                if (parts.Length > 0)
                {
                    args.Add("--chapter");
                    args.AddRange(parts);
                }
            }
        }

        if (!string.IsNullOrWhiteSpace(refDenoise))
        {
            args.Add("--ref-denoise");
            args.Add(refDenoise.Trim());
        }

        if (asrCheck)
        {
            args.Add("--asr-check");
            args.Add("--asr-cer-max");
            args.Add(asrCerMax.ToString("0.00", CultureInfo.InvariantCulture));
            args.Add("--asr-retries");
            args.Add(asrRetries.ToString(CultureInfo.InvariantCulture));
        }

        if (!string.IsNullOrWhiteSpace(modelDir))
        {
            args.Add("--model-dir");
            args.Add(modelDir.Trim());
        }

        if (!string.IsNullOrWhiteSpace(outDir))
        {
            args.Add("--out-dir");
            args.Add(outDir.Trim());
        }

        return args;
    }

    public async Task<bool> RunAudiobookAsync(
        string slug,
        string temperature = "0.3",
        string topK = "10",
        string bitrate = "128k",
        bool readTitles = true,
        bool merge = false,
        bool force = false,
        string chapters = "",
        bool useGpu = true,
        int batchSize = 32,
        bool musicAuto = true,
        double musicVolume = 0.15,
        bool isSample = false,
        int sampleChars = 400,
        bool asrCheck = false,
        double asrCerMax = 0.15,
        int asrRetries = 2,
        string refDenoise = "auto",
        string? modelDir = null,
        string? outDir = null,
        string? voice = null,
        CancellationToken ct = default)
    {
        var vieneuPython = GetVieneuPythonPath();
        if (!File.Exists(vieneuPython))
        {
            ErrorReceived?.Invoke($"[Lỗi] Không tìm thấy working/venv-vieneu. Chạy: python -m venv working/venv-vieneu && working/venv-vieneu/Scripts/pip install vieneu");
            return false;
        }

        var args = BuildAudiobookArguments(
            slug, temperature, topK, bitrate, readTitles, merge, force, chapters,
            useGpu, batchSize, musicAuto, musicVolume, isSample, sampleChars,
            asrCheck, asrCerMax, asrRetries, refDenoise, modelDir, outDir, voice);

        return await RunScriptAsync("audiobook/audiobook_long.py", args, ct, vieneuPython);
    }

    public Task<bool> RunAsrCheckAsync(IEnumerable<string> args, CancellationToken ct = default)
    {
        var vieneuPython = GetVieneuPythonPath();
        if (!File.Exists(vieneuPython))
        {
            ErrorReceived?.Invoke("[Lỗi] Không tìm thấy working/venv-vieneu để chạy asr_check.py.");
            return Task.FromResult(false);
        }
        return RunScriptAsync("audiobook/asr_check.py", args, ct, vieneuPython);
    }

    public Task<bool> RunDuplicateCheckAsync(string? slug = null, CancellationToken ct = default)
    {
        var args = string.IsNullOrWhiteSpace(slug)
            ? new[] { "--all" }
            : new[] { "--book", slug };
        return RunScriptAsync("qa/find_duplicate_passages.py", args, ct);
    }

    public Task<bool> RunTranslateHelperAsync(string chunksDir, string progressDir,
        string glossary, CancellationToken ct = default)
    {
        var args = new[] { "--interactive", "--chunks-dir", chunksDir, "--progress-dir", progressDir, "--glossary", glossary };
        return RunScriptAsync("translate/translate_helper.py", args, ct);
    }

    public Task<bool> RunPipelineAsync(string inputPath, string bookName, string lang = "auto",
        int fromStep = 1, int toStep = 10, bool force = false, string author = "",
        CancellationToken ct = default)
    {
        var args = new List<string>
        {
            "--input", inputPath,
            "--book", bookName,
            "--lang", lang,
            "--from-step", fromStep.ToString(CultureInfo.InvariantCulture),
            "--to-step", toStep.ToString(CultureInfo.InvariantCulture),
        };
        if (force) args.Add("--force");
        if (!string.IsNullOrWhiteSpace(author))
        {
            args.Add("--author");
            args.Add(author);
        }
        return RunScriptAsync("pipeline/run_pipeline.py", args, ct);
    }

    public Task<bool> RunExtractAsync(string inputPath, string slug, string lang = "auto",
        CancellationToken ct = default)
    {
        var ext = Path.GetExtension(inputPath).ToLowerInvariant();
        if (ext == ".pdf")
        {
            var args = new[] { "--input", inputPath, "--output", $"working/extracted/{slug}/raw.md", "--lang", lang, "--device", "cuda" };
            return RunScriptAsync("extract/mineru_extract.py", args, ct);
        }
        else if (ext == ".epub")
        {
            var args = new[] { "--input", inputPath, "--output", $"working/extracted/{slug}/raw.md" };
            return RunScriptAsync("extract/epub_extract.py", args, ct);
        }
        else
        {
            ErrorReceived?.Invoke($"Không hỗ trợ trích xuất file: {ext}");
            return Task.FromResult(false);
        }
    }

    public Task<bool> RunPostExtractQcAsync(string rawMdPath, string reportPath, string lang = "zh", CancellationToken ct = default)
    {
        var args = new[] { "--input", rawMdPath, "--report", reportPath, "--lang", lang };
        return RunScriptAsync("process/post_extract_qc.py", args, ct);
    }

    public Task<bool> RunOpenccAsync(string inputRaw, string outputRaw, string config = "t2s", CancellationToken ct = default)
    {
        var args = new[] { "--input", inputRaw, "--output", outputRaw, "--config", config };
        return RunScriptAsync("process/opencc_normalize.py", args, ct);
    }

    public Task<bool> RunChunkAsync(string rawMdPath, string outputDir,
        CancellationToken ct = default, int minChars = 800, int maxChars = 1600, string lang = "zh")
    {
        // Lưu ý: chunk_text.py mặc định --lang en (đếm theo từ). Sách ZH phải truyền --lang zh (đếm chữ Hán)
        var args = new[]
        {
            "--input", rawMdPath,
            "--output-dir", outputDir,
            "--strategy", "smart",
            "--lang", lang,
            "--min-chars", minChars.ToString(CultureInfo.InvariantCulture),
            "--max-chars", maxChars.ToString(CultureInfo.InvariantCulture)
        };
        return RunScriptAsync("process/chunk_text.py", args, ct);
    }

    public Task<bool> RunSkeletonAsync(string chunksDir, string progressDir,
        CancellationToken ct = default)
    {
        var args = new[] { "--chunks-dir", chunksDir, "--progress-dir", progressDir, "--force" };
        return RunScriptAsync("translate/init_trilingual_skeleton.py", args, ct);
    }

    public Task<bool> RunBookProfileAsync(string chunksDir, string progressDir, CancellationToken ct = default)
    {
        var args = new[] { "--chunks-dir", chunksDir, "--progress-dir", progressDir };
        return RunScriptAsync("translate/create_book_profile.py", args, ct);
    }

    public Task<bool> RunGlossaryAsync(string sourceDir, string bookName,
        string outputPath, CancellationToken ct = default)
    {
        var args = new[] { "--source-dir", sourceDir, "--book-name", bookName, "--output", outputPath };
        return RunScriptAsync("process/generate_glossary.py", args, ct);
    }

    public Task<bool> RunMergeAsync(string slug, string format = "trilingual",
        string outputDir = "", bool force = true, CancellationToken ct = default)
    {
        var progressDir = Path.Combine(_projectRoot, "working", "progress", slug);
        var args = new List<string> { "--progress-dir", progressDir, "--book-name", slug, "--format", format };
        if (force) args.Add("--force");
        if (!string.IsNullOrWhiteSpace(outputDir))
        {
            args.Add("--output-dir");
            args.Add(outputDir);
        }
        return RunScriptAsync("output/merge_chunks.py", args, ct);
    }

    public Task<bool> RunMakeEpubAsync(string mdPath, string title = "",
        string author = "", string resourcePath = "", CancellationToken ct = default)
    {
        var args = new List<string> { mdPath };
        if (!string.IsNullOrWhiteSpace(title))
        {
            args.Add("--title");
            args.Add(title);
        }
        if (!string.IsNullOrWhiteSpace(author))
        {
            args.Add("--author");
            args.Add(author);
        }
        if (!string.IsNullOrWhiteSpace(resourcePath))
        {
            args.Add("--resource-path");
            args.Add(resourcePath);
        }
        return RunScriptAsync("output/make_epub.py", args, ct);
    }

    public Task<bool> RunQaAsync(string source, string translation, string lang,
        string glossary = "", double threshold = 5.0, string reportPath = "",
        CancellationToken ct = default)
    {
        var args = new List<string>
        {
            "--source", source,
            "--translation", translation,
            "--lang", lang,
            "--threshold", threshold.ToString(CultureInfo.InvariantCulture)
        };
        if (!string.IsNullOrWhiteSpace(glossary))
        {
            args.Add("--glossary");
            args.Add(glossary);
        }
        if (!string.IsNullOrWhiteSpace(reportPath))
        {
            args.Add("--report");
            args.Add(reportPath);
        }
        return RunScriptAsync("qa/glossary_qa.py", args, ct);
    }

    public Task<bool> RunBatchQaAsync(string progressDir, int chunkId, CancellationToken ct = default)
    {
        var args = new[] { "--progress-dir", progressDir, "--chunk-id", chunkId.ToString(CultureInfo.InvariantCulture) };
        return RunScriptAsync("qa/batch_qa.py", args, ct);
    }

    public Task<bool> RunManageInputAsync(CancellationToken ct = default)
    {
        return RunScriptAsync("manage_input.py", Array.Empty<string>(), ct);
    }

    public Task<bool> RunMergeSentencesAsync(string inputMdPath, CancellationToken ct = default)
    {
        var args = new[] { "--input", inputMdPath };
        return RunScriptAsync("output/merge_sentences.py", args, ct);
    }

    [Obsolete("Dùng overload RunManageVoiceAsync(IEnumerable<string>, ...) để tránh lỗi thoát ký tự.")]
    public Task<bool> RunManageVoiceAsync(string subArgs, CancellationToken ct = default)
    {
        return RunManageVoiceAsync(SplitCommandLineArgs(subArgs), ct);
    }

    public Task<bool> RunManageVoiceAsync(IEnumerable<string> args, CancellationToken ct = default)
    {
        var vieneuPython = GetVieneuPythonPath();
        if (!File.Exists(vieneuPython))
        {
            ErrorReceived?.Invoke("[Lỗi] Không tìm thấy working/venv-vieneu. Chạy: pip install vieneu");
            return Task.FromResult(false);
        }
        return RunScriptAsync("audiobook/manage_voice.py", args, ct, vieneuPython);
    }

    public string GetActiveVoiceName()
    {
        var activeJson = Path.Combine(_projectRoot, "core", "voices", "active.json");
        if (!File.Exists(activeJson)) return "";
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(activeJson));
            if (doc.RootElement.TryGetProperty("name", out var n))
                return n.GetString()?.Trim() ?? "";
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[GetActiveVoiceName] {ex.Message}");
        }
        return "";
    }

    public Task<List<VoiceProfile>> GetVoiceProfilesAsync()
    {
        return Task.Run(() =>
        {
            var voicesDir = Path.Combine(_projectRoot, "core", "voices");
            return VoiceRecommender.LoadProfilesFromDirectory(voicesDir);
        });
    }

    public async Task<List<string>> GetVoiceListAsync()
    {
        var profiles = await GetVoiceProfilesAsync();
        var rec = VoiceRecommender.Recommend(profiles);
        var activeName = GetActiveVoiceName();

        var ordered = new List<string>();
        if (rec.Voice != null && !string.IsNullOrWhiteSpace(rec.Voice.Name))
            ordered.Add(rec.Voice.Name);

        foreach (var p in rec.RankedVoices)
        {
            if (!ordered.Contains(p.Name, StringComparer.OrdinalIgnoreCase))
                ordered.Add(p.Name);
        }

        if (!string.IsNullOrWhiteSpace(activeName) && !ordered.Contains(activeName, StringComparer.OrdinalIgnoreCase))
            ordered.Add(activeName);

        return ordered;
    }

    /// <summary>Tự phát hiện nhanh CUDA GPU qua nvidia-smi (timeout 2s, không làm treo UI).</summary>
    public static Task<(bool HasGpu, string GpuName)> DetectGpuAsync()
    {
        return Task.Run(() =>
        {
            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = "nvidia-smi",
                    UseShellExecute = false,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    CreateNoWindow = true,
                };
                psi.ArgumentList.Add("--query-gpu=name");
                psi.ArgumentList.Add("--format=csv,noheader");

                using var proc = Process.Start(psi);
                if (proc == null) return (false, "");
                var stdout = proc.StandardOutput.ReadToEnd();
                if (!proc.WaitForExit(2000))
                {
                    try { proc.Kill(); } catch { }
                    return (false, "");
                }

                if (proc.ExitCode == 0 && !string.IsNullOrWhiteSpace(stdout))
                {
                    var firstLine = stdout.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries).FirstOrDefault()?.Trim() ?? "";
                    if (!string.IsNullOrWhiteSpace(firstLine))
                        return (true, firstLine);
                }
            }
            catch (Exception ex)
            {
                Debug.WriteLine($"[DetectGpuAsync] {ex.Message}");
            }
            return (false, "");
        });
    }

    public async Task<bool> RunGitCommandAsync(IEnumerable<string> args, CancellationToken ct = default)
    {
        var psi = new ProcessStartInfo
        {
            FileName = "git",
            WorkingDirectory = _projectRoot,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        foreach (var a in args) psi.ArgumentList.Add(a);

        using var process = Process.Start(psi);
        if (process == null)
        {
            ErrorReceived?.Invoke("Không thể khởi động process git.");
            return false;
        }
        var output = await process.StandardOutput.ReadToEndAsync(ct);
        OutputReceived?.Invoke(output);
        await process.WaitForExitAsync(ct);
        return process.ExitCode == 0;
    }
}
