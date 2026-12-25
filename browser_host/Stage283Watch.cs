using System.Buffers.Binary;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost;

/// <summary>
/// v0.2 283 Stage 半自动 (contract).
/// Read-only: it never sends game input. Event-driven, with no periodic capture while idle: the timer runs only while a
/// probe, a start or a frame window is pending. Wake-ups: (a) a WebView2 route change (<see cref="RouteChanged"/>; the
/// 283 Stage route matcher stays null until a real route is confirmed live), (b) the user's click on the game
/// (<see cref="Click"/>): after <see cref="Timings.DebounceMs"/> one frame gets the pure C# colour precheck
/// (<see cref="Stage283Precheck"/>, no Python); a miss goes back to sleep, a hit, or the panel opening 「Produce → 283
/// Stage」, starts the fixed worker <c>python -X utf8 tools/stage283_watch_worker.py --stdio</c> (one at a time). While it
/// runs, frames go only in a short window after a click or page change, once the page has settled, and never for a
/// still screen (one in flight, length-prefixed 1280x720 PNGs from CapturePreview). Each answer is kept for
/// status.update.stage283 and its advice.highlight boxes are drawn by the click-through <see cref="Stage283OverlayWindow"/>
/// when the user turned it on. A Maa run, scan, guard condition or hidden game: no capture, no frame, the worker goes.
/// Windows whose answers all say in_stage283:false (<see cref="StopAfterOutside"/> in a row; one for a worker that never
/// saw 283 Stage) or leaving a matched route end the worker. A fatal line, a crash, a malformed reply or a timeout marks
/// it failed: the click probe retries after a doubling pause (fatal / missing Python: only when the panel asks again).
/// 紧急停止 stops it, and ignores clicks, until the panel asks again.
/// </summary>
internal sealed class Stage283Watch : IDisposable
{
    /// <summary>Event timings (milliseconds). The self-test shortens them; the host uses the defaults.</summary>
    // 2026-12-18 (user: the boxes lagged behind the cards): frames every 150 ms instead of 400 ms inside a window, so
    // a settled page is sent ~0.3 s after its animation ends; the first probe waits 0.6 s instead of 1.2 s.
    internal sealed record Timings(int TickMs = 50, int DebounceMs = 600, int WindowMs = 2_500, int FrameMs = 150,
        int LongestMs = 15_000, int RereadMs = 600, int ReadyMs = 45_000, int FrameTimeoutMs = 8_000, int RestartMinMs = 5_000, int RestartMaxMs = 300_000,
        int RetryMinMs = 30_000, int RetryMaxMs = 600_000, int ExitGraceMs = 1_500);

    /// <summary>Frame windows in a row whose answers all said in_stage283:false before the worker exits.</summary>
    internal const int StopAfterOutside = 3;
    /// <summary>The hand on the canvas. A still hand changes 0 % of it between samples, one lifted card about 10 %
    /// (2026-12-24, 200 recorded frames), far less than a page change.</summary>
    internal static readonly Rectangle HandArea = new(156, 388, 860, 212);
    internal const double HandMoved = 0.04;
    /// <summary>Non-protocol lines tolerated while waiting for one answer (a stray print); more means the stream is broken.</summary>
    internal const int MaxSkippedLines = 5;
    internal const int MaxHighlights = 10;
    /// <summary>The marker under an advised card (canvas px): a short bar at a fixed height just below the hand, so a
    /// card the user lifts does not move it (no chasing, not so long).</summary>
    internal const int MarkerTop = 604, MarkerHeight = 8, MarkerMaxWidth = 96, MarkerInset = 5;
    /// <summary>Advice strategy (&amp; STAGE283_ADAPTIVE_ROLE_20261221.md): 目标 成功/大成功, 风格
    /// 稳妥/均衡/积极, 牌型偏好 自动/同花/葫芦/顺子. Written to dev_assets/private/stage283/strategy.json (the host is its only writer).</summary>
    internal static readonly string[] Goals = ["success", "great"], Styles = ["safe", "balanced", "bold"],
        RoleTargets = ["auto", "flush", "full_house", "straight"];
    internal const string WorkerScript = "tools/stage283_watch_worker.py";
    internal static readonly string[] WorkerArguments = ["-X", "utf8", WorkerScript, "--stdio"];
    internal const string Off = "off", Starting = "starting", Running = "running", Failed = "failed";

