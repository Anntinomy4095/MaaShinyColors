namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>
/// 关闭 while a run or scan is active: the window stays open and keeps answering (the child needs its screenshots and input
/// bridge to stop at a safe point), then closes by itself. After <paramref name="stopMs"/> the children are ended; after
/// <paramref name="killMs"/> more the window closes in any case. Pressing 关闭 again changes nothing. When Windows asks
/// whether it may shut down nothing is stopped yet, since the shutdown can still be cancelled; once it goes ahead there is no
/// time to wait and <see cref="Closed"/> ends the children at once. Used on the window thread.
/// </summary>
internal sealed class UiCloseGate(Func<bool> busy, Action stop, Action kill, Action close, Func<long>? clockMs = null,
    int stopMs = 15_000, int killMs = 5_000)
{
    private enum Phase { Open, Stopping, Killing, Released }

    private readonly Func<long> _clock = clockMs ?? (() => Environment.TickCount64);
    private Phase _phase;
    private long _since;

    /// <summary>The window waits for its children; nothing new may start.</summary>
    internal bool Closing => _phase != Phase.Open;

    /// <summary>FormClosing: true keeps the window open for now.</summary>
    internal bool Hold(CloseReason reason)
    {
        if (_phase == Phase.Released || reason is CloseReason.WindowsShutDown or CloseReason.TaskManagerClosing) { return false; }
        if (_phase != Phase.Open) { return true; }
        if (!busy()) { return false; }
        _phase = Phase.Stopping;
        _since = _clock();
        stop();
        return true;
    }

    /// <summary>The window is gone: whatever was not waited for (Windows shutting down) ends now.</summary>
    internal void Closed()
    {
        if (_phase == Phase.Released) { return; }
        _phase = Phase.Released;
        if (busy()) { stop(); kill(); }
    }

    internal void Tick()
    {
        if (_phase is not (Phase.Stopping or Phase.Killing)) { return; }
        var late = _clock() - _since >= (_phase == Phase.Stopping ? stopMs : killMs);
        if (!busy() || (late && _phase == Phase.Killing))
        {
            _phase = Phase.Released;   // before Close(): it raises FormClosing again
            close();
        }
        else if (late)
        {
            _phase = Phase.Killing;
            _since = _clock();
            kill();
        }
    }
}
