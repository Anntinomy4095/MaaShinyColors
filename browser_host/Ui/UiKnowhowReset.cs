using System.Text.Json;

namespace MaaShinyColors.BrowserHost.Ui;

internal sealed class UiKnowhowReset(
    string repoRoot, string outputUiFolder, Func<bool> busy)
{
    internal (int Moved, string? Error) Reset()
    {
        if (busy()) { return (0, "任务或清理正在运行，请结束后再清空书库。"); }
        var moved = new Stack<(string Source, string Backup)>();
        var data = Path.Combine(repoRoot, "dev_assets", "private");
        var backup = Path.Combine(data, "knowhow-reset-backups", $"{DateTime.UtcNow:yyyyMMddTHHmmss}-{Guid.NewGuid():N}");
        try
        {
            var files = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            void Add(string anchor, string path, string destination)
            {
                path = Path.GetFullPath(path);
                CheckPath(anchor, path);
                if (File.Exists(path)) { files.TryAdd(path, Path.Combine(backup, destination)); }
            }
            Add(repoRoot, Path.Combine(data, "knowhow", "inventory.json"), Path.Combine("inventory", "inventory.json"));
            Add(repoRoot, Path.Combine(repoRoot, "ui", "game-assets", "knowhow.js"), Path.Combine("source", "knowhow.js"));
            Add(Path.GetPathRoot(Path.GetFullPath(outputUiFolder))!, Path.Combine(outputUiFolder, "game-assets", "knowhow.js"),
                Path.Combine("display", "knowhow.js"));
            var scans = Path.Combine(data, "knowhow-scan");
            CheckPath(repoRoot, scans);
            if (Directory.Exists(scans))
            {
                foreach (var path in Directory.EnumerateFiles(scans, "knowhow-scan-*-partial.json"))
                {
                    CheckPath(repoRoot, path);
                    if (CanResume(path)) { Add(repoRoot, path, Path.Combine("resume", Path.GetFileName(path))); }
                }
            }
            CheckPath(repoRoot, backup);
            foreach (var (source, target) in files)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                File.Move(source, target);
                moved.Push((source, target));
            }
            return (moved.Count, null);
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
            var restored = true;
            while (moved.TryPop(out var file))
            {
                try { File.Move(file.Backup, file.Source); }
                catch (Exception rollback) when (rollback is IOException or UnauthorizedAccessException) { restored = false; }
            }
            return (0, restored ? "无法清空书库，原数据已保留。"
                : $"无法复原所有文件，请在数据目录查看备份 knowhow-reset-backups/{Path.GetFileName(backup)}。");
        }
    }

    private static bool CanResume(string path)
    {
        try
        {
            using var stream = File.OpenRead(path);
            using var doc = JsonDocument.Parse(stream);
            var record = doc.RootElement;
            return record.ValueKind == JsonValueKind.Object
                && record.TryGetProperty("partial", out var partial) && partial.ValueKind == JsonValueKind.True
                && record.TryGetProperty("scan_id", out var id) && id.ValueKind == JsonValueKind.String && !string.IsNullOrEmpty(id.GetString())
                && (!record.TryGetProperty("mode", out var mode) || mode.ValueKind == JsonValueKind.String && mode.GetString() == "full");
        }
        catch (JsonException) { return false; }
    }

    private static void CheckPath(string anchor, string path)
    {
        var full = Path.GetFullPath(path);
        var root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(anchor));
        var prefix = Path.EndsInDirectorySeparator(root) ? root : root + Path.DirectorySeparatorChar;
        while (string.Equals(full, root, StringComparison.OrdinalIgnoreCase) || full.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
        {
            try
            {
                if ((File.GetAttributes(full) & FileAttributes.ReparsePoint) != 0) { throw new IOException("Reparse point."); }
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
            if (string.Equals(full, root, StringComparison.OrdinalIgnoreCase)) { return; }
            full = Path.GetDirectoryName(full)!;
        }
        throw new IOException("Path outside root.");
    }
}