    private readonly IntPtr _owner;
    private readonly Func<Rectangle?> _viewport;
    private readonly Func<Task<TranslationFrame?>> _sample;
    private readonly Func<Task<byte[]?>> _capturePng;
    private readonly Func<bool> _runActive;
    private readonly Func<ProcessStartInfo>? _command;
    private readonly Func<string, bool>? _routeMatch;
    private readonly string _root;
    private readonly Timings _t;
    private readonly System.Windows.Forms.Timer _timer = new();
    private Process? _worker;
    private Task? _pendingWrite;
    // Bumped whenever a worker is dropped: an await that resumes for an older worker does nothing.
    private long _session;
    // A worker may answer after the user changed the page, hand or corrections without restarting it.
    private long _generation;
    private string _state = Off;
    private string? _error, _fatalReason;
    private bool _watching, _suspended, _overlayEnabled, _blocked, _busy, _disposed, _sawStage, _routeInside;
    private bool _startWanted, _windowSent, _windowInside, _halfBoard;
    private int _restartMs, _retryMs, _outsideWindows, _windowAnswers;
    private long _restartAt, _retryAt, _probeAt, _windowEnd, _windowLimit, _nextFrameAt;
    private TranslationFrame? _sent, _prev;
    private JsonObject? _last;
    private string? _lastKey;
    private Stage283OverlayWindow? _overlay;
    private Rectangle[] _boxes = [];
    private bool _change;          // the markers stand for 换牌 (blue), not 出牌 (pink)
    private string _goal = "great", _style = "balanced", _roleTarget = "auto";
    private string? _markedHand;   // the hand (positions + ranks) the markers belong to

    /// <summary>Worker state, latest state or a setting changed (raised on the UI thread).</summary>
    internal event Action? Changed;

    /// <summary>A failing listener (the panel status) must not leave the watch at 启动中.</summary>
    private void NotifyChanged() => Ui.UiHostErrorLog.Raise(_root, "stage283.changed", Changed);

    internal Stage283Watch(IntPtr owner, Func<Rectangle?> viewport, Func<Task<TranslationFrame?>> sample, Func<Task<byte[]?>> capturePng,
        Func<bool> runActive, Func<ProcessStartInfo>? command = null, string? root = null, Timings? timings = null,
        Func<string, bool>? routeMatch = null)
    {
        _owner = owner;
        _viewport = viewport;
        _sample = sample;
        _capturePng = capturePng;
        _runActive = runActive;
        _command = command;
        _routeMatch = routeMatch;
        _root = Path.GetFullPath(root ?? SelectionLoopBudget.Root());
        _t = timings ?? new Timings();
        _retryMs = _t.RetryMinMs;
        _timer.Interval = _t.TickMs;
        _timer.Tick += (_, _) => _ = Tick();
    }

    internal string WorkerState => _state;
    internal string? Error => _error;
    internal bool Watching => _watching;
    internal bool OverlayEnabled => _overlayEnabled;
    internal bool OverlayShown { get; private set; }
    internal IReadOnlyList<Rectangle> Highlights => _boxes;
    internal JsonObject? LastState => _last;
    /// <summary>The timer runs only while a probe, a start or a frame window is pending (idle = no timer at all).</summary>
    internal bool TimerRunning => _timer.Enabled;
    internal long Samples { get; private set; }
    internal long Prechecks { get; private set; }
    internal long FramesSent { get; private set; }
    internal int Windows { get; private set; }
    internal int Starts { get; private set; }
    internal int SkippedLines { get; private set; }
    internal Stage283OverlayWindow? Overlay => _overlay;
    private static long Now => Stopwatch.GetTimestamp();
    private static long After(int ms) => Now + Stopwatch.Frequency * ms / 1000;

    /// <summary>The fixed worker command: the repository's .venv Python, UTF-8 mode, the watch worker over stdio.</summary>
    internal ProcessStartInfo DefaultCommand()
    {
        var python = Path.Combine(_root, ".venv", "Scripts", "python.exe");
        if (!File.Exists(python)) { throw new InvalidOperationException("python_env_missing"); }
        var info = Ui.UiEngineSupervisor.NewStartInfo(_root, python);
        foreach (var argument in WorkerArguments) { info.ArgumentList.Add(argument); }
        return info;
    }

    /// <summary>stage283.watch: the panel shows (true) or left (false) 「Produce → 283 Stage」. Showing it is the explicit
    /// trigger: it clears a 紧急停止 pause or a failure and starts the worker (no precheck). Leaving it changes nothing
    /// else: the boxes and the auto-sleep keep working.</summary>
    internal bool SetWatching(bool active)
    {
        _watching = active;
        if (active)
        {
            Resume();
            if (_worker is null) { _startWanted = true; } else if (_state == Running) { OpenWindow(); }
        }
        Schedule();
        NotifyChanged();
        return _watching;
    }

