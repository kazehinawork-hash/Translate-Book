using System;
using System.Diagnostics;
using System.IO;
using TranslateBook.Models;
using TranslateBook.Services;
using Xunit;
using Xunit.Abstractions;

namespace TranslateBook.Tests;

public class ServiceAndQaTests : IDisposable
{
    private readonly string _tempDir;
    private readonly ITestOutputHelper _output;

    public ServiceAndQaTests(ITestOutputHelper output)
    {
        _output = output;
        _tempDir = Path.Combine(Path.GetTempPath(), "TB_ServiceTest_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(_tempDir);
    }

    public void Dispose()
    {
        try { if (Directory.Exists(_tempDir)) Directory.Delete(_tempDir, true); } catch { }
    }

    [Fact]
    public void BuildScriptStartInfo_PreservesSpacesQuotesUnicodeAndTrailingBackslash()
    {
        var args = new[]
        {
            "--slug", "做一个刚刚好的女子",
            "--title", "Đắc Nhân Tâm \"Bản Mới\"",
            "--out-dir", @"C:\Books\Sách Mới\"
        };

        var psi = PythonPipelineService.BuildScriptStartInfo(
            @"C:\Python\python.exe",
            @"E:\Translate Book\scripts\audiobook\audiobook_long.py",
            @"E:\Translate Book",
            args);

        Assert.Equal("", psi.Arguments);
        Assert.Equal("-u", psi.ArgumentList[0]);
        Assert.Equal(@"E:\Translate Book\scripts\audiobook\audiobook_long.py", psi.ArgumentList[1]);
        Assert.Equal("做一个刚刚好的女子", psi.ArgumentList[3]);
        Assert.Equal("Đắc Nhân Tâm \"Bản Mới\"", psi.ArgumentList[5]);
        Assert.Equal(@"C:\Books\Sách Mới\", psi.ArgumentList[7]);
    }

    [Fact]
    public void ConfigService_ReadsLegacyPlaintextAndRoundTripsDpapiAndAtomicSave()
    {
        var cfgPath = Path.Combine(_tempDir, "config.json");
        File.WriteAllText(cfgPath, """
            {
              "ActiveProvider": "deepseek",
              "Providers": {
                "deepseek": {
                  "ApiKey": "sk-legacy-plaintext-12345678",
                  "Model": "deepseek-chat",
                  "BaseUrl": "https://api.deepseek.com/v1"
                }
              }
            }
            """);

        // Đọc file plaintext cũ tương thích ngược
        var loaded = ConfigService.LoadFrom(cfgPath);
        Assert.Equal("sk-legacy-plaintext-12345678", loaded.Providers["deepseek"].ApiKey);

        // Lưu với DPAPI
        ConfigService.SaveTo(loaded, cfgPath, encryptApiKeysWithDpapi: true);
        var rawJson = File.ReadAllText(cfgPath);
        Assert.DoesNotContain("sk-legacy-plaintext-12345678", rawJson);
        Assert.Contains("dpapi:", rawJson);

        // Đọc lại giải mã đúng nguyên văn
        var reloaded = ConfigService.LoadFrom(cfgPath);
        Assert.Equal("sk-legacy-plaintext-12345678", reloaded.Providers["deepseek"].ApiKey);
    }

    [Fact]
    public void SanitizeSecret_MasksApiKeyAndQueryParam()
    {
        var secret = "sk-test-1234567890abcdef";
        var msg = $"Failed POST https://example.com/v1?key={secret} with token {secret}";
        var sanitized = ApiTranslationService.SanitizeSecret(msg, secret);

        Assert.DoesNotContain(secret, sanitized);
        Assert.Contains("sk-t…cdef", sanitized);
        Assert.Contains("?key=***", sanitized);
    }

    [Fact]
    public void ProjectHelper_SupportsValidOverrideAndReportsClearErrorOnInvalidRoot()
    {
        var validRoot = Path.Combine(_tempDir, "valid_repo");
        Directory.CreateDirectory(Path.Combine(validRoot, "scripts"));
        File.WriteAllText(Path.Combine(validRoot, "AGENTS.md"), "# AGENTS");

        Assert.Equal(validRoot, ProjectHelper.FindProjectRoot(validRoot));
        Assert.Equal("", ProjectHelper.LastFindError);

        var prevEnv = Environment.GetEnvironmentVariable(ProjectHelper.RootEnvVar);
        try
        {
            Environment.SetEnvironmentVariable(ProjectHelper.RootEnvVar, Path.Combine(_tempDir, "non_existent"));
            var missing = ProjectHelper.FindProjectRoot();
            Assert.Equal("", missing);
            Assert.Contains(ProjectHelper.RootEnvVar, ProjectHelper.LastFindError);
        }
        finally
        {
            Environment.SetEnvironmentVariable(ProjectHelper.RootEnvVar, prevEnv);
        }
    }

    [Fact]
    public void BookWarningService_DetectsNewerTextDuplicateAndMetadataMismatch()
    {
        var root = Path.Combine(_tempDir, "repo");
        var bookDir = Path.Combine(root, "output", "books", "Test Book");
        var finalDir = Path.Combine(bookDir, "final");
        var audioDir = Path.Combine(bookDir, "audiobook");
        var qaDir = Path.Combine(root, "working", "qa");
        Directory.CreateDirectory(finalDir);
        Directory.CreateDirectory(audioDir);
        Directory.CreateDirectory(qaDir);

        var mp3 = Path.Combine(audioDir, "ch01.mp3");
        File.WriteAllText(mp3, "fake-mp3");
        File.SetLastWriteTimeUtc(mp3, DateTime.UtcNow.AddMinutes(-10));

        var viMd = Path.Combine(finalDir, "vi.md");
        File.WriteAllText(viMd, "# Chapter 1\nNoi dung moi");
        File.SetLastWriteTimeUtc(viMd, DateTime.UtcNow);

        File.WriteAllText(Path.Combine(bookDir, "metadata.json"), """{"slug": "test-book", "has_audio": false}""");
        File.WriteAllText(Path.Combine(qaDir, "duplicate_passages.md"), """
            | Slug | File | Số khối lặp | Tổng ký tự lặp |
            |---|---|---:|---:|
            | `test-book` | `output\books\Test Book\final\vi.md` | 2 | 650 |
            """);

        var svc = new BookWarningService();
        var warn = svc.Evaluate(root, bookDir, "test-book", mp3Count: 1);

        Assert.True(warn.IsTextNewerThanAudio);
        Assert.True(warn.HasDuplicatePassages);
        Assert.Equal(2, warn.DuplicatePassageCount);
        Assert.True(warn.HasMetadataMismatch);
    }

    [Fact]
    public void QaReportService_LoadsSchemaV3ChapterJson()
    {
        var root = Path.Combine(_tempDir, "qa_repo");
        var qaSlugDir = Path.Combine(root, "working", "qa_audio", "demo-book");
        var bookAudioDir = Path.Combine(root, "output", "books", "Demo Book", "audiobook");
        Directory.CreateDirectory(qaSlugDir);
        Directory.CreateDirectory(bookAudioDir);
        File.WriteAllText(Path.Combine(root, "output", "books", "Demo Book", "metadata.json"),
            """{"slug": "demo-book", "title": "Demo Book", "has_audio": true}""");
        File.WriteAllText(Path.Combine(bookAudioDir, "ch01.mp3"), "mp3");

        File.WriteAllText(Path.Combine(qaSlugDir, "ch01.json"), """
            {
              "schema_version": 3,
              "slug": "demo-book",
              "chapter": 1,
              "title": "Chương 1",
              "status": "ok",
              "avg_cer": 0.032,
              "heavy_error_chunks": 1,
              "confirmed_heavy_chunks": 1,
              "light_error_chunks": 2,
              "scan_artifact_chunks": 1,
              "asr_gap_chunks": 0,
              "alignment_collapse_chunks": 0,
              "regen_recommended": true,
              "regen_severity": "nặng",
              "chunks": [
                {
                  "chunk_id": 0,
                  "cer": 0.45,
                  "suspect": true,
                  "error_type": "lặp",
                  "reason": "lặp cụm từ",
                  "text": "đây là đoạn kiểm tra",
                  "start_s": 12.5
                }
              ]
            }
            """);

        var list = QaReportService.LoadAllBooksQa(root);
        Assert.Single(list);
        var book = list[0];
        Assert.Equal("demo-book", book.Slug);
        Assert.Equal(1, book.HeavyErrorCount);
        Assert.Equal(2, book.LightErrorCount);
        Assert.Equal(1, book.RegenRecommendedCount);
        Assert.Single(book.Chapters);
        Assert.Equal(12.5, book.Chapters[0].WorstTimestampSeconds);
        Assert.True(book.Chapters[0].CanOpenMp3);
    }

    [Fact]
    public void Benchmark_Log20000Lines_BatchedQueueVsPerLineDispatcher()
    {
        double oldMs = 0;
        double newEnqueueMs = 0;
        double newUiFlushMs = 0;

        var done = new System.Threading.ManualResetEventSlim(false);
        Exception? threadEx = null;

        var staThread = new System.Threading.Thread(() =>
        {
            try
            {
                var rtbOld = new System.Windows.Controls.RichTextBox();
                var disp = System.Windows.Threading.Dispatcher.CurrentDispatcher;

                // Mô phỏng cách cũ: String += và Dispatcher.Invoke từng dòng (giới hạn đo 20.000 dòng)
                string oldLogText = "";
                var swOld = Stopwatch.StartNew();
                for (int i = 0; i < 20000; i++)
                {
                    int idx = i;
                    disp.Invoke(() =>
                    {
                        var line = $"[08:00:00] [INFO] [batch {idx % 40 + 1}/40] 2.1s | \"dong log mau {idx}\"";
                        oldLogText += line + "\n";
                        if (oldLogText.Length > 80_000)
                        {
                            var lines = oldLogText.Split('\n');
                            if (lines.Length > 2000) oldLogText = string.Join("\n", lines[^2000..]);
                        }
                        var p = new System.Windows.Documents.Paragraph(new System.Windows.Documents.Run(line));
                        if (rtbOld.Document.Blocks.Count > 800)
                            rtbOld.Document.Blocks.Remove(rtbOld.Document.Blocks.FirstBlock);
                        rtbOld.Document.Blocks.Add(p);
                    });
                }
                swOld.Stop();
                oldMs = swOld.Elapsed.TotalMilliseconds;

                // Cách mới: enqueue đa luồng + gom lô 800 dòng/tick
                var rtbNew = new System.Windows.Controls.RichTextBox();
                var queue = new System.Collections.Concurrent.ConcurrentQueue<string>();
                var swEnq = Stopwatch.StartNew();
                for (int i = 0; i < 20000; i++)
                {
                    queue.Enqueue($"[08:00:00] [INFO] [batch {i % 40 + 1}/40] 2.1s | \"dong log mau {i}\"");
                }
                swEnq.Stop();
                newEnqueueMs = swEnq.Elapsed.TotalMilliseconds;

                string newLogText = "";
                var swFlush = Stopwatch.StartNew();
                while (!queue.IsEmpty)
                {
                    var sb = new System.Text.StringBuilder();
                    int count = 0;
                    var batch = new System.Collections.Generic.List<string>(800);
                    while (count < 800 && queue.TryDequeue(out var item))
                    {
                        batch.Add(item);
                        sb.AppendLine(item);
                        count++;
                    }
                    newLogText += sb.ToString();
                    if (newLogText.Length > 80_000)
                    {
                        var lines = newLogText.Split('\n');
                        if (lines.Length > 2000) newLogText = string.Join("\n", lines[^2000..]);
                    }
                    rtbNew.BeginChange();
                    try
                    {
                        foreach (var line in batch)
                        {
                            var p = new System.Windows.Documents.Paragraph(new System.Windows.Documents.Run(line));
                            if (rtbNew.Document.Blocks.Count > 800)
                                rtbNew.Document.Blocks.Remove(rtbNew.Document.Blocks.FirstBlock);
                            rtbNew.Document.Blocks.Add(p);
                        }
                    }
                    finally
                    {
                        rtbNew.EndChange();
                    }
                }
                swFlush.Stop();
                newUiFlushMs = swFlush.Elapsed.TotalMilliseconds;
            }
            catch (Exception ex)
            {
                threadEx = ex;
            }
            finally
            {
                done.Set();
            }
        });
        staThread.SetApartmentState(System.Threading.ApartmentState.STA);
        staThread.Start();
        done.Wait();

        Assert.Null(threadEx);
        _output.WriteLine(string.Format(
            System.Globalization.CultureInfo.InvariantCulture,
            "[Benchmark 20,000 log lines] Old(per-line Invoke + string+=)={0:F1} ms | New(ConcurrentQueue enqueue)={1:F1} ms | New(Batched UI flush)={2:F1} ms",
            oldMs, newEnqueueMs, newUiFlushMs));
        // Xác nhận cách mới nhanh hơn đáng kể so với cách cũ
        Assert.True(newEnqueueMs + newUiFlushMs < oldMs,
            $"Old={oldMs:F1}ms, NewEnq={newEnqueueMs:F1}ms, NewFlush={newUiFlushMs:F1}ms");
    }

    [Fact]
    public void QaReportService_RealRepoData_ReadOnlyVerification()
    {
        var root = ProjectHelper.FindProjectRoot();
        if (string.IsNullOrEmpty(root) || !Directory.Exists(Path.Combine(root, "working", "qa_audio")))
        {
            _output.WriteLine("Skipped real-repo QA check (working/qa_audio not present).");
            return;
        }

        var qaBooks = QaReportService.LoadAllBooksQa(root);
        Assert.True(qaBooks.Count > 0, "Expected QA books in working/qa_audio");
        foreach (var b in qaBooks)
        {
            _output.WriteLine($"{b.Slug} | {b.ScanProgressDisplay} | CER={b.CerDisplay} | mismatch={b.TextMismatchCount} | changed={b.TextChangedCount} | collapse={b.AlignmentCollapseCount} | err={b.ErrorsDisplay} | regen={b.RegenRecommendedCount}");
        }

        var dups = QaReportService.ParseDuplicatePassagesMd(root);
        _output.WriteLine($"Duplicate books: {dups.Count}");
        foreach (var d in dups.Values)
        {
            _output.WriteLine($"  DUP: {d.Slug} | blocks={d.BlockCount} | chars={d.TotalChars}");
        }
    }

    [Theory]
    [InlineData("ok", "Đạt")]
    [InlineData("OK", "Đạt")]
    [InlineData("text_mismatch", "Lệch văn bản")]
    [InlineData("text_changed", "Đổi văn phong")]
    [InlineData("alignment_collapse", "Dồn căn chỉnh")]
    [InlineData("mapped", "Lệch mục lục")]
    [InlineData("asr_gap", "Khoảng lặng ASR")]
    [InlineData("scan_artifact", "Lỗi quét giả")]
    [InlineData("error", "Lỗi đọc")]
    [InlineData("suspect", "Nghi vấn")]
    [InlineData("warning", "Cảnh báo")]
    [InlineData(null, "Chưa rõ")]
    [InlineData("", "Chưa rõ")]
    [InlineData("custom_status", "custom_status")]
    public void QaStatusMapper_ToVietnamese_MapsKnownCodesAndFallbacks(string? raw, string expected)
    {
        Assert.Equal(expected, QaStatusMapper.ToVietnamese(raw));
    }

    [Theory]
    [InlineData("chua-lam", true)]
    [InlineData("CHUA-LAM", true)]
    [InlineData("pending", false)]
    [InlineData("", false)]
    [InlineData(null, false)]
    [InlineData("da-dich", false)]
    [InlineData("da-audio", false)]
    [InlineData("DA-AUDIO", false)]
    public void BookDisplayHelper_IsInputTabCategory_FiltersOnlyUntranslated(string? category, bool expected)
    {
        Assert.Equal(expected, BookDisplayHelper.IsInputTabCategory(category));
    }

    [Fact]
    public void BookDisplayHelper_FormatsStatTiles_WithoutMisleadingZeroOrCross()
    {
        Assert.Equal("—", BookDisplayHelper.FormatChunksDisplay(0, 0, hasViMd: true));
        Assert.Equal("0", BookDisplayHelper.FormatChunksDisplay(0, 0, hasViMd: false));
        Assert.Equal("12/30", BookDisplayHelper.FormatChunksDisplay(12, 30, hasViMd: false));
        Assert.Equal("15", BookDisplayHelper.FormatChunksDisplay(15, 0, hasViMd: true));

        Assert.Equal("✓", BookDisplayHelper.FormatEpubDisplay(true));
        Assert.Equal("—", BookDisplayHelper.FormatEpubDisplay(false));

        Assert.Equal("—", BookDisplayHelper.FormatAudioDisplay(0));
        Assert.Equal("26", BookDisplayHelper.FormatAudioDisplay(26));
    }
}


public class TranslationIssueTests
{
    [Fact]
    public void GetTranslationIssue_AcceptsCleanTranslation()
    {
        Assert.Null(TranslateBook.ViewModels.MainViewModel.GetTranslationIssue("Xin chào các bạn.\nTạm biệt.", "你好。\n再见。", true));
    }

    [Fact]
    public void GetTranslationIssue_FlagsLeftoverHanLeakedNotesAndLineMismatch()
    {
        var han = string.Concat(Enumerable.Repeat("我十分生气，电话里激烈地谴责。", 3)) + " Tôi giận.";
        Assert.Equal("sót chữ Hán", TranslateBook.ViewModels.MainViewModel.GetTranslationIssue(han, "x", true));
        Assert.Equal("ghi chú dịch lọt vào bản dịch",
            TranslateBook.ViewModels.MainViewModel.GetTranslationIssue("Câu. Dịch: \"Thực ra.\" Chọn: \"Kỳ thực.\"", "x", false));
        Assert.Equal("lệch số câu/dòng",
            TranslateBook.ViewModels.MainViewModel.GetTranslationIssue("Một dòng.", "你好。\n再见。", true));
        Assert.Equal("bản dịch rỗng", TranslateBook.ViewModels.MainViewModel.GetTranslationIssue("  ", "x", false));
    }
}
