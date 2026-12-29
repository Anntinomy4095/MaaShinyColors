using System.Text.Json;

namespace MaaShinyColors.BrowserHost.Ui;

internal sealed class UiCardReset(
    string repoRoot, string outputUiFolder, Func<bool> busy)
{
    internal readonly record struct ResetResult(int Moved, string? Error);

    internal ResetResult Reset()
    {
        if (busy()) { return new(0, "扫描或任务正在运行，请结束后再清空持有卡数据。"); }
        var moved = new Stack<(string Source, string Backup)>();
        var data = Path.Combine(repoRoot, "dev_assets", "private");
        var backup = Path.Combine(data, "card-reset-backups", $"{DateTime.UtcNow:yyyyMMddTHHmmss}-{Guid.NewGuid():N}");
        var outputRoot = Path.GetPathRoot(Path.GetFullPath(outputUiFolder))!;
        try
        {
            var files = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            void Add(string anchor, string path, string destination)
            {
                path = Path.GetFullPath(path);
                CheckPath(anchor, path);
                if (File.Exists(path)) { files.TryAdd(path, Path.Combine(backup, destination)); }
            }
            Add(repoRoot, Path.Combine(repoRoot, "ui", "game-assets", "owned-levels.js"), Path.Combine("source", "owned-levels.js"));
            Add(repoRoot, Path.Combine(repoRoot, "ui", "game-assets", "inventory-scan.js"), Path.Combine("source", "inventory-scan.js"));
            Add(outputRoot, Path.Combine(outputUiFolder, "game-assets", "owned-levels.js"), Path.Combine("display", "owned-levels.js"));
            Add(outputRoot, Path.Combine(outputUiFolder, "game-assets", "inventory-scan.js"), Path.Combine("display", "inventory-scan.js"));
            var scans = Path.Combine(data, "card-scan");
            CheckPath(repoRoot, scans);
            if (Directory.Exists(scans))
            {
                foreach (var path in Directory.EnumerateFiles(scans, "card-scan-*.json"))
                {
                    CheckPath(repoRoot, path);
                    if (IsScanRecord(path)) { Add(repoRoot, path, Path.Combine("card-scan", Path.GetFileName(path))); }
                }
            }
            CheckPath(repoRoot, backup);
            foreach (var (source, target) in files)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                File.Move(source, target);
                moved.Push((source, target));
            }
            return new(moved.Count, null);
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
        {
            var restored = true;
            while (moved.TryPop(out var file))
            {
                try { File.Move(file.Backup, file.Source); }
                catch (Exception rollback) when (rollback is IOException or UnauthorizedAccessException) { restored = false; }
            }
            return new(0, restored ? "无法清空持有卡数据，原数据已保留。"
                : $"无法复原所有文件，请在数据目录查看备份 card-reset-backups/{Path.GetFileName(backup)}。");
        }
    }

    private static bool IsScanRecord(string path)
    {
        try
        {
            using var stream = File.OpenRead(path);
            using var doc = JsonDocument.Parse(stream);
            return doc.RootElement.ValueKind == JsonValueKind.Object;
        }
        catch (JsonException) { return false; }
    }

    internal static void CheckPath(string anchor, string path)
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