    /// <summary>The user clicked the game (the host's manual click). Idle: one debounced precheck; running: a frame window.</summary>
    internal void Click()
    {
        if (_disposed || _suspended || _runActive()) { return; }
        NewObservation();
        if (_worker is not null)
        {
            if (_state == Running) { OpenWindow(); }
        }
        else
        {
            _probeAt = After(_t.DebounceMs);   // a further click restarts the debounce
        }
        Schedule();
    }

    /// <summary>
    /// CoreWebView2 SourceChanged / HistoryChanged. With a route matcher (none until a 283 Stage route is confirmed live)
    /// a matching route starts the worker and leaving it ends the worker; otherwise a page change only opens a frame
    /// window for a running worker. Never captures while idle.
    /// </summary>
    internal void RouteChanged(string? uri)
    {
        if (_disposed) { return; }
        Invalidate();
        if (_runActive()) { RunStarted(); return; }
        if (_suspended) { return; }
        var match = _routeMatch is not null && uri is not null && _routeMatch(uri);
        if (match)
        {
            _routeInside = true;
            if (_worker is null) { if (!_blocked && Now >= _retryAt) { _startWanted = true; } }
            else if (_state == Running) { OpenWindow(); }
        }
        else if (_routeInside)
        {
            _routeInside = false;
            if (_worker is not null) { Sleep(); }
        }
        else if (_worker is not null && _state == Running)
        {
            OpenWindow();
        }
        Schedule();
    }

    /// <summary>A Maa run or scan has started (the host's run edge; also on a route change or tick during a run): nothing
    /// pending survives, the boxes go and an idle worker exits at once.</summary>
    internal void RunStarted()
    {
        if (_disposed) { return; }
        Cancel();
        HideOverlay();
        _timer.Stop();
        if (_worker is null) { return; }
        Drop(graceful: true);
        _state = Off;
        _last = null;
        _lastKey = null;
        NotifyChanged();
    }

    /// <summary>The named insights of the worker's latest state (null when there is none).</summary>
    internal IReadOnlyList<string>? SessionInsights() => _last?["session"]?["insights"] is JsonArray list
        ? list.Select(n => n is JsonValue v && v.TryGetValue<string>(out var t) ? t : null).OfType<string>().ToList()
        : null;

    /// <summary>A correction was saved (overrides.json): a running worker reads the same screen again to echo it.</summary>
    internal void Reread()
    {
        if (_disposed || _suspended || _worker is null || _state != Running) { return; }
        Invalidate();
        OpenWindow();
        Schedule();
    }

    /// <summary>stage283.overlay.set: highlight boxes on or off (the host saves the choice).</summary>
    internal bool SetOverlay(bool enabled)
    {
        _overlayEnabled = enabled;
        if (enabled) { RefreshOverlay(); } else { HideOverlay(); }
        NotifyChanged();
        return enabled;
    }

    /// <summary>stage283.strategy.set: saves strategy.json for the worker and re-reads the screen so the advice follows.
    /// Null when a value is unknown or the file cannot be written.</summary>
    internal JsonObject? SetStrategy(string goal, string style, string? roleTarget = null)
    {
        if (!Goals.Contains(goal) || !Styles.Contains(style) || (roleTarget is not null && !RoleTargets.Contains(roleTarget))) { return null; }
        var target = roleTarget ?? _roleTarget;
        var path = Path.Combine(_root, "dev_assets", "private", "stage283", "strategy.json");
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            var temp = path + ".tmp";
            File.WriteAllText(temp, new JsonObject { ["version"] = 1, ["goal"] = goal, ["style"] = style, ["role_target"] = target }.ToJsonString() + "\n");
            SafeFile.Replace(temp, path);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { return null; }
        var changed = goal != _goal || style != _style || target != _roleTarget;
        (_goal, _style, _roleTarget) = (goal, style, target);
        if (changed) { Reread(); }
        NotifyChanged();
        return Strategy();
    }

    private JsonObject Strategy() => new() { ["goal"] = _goal, ["style"] = _style, ["role_target"] = _roleTarget };

    /// <summary>紧急停止: ends the worker and any pending probe or window until the panel asks again. True when something ran.</summary>
    internal bool Stop()
    {
        if (_disposed) { return false; }
        var active = _worker is not null || _probeAt != 0 || _startWanted || _windowEnd != 0;
        _suspended = true;
        Cancel();
        if (_worker is not null) { Drop(graceful: true); }
        _state = Off;
        _error = null;
        _last = null;
        _lastKey = null;
        _timer.Stop();
        NotifyChanged();
        return active;
    }

