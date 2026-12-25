namespace MaaShinyColors.BrowserHost;

/// <summary>
/// Time limit for the guarded game screenshots (<c>CaptureImage</c>). Unlike <see cref="BoundedCapture"/> it never refuses a
/// caller because another capture is running: Maa, the recorder and the self-tests may overlap. Only a capture that already
/// ran out of time holds the next ones back; they wait for it within their own limit, so a page that does not answer never
/// collects open captures. One that never ends is given up after <paramref name="abandonMs"/>. Too late = TimeoutException,
/// never a picture. The limit stays below the Python bridge's 5 s socket timeout, so Maa gets the reason. Use from one thread.
/// </summary>
internal sealed class CaptureDeadline(int timeoutMs = 4_500, int abandonMs = 30_000)
{
    private Task? _late;
    private long _lateSince;

    internal async Task<byte[]> Take(Func<Stream, Task> capture)
    {
        var limit = Task.Delay(timeoutMs);
        if (_late is { IsCompleted: false } late && Environment.TickCount64 - _lateSince < abandonMs
            && await Task.WhenAny(late, limit) == limit)
        { throw Late(); }
        var stream = new MemoryStream();   // not disposed: a late capture may still write to it
        var task = capture(stream);
        if (await Task.WhenAny(task, limit) != task)
        {
            (_late, _lateSince) = (task, Environment.TickCount64);
            _ = task.ContinueWith(ended => _ = ended.Exception, TaskScheduler.Default);
            throw Late();
        }
        await task;
        return stream.ToArray();
    }

    private static TimeoutException Late() => new("截图超时：游戏画面未响应。");
}
