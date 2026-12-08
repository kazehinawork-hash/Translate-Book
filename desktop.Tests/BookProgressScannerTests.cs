using System;
using System.IO;
using System.Threading;
using TranslateBook.Services;
using Xunit;

namespace TranslateBook.Tests;

public class BookProgressScannerTests : IDisposable
{
    private readonly string _tempDir;

    public BookProgressScannerTests()
    {
        _tempDir = Path.Combine(Path.GetTempPath(), "TB_ProgressTest_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(_tempDir);
    }

    public void Dispose()
    {
        try { if (Directory.Exists(_tempDir)) Directory.Delete(_tempDir, true); } catch { }
    }

    [Fact]
    public void CountTranslatedChunks_DetectsOverwriteInPlaceWithoutNewFiles_AndCachesUnchangedFiles()
    {
        var c0 = Path.Combine(_tempDir, "chunk_000.json");
        var c1 = Path.Combine(_tempDir, "chunk_001.json");
        File.WriteAllText(c0, """{"chunk_id": 0, "translated_text": "Xin chào"}""");
        File.WriteAllText(c1, """{"chunk_id": 1, "translated_text": ""}""");

        var scanner = new BookProgressScanner();

        // Lần 1: quét cả 2 file -> 1 đã dịch
        Assert.Equal(1, scanner.CountTranslatedChunks("test-book", _tempDir));
        Assert.Equal(2, scanner.LastParsedFileCount);

        // Lần 2: không có thay đổi -> 0 file bị parse lại
        Assert.Equal(1, scanner.CountTranslatedChunks("test-book", _tempDir));
        Assert.Equal(0, scanner.LastParsedFileCount);

        // Ghi đè file chunk_001.json tại chỗ (không tạo file mới, giữ nguyên số file trong thư mục)
        Thread.Sleep(25);
        File.WriteAllText(c1, """{"chunk_id": 1, "translated_text": "Đã dịch xong đoạn hai"}""");
        // Đảm bảo LastWriteTimeUtc khác dù filesystem có độ phân giải thô
        File.SetLastWriteTimeUtc(c1, DateTime.UtcNow.AddSeconds(2));

        // Lần 3: chỉ parse lại đúng 1 file đổi, đếm tăng lên 2!
        Assert.Equal(2, scanner.CountTranslatedChunks("test-book", _tempDir));
        Assert.Equal(1, scanner.LastParsedFileCount);

        // Xoá cache thì lần kế phải parse lại cả 2
        scanner.InvalidateBook("test-book");
        Assert.Equal(2, scanner.CountTranslatedChunks("test-book", _tempDir));
        Assert.Equal(2, scanner.LastParsedFileCount);
    }
}