    /// <summary>Navigation, a login window or a hidden host: the last frame and its boxes no longer describe the screen.</summary>
    internal void Invalidate()
    {
        NewObservation();
        _sent = null;
        HideOverlay();
        var hadState = _last is not null;
        _last = null;
        _lastKey = null;
        if (hadState) { NotifyChanged(); }
    }

    private void NewObservation()
    {
        _generation++;
        _prev = null;
        _windowAnswers = 0;
        _windowInside = _windowSent = _halfBoard = false;
        _nextFrameAt = Now;
    }

    /// <summary>The host or the game display moved or was resized: redraw the boxes at the new place.</summary>
    internal void Reposition()
    {
        if (OverlayShown) { RefreshOverlay(); }
    }

    /// <summary>Keeps the boxes above the translation layer (the 翻译球 is raised after this).</summary>
    internal void RaiseOverlay()
    {
        if (OverlayShown) { _overlay?.Raise(); }
    }

    private void Resume()
    {
        _suspended = false;
        _blocked = false;
        _restartAt = _retryAt = 0;
        _retryMs = _t.RetryMinMs;
        if (_state == Failed && _worker is null) { _state = Off; _error = null; _fatalReason = null; }
    }

    private void Cancel()
    {
        NewObservation();
        _probeAt = 0;
        _startWanted = false;
        _windowEnd = 0;
        _prev = null;
    }

    // The timer runs only while something is pending; idle means no timer and no capture.
    private void Schedule()
    {
        var pending = !_disposed && !_suspended && (_probeAt != 0 || _startWanted || _windowEnd != 0);
        if (!pending) { _timer.Stop(); return; }
        if (!_timer.Enabled) { _timer.Start(); }
    }

    private bool Usable() => !_suspended && !_disposed && !_runActive() && _viewport() is not null;

    private bool CurrentObservation(long generation)
    {
        if (generation == _generation && Usable()) { return true; }
        // A newer trigger may have spent its frame window waiting for sampling, PNG capture or a worker reply.
        if (generation != _generation && Usable() && _windowEnd != 0) { OpenWindow(); }
        return false;
    }

    // The click probe may start Python only outside a failure pause or the pause after a worker that found nothing.
    private bool StartAllowed()
    {
        var now = Now;
        return !_blocked && now >= _retryAt && now >= _restartAt;
    }

