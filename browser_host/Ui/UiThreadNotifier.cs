namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>
/// Runs one action on the window thread when background work reports a change. Create it on that thread. <see cref="Post"/>
/// may be called from any thread: it never blocks or throws, and a burst of calls runs the action once. The thread's own
/// context is used, not a control handle, so a request is not lost when a window is recreated.
/// </summary>
internal sealed class UiThreadNotifier(Action action, Action<Exception> onError) : IDisposable
{
    private readonly SynchronizationContext _ui = SynchronizationContext.Current is WindowsFormsSynchronizationContext current
        ? current : new WindowsFormsSynchronizationContext();
    private int _pending;
    private volatile bool _disposed;

    internal void Post()
    {
        if (_disposed || Interlocked.Exchange(ref _pending, 1) == 1) { return; }
        try { _ui.Post(_ => Run(), null); }
        catch (Exception exception)
        {
            Volatile.Write(ref _pending, 0);
            if (!_disposed) { onError(exception); }   // the window thread may already be gone while closing
        }
    }

    private void Run()
    {
        Volatile.Write(ref _pending, 0);   // before the action: a change during it asks for another run
        if (_disposed) { return; }
        try { action(); }
        catch (Exception exception) { onError(exception); }
    }

    public void Dispose() => _disposed = true;
}
