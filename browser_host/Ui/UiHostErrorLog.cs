using System.Globalization;
using System.Text;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>
/// Faults of background work that the host survives, one JSON line each in run_logs/host-errors-&lt;UTC date&gt;.jsonl (part
/// of the issue report). A fire-and-forget task that is still referenced never reaches TaskScheduler.UnobservedTaskException,
/// so host-crash.log does not show it. Never throws.
/// </summary>
internal static class UiHostErrorLog
{
    /// <summary>A listener that fails on every progress line must not fill the log.</summary>
    internal const int MaxPerSource = 20;
    private static readonly object Gate = new();
    private static readonly Dictionary<string, int> Written = new(StringComparer.Ordinal);

    /// <summary>Runs one independent step: a fault is logged and never reaches the caller or the following steps.</summary>
    internal static bool Guard(string repoRoot, string source, Action step)
    {
        try { step(); return true; }
        catch (Exception exception) { Write(repoRoot, source, exception); return false; }
    }

    /// <summary>Raises an event so that a failing listener is logged and never stops the sender or the other listeners.</summary>
    internal static void Raise(string repoRoot, string source, Action? listeners)
    {
        foreach (var listener in listeners?.GetInvocationList() ?? []) { Guard(repoRoot, source, (Action)listener); }
    }

    /// <summary>Self-tests that crash their own pages write beside their report, not into the user's issue log.</summary>
    internal static string? SelfTestRoot { get; set; }

    internal static void Write(string repoRoot, string source, Exception exception) =>
        WriteTo(SelfTestRoot ?? Path.Combine(repoRoot, "dev_assets", "private"), source, exception);

    internal static void WriteTo(string privateRoot, string source, Exception exception)
    {
        try
        {
            lock (Gate)
            {
                var key = privateRoot + "|" + source + "|" + exception.GetType().FullName;
                var count = Written.GetValueOrDefault(key);
                if (count >= MaxPerSource) { return; }
                Written[key] = count + 1;
                var folder = Path.Combine(privateRoot, "run_logs");
                Directory.CreateDirectory(folder);
                var now = DateTime.UtcNow;
                var line = new JsonObject
                {
                    ["at"] = now.ToString("O", CultureInfo.InvariantCulture), ["source"] = source,
                    ["type"] = exception.GetType().FullName, ["error"] = exception.ToString(),
                }.ToJsonString();
                File.AppendAllText(Path.Combine(folder, $"host-errors-{now.ToString("yyyyMMdd", CultureInfo.InvariantCulture)}.jsonl"),
                    line + "\n", new UTF8Encoding(false));
            }
        }
        catch (Exception) { }   // logging must not add a second fault
    }
}