    private async Task Tick()
    {
        if (_busy || _disposed) { return; }
        if (_runActive()) { RunStarted(); return; }   // a Maa run or scan: no capture, no frame, no worker
        _busy = true;
        try { await Step(); }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or IOException or ExternalException)
        { _sent = null; _prev = null; }
        finally
        {
            _busy = false;
            Schedule();
        }
    }

    private async Task Step()
    {
        if (_probeAt != 0 && Now >= _probeAt)
        {
            _probeAt = 0;
            if (_worker is null) { await Probe(); } else if (_state == Running) { OpenWindow(); }
        }
        if (_startWanted)
        {
            _startWanted = false;
            if (_worker is null && Usable() && await StartWorker() && Usable()) { OpenWindow(); }
        }
        if (_windowEnd == 0) { return; }
        if (_worker is null || _state != Running) { _windowEnd = 0; _prev = null; return; }
        if (Now < _windowEnd) { await WindowFrame(); } else { await CloseWindow(); }
    }

    // One frame, one colour precheck, no Python: a hit asks for the worker, a miss goes back to sleep.
    private async Task Probe()
    {
        if (!Usable() || !StartAllowed()) { return; }
        var generation = _generation;
        var frame = await _sample();
        Samples++;
        Prechecks++;
        if (!CurrentObservation(generation) || frame is null) { return; }
        if (Stage283Precheck.Likely(frame)) { _startWanted = true; }
    }

    private void OpenWindow()
    {
        if (_windowEnd == 0)
        {
            _windowAnswers = 0;
            _windowInside = _windowSent = false;
            _prev = null;
            _nextFrameAt = Now;
            Windows++;
        }
        _windowEnd = After(_t.WindowMs);
        _windowLimit = After(_t.LongestMs);
    }

    // The scoring animation after 確定 outlasts one window: stay while the hand moves or is not readable yet, so the
    // new hand is read without another click.
    private void KeepWindow()
    {
        if (_windowEnd != 0) { _windowEnd = Math.Max(_windowEnd, Math.Min(After(_t.WindowMs), _windowLimit)); }
    }

    // Inside a window: sample every FrameMs; send the first settled frame that differs from the last answer's, and
    // again after a further page change or once the hand changed (a lifted card, new cards). A still screen sends nothing.
    private async Task WindowFrame()
    {
        if (Now < _nextFrameAt) { return; }
        _nextFrameAt = After(_t.FrameMs);
        if (!Usable()) { return; }
        var generation = _generation;
        var frame = await _sample();
        Samples++;
        if (!CurrentObservation(generation) || frame is null) { return; }
        var prev = _prev;
        _prev = frame;
        if (prev is null && !_halfBoard) { return; }
        if (prev is not null && (prev.Moving(frame) || prev.ChangedShare(frame, HandArea) >= HandMoved))
        {
            if (_windowInside) { KeepWindow(); }
            return;
        }
        if (_halfBoard) { _nextFrameAt = After(_t.RereadMs); await Send(frame); return; }
        if (Same(_sent, frame)) { return; }
        if (_windowSent && _sent is not null && !_sent.Moving(frame) && _sent.ChangedShare(frame, HandArea) < HandMoved) { return; }
        await Send(frame);
    }

    // The window ends: the latest sample goes once more if it changed since the last answer (a late card lift), then
    // the window's answers decide about sleep.
    private async Task CloseWindow()
    {
        _windowEnd = 0;
        var last = _prev;
        _prev = null;
        if (last is not null && !Same(_sent, last) && Usable()) { await Send(last); }
        if (_halfBoard && _worker is not null && _windowEnd == 0 && Now < _windowLimit)
        {
            _windowEnd = Math.Min(After(_t.WindowMs), _windowLimit);
            _nextFrameAt = After(_t.RereadMs);
            return;
        }
        if (_windowAnswers == 0 || _worker is null) { return; }
        if (_windowInside) { _outsideWindows = 0; return; }
        if (++_outsideWindows >= (_sawStage ? StopAfterOutside : 1)) { Sleep(); }
    }

    private static bool Same(TranslationFrame? a, TranslationFrame b) =>
        a is not null && (ReferenceEquals(a, b) || a.Pixels.AsSpan().SequenceEqual(b.Pixels));

    private async Task Send(TranslationFrame frame)
    {
        var session = _session;
        var generation = _generation;
        var png = await _capturePng();
        if (session != _session || !CurrentObservation(generation) || png is null || png.Length == 0) { return; }
        var state = await Exchange(png, session);
        if (state is null || session != _session) { return; }
        if (!CurrentObservation(generation)) { return; }
        _sent = frame;
        _windowSent = true;
        Apply(state);
        _halfBoard = HalfBoard(state);
        if (_windowInside && (_halfBoard || (state["battle"] is JsonObject battle && battle["hand"] is null))) { KeepWindow(); }
    }

    // The week board fades in and writes the season and the 進行中 row last. An answer without them came too early, and the
    // finished board differs too little to count as a page change (recorded 2026-12-24: 「第1季 第7周」 stayed in season 2).
    private static bool HalfBoard(JsonObject state) =>
        state["screen"] is JsonValue screen && screen.TryGetValue<string>(out var name) && name == "week_board"
        && state["missing"] is JsonArray { Count: > 0 };

    private async Task<bool> StartWorker()
    {
        ProcessStartInfo info;
        try { info = (_command ?? DefaultCommand)(); }
        catch (Exception error) when (error is InvalidOperationException or IOException or UnauthorizedAccessException)
        {
            Fail("python_env_missing", block: true);
            return false;
        }
        info.StandardInputEncoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false);
        Process worker;
        try { worker = Process.Start(info) ?? throw new InvalidOperationException("not started"); }
        catch (Exception error) when (error is InvalidOperationException or System.ComponentModel.Win32Exception or IOException)
        {
            Fail("start_failed");
            return false;
        }
        worker.ErrorDataReceived += (_, _) => { };   // drained; never shown (may hold paths)
        worker.BeginErrorReadLine();
        _worker = worker;
        var session = ++_session;
        Starts++;
        _state = Starting;
        _error = _fatalReason = null;
        _outsideWindows = 0;
        _sawStage = false;
        _sent = null;
        _last = null;
        _lastKey = null;
        NotifyChanged();
        try
        {
            var ready = await Read(worker, "ready", After(_t.ReadyMs), session);
            if (ready is null || session != _session) { return false; }
        }
        catch (TimeoutException)
        {
            if (session == _session) { Fail("ready_timeout"); }
            return false;
        }
        _state = Running;
        _retryMs = _t.RetryMinMs;
        NotifyChanged();
        return true;
    }

    private async Task<JsonObject?> Exchange(byte[] png, long session)
    {
        var worker = _worker!;
        var deadline = After(_t.FrameTimeoutMs);
        try
        {
            var length = new byte[4];
            BinaryPrimitives.WriteInt32LittleEndian(length, png.Length);
            var input = worker.StandardInput.BaseStream;
            var write = _pendingWrite = WriteFrame(input, length, png);
            await write.WaitAsync(Remaining(deadline));
            if (session != _session) { return null; }
            FramesSent++;
            return await Read(worker, "state", deadline, session);
        }
        catch (TimeoutException)
        {
            if (session == _session) { Fail("frame_timeout"); }
            return null;
        }
        catch (Exception error) when (error is IOException or ObjectDisposedException or InvalidOperationException)
        {
            if (session == _session) { Fail("exited"); }
            return null;
        }
    }

    private static async Task WriteFrame(Stream input, byte[] length, byte[] png)
    {
        await input.WriteAsync(length);
        await input.WriteAsync(png);
        await input.FlushAsync();
    }

    private static TimeSpan Remaining(long deadline)
    {
        var ticks = deadline - Now;
        if (ticks <= 0) { throw new TimeoutException(); }
        return TimeSpan.FromSeconds((double)ticks / Stopwatch.Frequency);
    }

    /// <summary>The next protocol line of <paramref name="expected"/> type; a fatal line, the end of the stream or too many
    /// other lines fail the worker (null). Throws TimeoutException at the deadline.</summary>
    private async Task<JsonObject?> Read(Process worker, string expected, long deadline, long session)
    {
        var skipped = 0;
        while (true)
        {
            string? line;
            try { line = await worker.StandardOutput.ReadLineAsync().WaitAsync(Remaining(deadline)); }
            catch (Exception error) when (error is IOException or ObjectDisposedException or InvalidOperationException)
            {
                if (session == _session) { Fail("exited"); }
                return null;
            }
            if (session != _session) { return null; }
            if (line is null) { Fail("exited"); return null; }
            JsonObject? message = null;
            try { message = JsonNode.Parse(line) as JsonObject; }
            catch (JsonException) { }
            var type = message?["type"] is JsonValue kind && kind.TryGetValue<string>(out var text) ? text : null;
            if (type == "fatal")
            {
                var reason = message!["reason"] is JsonValue why && why.TryGetValue<string>(out var said) ? said : null;
                _fatalReason = reason is null ? null : reason.Length > 80 ? reason[..80] : reason;
                Fail("fatal", block: true);
                return null;
            }
            if (type == expected)
            {
                if (!(message!["protocol"] is JsonValue version && version.TryGetValue<int>(out var number) && number == 1))
                {
                    Fail("protocol", block: true);
                    return null;
                }
                return message;
            }
            SkippedLines++;
            if (++skipped > MaxSkippedLines) { Fail("malformed"); return null; }
        }
    }

    private void Apply(JsonObject state)
    {
        var inside = state["in_stage283"] is JsonValue value && value.TryGetValue<bool>(out var flag) && flag;
        _windowAnswers++;
        if (inside) { _windowInside = true; _sawStage = true; }
        _last = state;
        // 2026-12-18 (user): short markers under the advised cards, at a fixed height. A battle answer without advice
        // keeps them only while the same hand is on screen (the user is still selecting); once the cards are played
        // (the hand changes or is gone) or the battle screen is left, they go.
        var boxes = inside ? ReadHighlights(state) : [];
        var battle = inside && state["screen"] is JsonValue screen && screen.TryGetValue<string>(out var name)
            && name is "battle_lesson" or "battle_stage";
        var hand = battle ? HandKey(state) : null;
        if (boxes.Length > 0)
        {
            _boxes = boxes;
            _change = (string?)state["advice"]?["kind"] == "change";
            _markedHand = hand;
            RefreshOverlay();
        }
        else if (!battle || hand is null || hand != _markedHand) { HideOverlay(); }
        var key = Key(state);
        if (key != _lastKey)
        {
            _lastKey = key;
            NotifyChanged();
        }
    }

    // The state without its timing, so an unchanged screen does not repaint the panel on every frame.
    private static string Key(JsonObject state)
    {
        var copy = (JsonObject)state.DeepClone();
        copy.Remove("elapsed_ms");
        return copy.ToJsonString();
    }

    /// <summary>The hand's positions and ranks in order (not the lifted/selected flags); null when no hand was read.</summary>
    internal static string? HandKey(JsonObject state)
    {
        if (state["battle"]?["hand"] is not JsonArray hand || hand.Count == 0) { return null; }
        return string.Join(" ", hand.Select(card => $"{(string?)card?["position"]}{card?["rank"]}"));
    }

    /// <summary>advice.highlight as marker bars under the cards (canvas px, clipped to 1280x720; malformed entries are
    /// skipped): the card's x and width, inset and capped, at <see cref="MarkerTop"/>.</summary>
    internal static Rectangle[] ReadHighlights(JsonObject state)
    {
        if (state["advice"]?["highlight"] is not JsonArray list) { return []; }
        var canvas = new Rectangle(Point.Empty, HostGuard.Canvas);
        var boxes = new List<Rectangle>();
        foreach (var item in list)
        {
            if (boxes.Count >= MaxHighlights) { break; }
            if (item is not JsonArray box || box.Count != 4) { continue; }
            var numbers = box.Select(n => n is JsonValue v && v.TryGetValue<double>(out var d) && double.IsFinite(d) ? (int?)Math.Round(d) : null).ToArray();
            if (numbers.Any(n => n is null)) { continue; }
            var width = Math.Min(MarkerMaxWidth, numbers[2]!.Value - MarkerInset * 2);
            var rect = Rectangle.Intersect(new Rectangle(numbers[0]!.Value + MarkerInset, MarkerTop, width, MarkerHeight), canvas);
            if (rect.Width >= 4 && rect.Height >= 4) { boxes.Add(rect); }
        }
        return boxes.ToArray();
    }

    // Left 283 Stage: the worker exits and only a click probe, the panel or a route brings it back. A worker that never
    // saw 283 Stage makes the probe wait longer each time, so a screen that only looks like it does not start Python
    // on every click.
    private void Sleep()
    {
        Cancel();
        Drop(graceful: true);
        _state = Off;
        _error = null;
        _last = null;
        _lastKey = null;
        _outsideWindows = 0;
        _restartMs = _sawStage || _restartMs == 0 ? _t.RestartMinMs : Math.Min(_restartMs * 2, _t.RestartMaxMs);
        _restartAt = After(_restartMs);
        NotifyChanged();
    }

    private void Fail(string code, bool block = false)
    {
        Drop(graceful: false);
        _state = Failed;
        _error = code;
        _last = null;
        _lastKey = null;
        _retryAt = After(_retryMs);
        _retryMs = Math.Min(_retryMs * 2, _t.RetryMaxMs);
        if (block) { _blocked = true; }
        _windowEnd = 0;
        _prev = null;
        NotifyChanged();
    }

    private void RefreshOverlay()
    {
        if (!_overlayEnabled || _boxes.Length == 0 || _state != Running || _disposed || _viewport() is not { } viewport)
        {
            if (OverlayShown) { _overlay?.Hide(); OverlayShown = false; }
            return;
        }
        try
        {
            _overlay ??= new Stage283OverlayWindow(_owner);
            _overlay.Show(viewport, _boxes, _change);
            OverlayShown = true;
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or ExternalException)
        {
            _overlay?.Hide();
            OverlayShown = false;
        }
    }

    private void HideOverlay()
    {
        _boxes = [];
        _markedHand = null;
        if (OverlayShown) { _overlay?.Hide(); }
        OverlayShown = false;
    }

    /// <summary>Ends the current worker: a graceful zero-length frame, then a kill if it has not exited in time.</summary>
    private void Drop(bool graceful)
    {
        HideOverlay();
        _sent = null;
        if (_worker is not { } worker) { return; }
        _worker = null;
        _session++;
        var write = _pendingWrite;
        _pendingWrite = null;
        if (!graceful) { ReleaseWorker(worker, write); return; }
        var grace = _t.ExitGraceMs;
        _ = Task.Run(async () =>
        {
            using var timeout = new CancellationTokenSource(grace);
            Task? exit = null;
            try
            {
                // The deadline includes a pipe write blocked behind an in-flight frame, not just process exit.
                exit = ExitWorker(worker, timeout.Token);
                await exit.WaitAsync(TimeSpan.FromMilliseconds(grace));
            }
            catch (Exception error) when (error is IOException or ObjectDisposedException or InvalidOperationException or OperationCanceledException or TimeoutException) { }
            finally
            {
                // Killing closes the child's pipe end. Do not synchronously dispose the stream while its write is
                // still completing; observe that write and release the process afterwards, outside the UI thread.
                ReleaseWorker(worker, Task.WhenAll(write ?? Task.CompletedTask, exit ?? Task.CompletedTask));
            }
        });
    }

    private static async Task ExitWorker(Process worker, CancellationToken cancellation)
    {
        var input = worker.StandardInput.BaseStream;
        await input.WriteAsync(new byte[4], cancellation);
        await input.FlushAsync(cancellation);
        await worker.WaitForExitAsync(cancellation);
    }

    private static void ReleaseWorker(Process worker, Task? pending)
    {
        Kill(worker);
        if (pending is { IsCompleted: false })
        {
            _ = pending.ContinueWith(done => { _ = done.Exception; worker.Dispose(); }, TaskScheduler.Default);
        }
        else { _ = pending?.Exception; worker.Dispose(); }
    }

    private static void Kill(Process worker)
    {
        try { if (!worker.HasExited) { worker.Kill(entireProcessTree: true); } }
        catch (Exception error) when (error is InvalidOperationException or System.ComponentModel.Win32Exception or AggregateException) { }
    }

    /// <summary>status.update.stage283: the latest state line as sent by the worker, plus the host's fields.</summary>
    internal JsonObject Status()
    {
        var status = _last?.DeepClone() as JsonObject ?? new JsonObject();
        status["supported"] = true;
        status["worker"] = _state;
        status["error"] = _error;
        status["fatal_reason"] = _fatalReason;
        status["watching"] = _watching;
        status["suspended"] = _suspended;
        status["overlay"] = _overlayEnabled;
        status["strategy"] = Strategy();
        return status;
    }

    public void Dispose()
    {
        if (_disposed) { return; }
        _disposed = true;
        _timer.Dispose();
        _overlay?.Dispose();
        _overlay = null;
        OverlayShown = false;
        // Shutdown must not synchronously wait for space in a worker's stdin on the UI thread.
        Drop(graceful: false);
    }
}

