using System.Text;
using System.Text.Json;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>Each scan owns a cursor. A writer may still be appending the last JSON line between ticks.</summary>
internal sealed class UiScanEvents
{
    private long _offset;
    private bool _discarding;

    internal void Read(string path, CardScanLimits limits, Action<string> apply)
    {
        try
        {
            var info = new FileInfo(path);
            if (!info.Exists || info.Length <= _offset || info.Length > limits.MaxEventBytes) { return; }
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            stream.Seek(_offset, SeekOrigin.Begin);
            var buffer = new byte[Math.Min(info.Length - _offset, 256 * 1024)];
            int read = stream.Read(buffer);
            int start = 0;
            for (int i = 0; i < read; i++)
            {
                if (buffer[i] != (byte)'\n') { continue; }
                if (!_discarding && i > start && i - start <= limits.MaxLineBytes)
                {
                    apply(Encoding.UTF8.GetString(buffer, start, i - start));
                }
                _discarding = false;
                start = i + 1;
            }
            // Re-read a partial line next tick. Skip an oversized one through its newline, including future chunks.
            _discarding |= read - start > limits.MaxLineBytes;
            _offset += _discarding ? read : start;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { }
    }

    internal static string? SucceededNode(string line)
    {
        try
        {
            using var doc = JsonDocument.Parse(line);
            var root = doc.RootElement;
            string? Field(string key) => root.TryGetProperty(key, out var value) && value.ValueKind == JsonValueKind.String
                ? value.GetString() : null;
            return root.ValueKind == JsonValueKind.Object && Field("event") == "node" && Field("status") == "succeeded"
                ? Field("node") : null;
        }
        catch (Exception exception) when (exception is JsonException or InvalidOperationException) { return null; }
    }
}
