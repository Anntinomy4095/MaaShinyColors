namespace MaaShinyColors.BrowserHost;

/// <summary>
/// One read-only preview capture with a time limit. A page that stops answering never completes CapturePreviewAsync, and the
/// caller (translation, 283 Stage) would stay busy for good. Late = no frame (null); while the late one is still open no
/// second capture is started. Use from one thread; faults reach the caller as before.
/// </summary>
internal sealed class BoundedCapture(Func<Stream, Task> capture, int timeoutMs = 5_000)
{
    private Task? _pending;

    internal async Task<byte[]?> Take()
    {
        if (_pending is { IsCompleted: false }) { return null; }
        var stream = new MemoryStream();   // not disposed: a late capture may still write to it
        var task = _pending = capture(stream);
        if (await Task.WhenAny(task, Task.Delay(timeoutMs)) != task)
        {
            _ = task.ContinueWith(late => _ = late.Exception, TaskScheduler.Default);
            return null;
        }
        _pending = null;
        await task;
        return stream.ToArray();
    }
}