/// <summary>
/// Pure C# colour precheck for 283 Stage (ROIs and thresholds of agent/core/stage283_screen.py, sampled every 3rd pixel):
/// decides only whether to start the Python worker. Null = nothing 283-like on this frame. BGRA 1280x720 pixels.
/// </summary>
internal static class Stage283Precheck
{
    private static readonly Rectangle Confirm = Box(460, 625, 660, 690), Change = Box(705, 630, 905, 690),
        Board = Box(60, 110, 840, 600), Notebook = Box(780, 90, 1250, 580), AddButton = Box(640, 625, 850, 690),
        StartButton = Box(320, 515, 620, 595), ResultPaper = Box(60, 190, 740, 420), ResultOk = Box(1090, 640, 1250, 700);

    private static Rectangle Box(int x0, int y0, int x1, int y1) => Rectangle.FromLTRB(x0, y0, x1, y1);

    internal static bool Likely(TranslationFrame frame) => Screen(frame) is not null;

    internal static string? Screen(TranslationFrame frame)
    {
        var p = frame.Pixels;
        if (p.Length != 1280 * 720 * 4) { return null; }
        if (Fraction(p, Confirm, Pink) > 0.3 && Fraction(p, Change, Blue) > 0.15) { return "battle"; }
        if (Fraction(p, ResultOk, DarkPink) > 0.2 && Fraction(p, ResultPaper, White) > 0.4) { return "result"; }
        var board = Fraction(p, Board, White);
        if (Fraction(p, Notebook, Cream) > 0.06 && board < 0.45) { return "jishuren"; }
        if (Fraction(p, AddButton, DarkMagenta) > 0.3 && board < 0.3) { return "card_pick"; }
        if (board > 0.3 && Fraction(p, StartButton, Pink) > 0.1) { return "week_board"; }
        return null;
    }

    private static bool Pink(int r, int g, int b) => r > 190 && g < 140 && b > 130 && b < 215;
    private static bool Blue(int r, int g, int b) => b > 150 && r < 120 && b - r > 50;
    private static bool White(int r, int g, int b) => Math.Min(r, Math.Min(g, b)) > 225;
    private static bool Cream(int r, int g, int b) => r > 225 && g > 205 && b < 215 && r - b > 18;
    private static bool DarkMagenta(int r, int g, int b) => r > 100 && r < 175 && g < 90 && b > 80 && b < 150;
    private static bool DarkPink(int r, int g, int b) => r > 90 && g < 70 && b > 60;

    private static double Fraction(byte[] pixels, Rectangle box, Func<int, int, int, bool> test)
    {
        int hit = 0, all = 0;
        for (var y = box.Top; y < box.Bottom; y += 3)
        for (var x = box.Left; x < box.Right; x += 3)
        {
            var i = (y * 1280 + x) * 4;
            all++;
            if (test(pixels[i + 2], pixels[i + 1], pixels[i])) { hit++; }
        }
        return all == 0 ? 0 : (double)hit / all;
    }
}
