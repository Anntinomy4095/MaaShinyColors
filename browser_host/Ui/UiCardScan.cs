using System.Diagnostics;
using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>Optional scope/filter/resume options validated for <c>cards.scan.start</c>.</summary>
internal sealed record CardScanRequest(
    IReadOnlyList<string>? Tabs = null,
    IReadOnlyList<string>? Categories = null,
    bool StopBelowSsr = false,
    bool Resume = true);

/// <summary>Host-side surface of the 「扫描持有卡」 button (cards.scan.start / stop / status).</summary>
internal interface IUiCardScan
{
    bool Active { get; }
    /// <summary>The <c>card_scan</c> object merged into status.update (state, progress, blocker, last result).</summary>
    JsonObject Status();
    /// <summary>Null when started, otherwise a short refusal code (nothing was launched).</summary>
    string? Start(CardScanRequest? request = null);
    bool RequestStop();
    /// <summary>Called periodically on the UI thread: tail events, count frames, enforce limits, finalize.</summary>
    void Tick();
    /// <summary>(event name, data) for the page; only protocol events (log.append).</summary>
    event Action<string, JsonObject>? Output;
}

/// <summary>Everything one scan run needs on disk; paths live in a fresh private folder and never reach the page.</summary>
internal sealed record CardScanLaunch(string RunId, string Folder, string ConfigPath, string EventsPath, string StopPath,
    string SummaryPath, string SessionPath);

/// <summary>Bounded limits of the UI-launched scan (the CLI's supervised full-library budget).</summary>
internal sealed record CardScanLimits(
    int CooperativeGraceMs = 90_000,
    int KillWaitMs = 5_000,
    int EmergencyWaitMs = 10_000,
    int ExitDrainMs = 3_000,
    int DeadlineMarginMs = 5 * 60_000,
    long MaxEventBytes = 32L * 1024 * 1024,
    int MaxLineBytes = 16_384,
    int MaxSummaryBytes = 16 * 1024 * 1024);

/// <summary>
/// The page's 「扫描持有卡」: launches exactly the CLI's supervised CardScan (<c>.venv</c> python tools/run_tasks.py --live
/// --supervised-task, one task, <c>allow_spend: []</c>) as one child process with a private generated config, events,
/// summary and stop file. The page can only start (after its own confirmation), stop and watch; it never supplies a path,
/// option or budget. The host adds no click of its own: the child talks to the host's existing pipeline-input bridge, which
/// still admits only enabled action-table actions on fresh frames. Success is read from the run summary (a complete scan
/// that wrote both import modules), never from the exit code. A child that ignores 停止 is killed and shown as uncertain;
/// nothing is retried. Not thread safe: Start/Tick/RequestStop all run on the UI thread.
/// </summary>
internal sealed partial class UiCardScanSupervisor : IUiCardScan, IDisposable
{
    internal const string RunScript = "tools/run_tasks.py";
    internal const int MaxScrollsPerTab = 120;
    internal const int MaxFrames = 600;
    internal const int MaxHolds = 20;
    internal const int SessionMinutes = 50;
    internal const int TaskTimeoutS = 2700;
    internal static readonly string[] ValidTabs = { "support", "produce" };
    internal static readonly string[] ValidCategories =
    {
        "prelude", "casting", "twilight", "mysongs", "parallel",
        "limited", "general", "collabo", "event", "other",
    };
    private static readonly string[] ImportModules = { "owned-levels.js", "inventory-scan.js" };

    private readonly string _repoRoot;
    private readonly string _runsRoot;
    private readonly string _framesRoot;
    private readonly string _outputGameAssets;
    private readonly Func<string?> _blocker;
    private readonly Func<string?> _sessionPath;
    private readonly Func<JsonObject>? _hostStatus;
    private readonly Func<CardScanLaunch, ProcessStartInfo> _command;
    private readonly Func<long> _clockMs;
    private readonly CardScanLimits _limits;
    private Run? _run;
    private int _finishedSeq;
    private JsonObject? _last;
    private string? _scanId;
    private string? _resumeActivity;
    private string? _pendingResumeStamp;
    private PendingResumeSummary? _pendingResumeCache;

    internal void InvalidateResume()
    {
        _last = null;
        _scanId = null;
        _resumeActivity = null;
        _pendingResumeStamp = null;
        _pendingResumeCache = null;
    }

    private readonly record struct PendingResumeSummary(
        int CardsRead,
        int SkippedRows,
        IReadOnlyList<string> Tabs,
        IReadOnlyList<string> Categories,
        bool StopBelowSsr,
        IReadOnlyList<string> CompletedTabs);

    [GeneratedRegex("^[A-Za-z0-9_:.-]{1,80}$")] private static partial Regex ReasonCode();

    internal UiCardScanSupervisor(string repoRoot, Func<string?> blocker, Func<string?> sessionPath,
        Func<CardScanLaunch, ProcessStartInfo>? command = null, Func<long>? clockMs = null, CardScanLimits? limits = null,
        string? runsRoot = null, string? framesRoot = null, string? outputGameAssets = null, Func<JsonObject>? hostStatus = null)
    {
        _repoRoot = Path.GetFullPath(repoRoot);
        var privateRoot = Path.GetFullPath(Path.Combine(_repoRoot, "dev_assets", "private")) + Path.DirectorySeparatorChar;
        _runsRoot = Path.GetFullPath(runsRoot ?? Path.Combine(_repoRoot, "dev_assets", "private", "card-scan-ui"));
        _framesRoot = Path.GetFullPath(framesRoot ?? Path.Combine(_repoRoot, "dev_assets", "private", "card-scan"));
        if (!_runsRoot.StartsWith(privateRoot, StringComparison.OrdinalIgnoreCase)) { throw new ArgumentException("扫描目录必须位于 dev_assets/private 内。"); }
        _outputGameAssets = Path.GetFullPath(outputGameAssets ?? Path.Combine(UiPaths.OutputUiFolder(), "game-assets"));
        _blocker = blocker;
        _sessionPath = sessionPath;
        _hostStatus = hostStatus;
        _command = command ?? DefaultCommand;
        _clockMs = clockMs ?? (() => Stopwatch.GetTimestamp() * 1000 / Stopwatch.Frequency);
        _limits = limits ?? new CardScanLimits();
    }

    public event Action<string, JsonObject>? Output;

    public bool Active => _run is not null;
    internal string RunsRoot => _runsRoot;
    private bool Resumable => _scanId is not null && _resumeActivity is not null
        && InputActivity(_hostStatus?.Invoke()) is string activity && activity == _resumeActivity;

    internal static bool IsValidRequest(CardScanRequest? request)
    {
        if (request is null) { return true; }
        if (request.Tabs is { } tabs)
        {
            if (tabs.Count is < 1 or > 2 || tabs.Distinct(StringComparer.Ordinal).Count() != tabs.Count
                || !tabs.All(t => ValidTabs.Contains(t, StringComparer.Ordinal)))
            { return false; }
        }
        if (request.Categories is { } cats)
        {
            if (cats.Count > ValidCategories.Length || cats.Distinct(StringComparer.Ordinal).Count() != cats.Count
                || !cats.All(c => ValidCategories.Contains(c, StringComparer.Ordinal)))
            { return false; }
        }
        return true;
    }

    internal static bool TryParseRequest(JsonElement parameters, out CardScanRequest? request)
    {
        request = null;
        if (parameters.ValueKind != JsonValueKind.Object) { return false; }
        IReadOnlyList<string>? tabs = null;
        if (parameters.TryGetProperty("tabs", out var tElem))
        {
            if (tElem.ValueKind != JsonValueKind.Array) { return false; }
            var list = new List<string>();
            foreach (var item in tElem.EnumerateArray())
            {
                if (item.ValueKind != JsonValueKind.String || item.GetString() is not string s) { return false; }
                list.Add(s);
            }
            tabs = list;
        }
        IReadOnlyList<string>? categories = null;
        if (parameters.TryGetProperty("categories", out var cElem))
        {
            if (cElem.ValueKind != JsonValueKind.Array) { return false; }
            var list = new List<string>();
            foreach (var item in cElem.EnumerateArray())
            {
                if (item.ValueKind != JsonValueKind.String || item.GetString() is not string s) { return false; }
                list.Add(s);
            }
            categories = list;
        }
        var stopBelowSsr = false;
        if (parameters.TryGetProperty("stop_below_ssr", out var sElem))
        {
            if (sElem.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) { return false; }
            stopBelowSsr = sElem.GetBoolean();
        }
        var resume = true;
        if (parameters.TryGetProperty("resume", out var rElem))
        {
            if (rElem.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) { return false; }
            resume = rElem.GetBoolean();
        }
        var candidate = new CardScanRequest(tabs, categories, stopBelowSsr, resume);
        if (!IsValidRequest(candidate)) { return false; }
        request = candidate;
        return true;
    }

    /// <summary>The generated run config: supervised CardScan with validated scope/filter/resume options, no spend, no preset.</summary>
    internal static JsonObject BuildConfig(CardScanRequest? request = null, string? scanId = null, string? resumeRecord = null)
    {
        var req = request ?? new CardScanRequest();
        if (!IsValidRequest(req)) { throw new ArgumentException("invalid_scan_options"); }
        var tabs = req.Tabs is { Count: > 0 } ? req.Tabs : ValidTabs;
        var categories = req.Categories is { Count: > 0 }
            ? req.Categories.OrderBy(c => Array.IndexOf(ValidCategories, c)).ToArray()
            : Array.Empty<string>();
        var option = new JsonObject
        {
            ["tabs"] = new JsonArray(tabs.Select(t => (JsonNode)JsonValue.Create(t)!).ToArray()),
            ["categories"] = new JsonArray(categories.Select(c => (JsonNode)JsonValue.Create(c)!).ToArray()),
            ["stop_below_ssr"] = req.StopBelowSsr,
            ["fast_scroll"] = true,
            ["max_scrolls_per_tab"] = MaxScrollsPerTab,
            ["max_frames"] = MaxFrames,
            ["max_holds"] = MaxHolds,
            ["resume_record"] = resumeRecord ?? (req.Resume ? "latest" : "none"),
        };
        if (!string.IsNullOrEmpty(scanId)) { option["scan_id"] = scanId; }
        return new JsonObject
        {
            ["preset"] = null,
            ["tasks"] = new JsonArray(new JsonObject
            {
                ["name"] = "CardScan",
                ["option"] = option,
            }),
            ["session_max_minutes"] = SessionMinutes,
            ["task_timeout_s"] = TaskTimeoutS,
            ["allow_spend"] = new JsonArray(),
        };
    }

    /// <summary>The fixed argument list after the interpreter: run_tasks.py --live --supervised-task with the private files.</summary>
    internal static IReadOnlyList<string> RunArguments(string repoRoot, CardScanLaunch launch) => new[]
    {
        "-X", "utf8", Path.Combine(repoRoot, RunScript), "--live", "--supervised-task",
        "--config", launch.ConfigPath, "--session", launch.SessionPath,
        "--summary", launch.SummaryPath, "--events", launch.EventsPath, "--stop-file", launch.StopPath,
    };

    internal ProcessStartInfo DefaultCommand(CardScanLaunch launch)
    {
        var python = Path.Combine(_repoRoot, ".venv", "Scripts", "python.exe");
        if (!File.Exists(python)) { throw new InvalidOperationException("python_env_missing"); }
        var info = UiEngineSupervisor.NewStartInfo(_repoRoot, python);
        foreach (var argument in RunArguments(_repoRoot, launch)) { info.ArgumentList.Add(argument); }
        return info;
    }

    private static string? InputActivity(JsonObject? status)
    {
        if (status?["manual_click_seq"] is not { } manual || status["run_window"] is not { } window
            || status["clicks_this_run"] is not { } clicks) { return null; }
        return $"{manual}:{window}:{clicks}";
    }

    public string? Start(CardScanRequest? request = null)
    {
        if (!IsValidRequest(request)) { return "invalid_scan_options"; }
        if (_run is not null) { return "already_running"; }
        if (_blocker() is string blocker) { return blocker; }
        var session = _sessionPath();
        if (string.IsNullOrEmpty(session) || !File.Exists(session)) { return "session_unavailable"; }
        var req = request ?? new CardScanRequest();
        var resumeRecord = req.Resume ? "latest" : "none";
        var sameSessionResume = req.Resume && Resumable;
        _scanId = sameSessionResume ? _scanId : Guid.NewGuid().ToString("N");
        _resumeActivity = null;
        var stamp = DateTime.UtcNow.ToString("yyyyMMdd'T'HHmmss'Z'", CultureInfo.InvariantCulture);
        Directory.CreateDirectory(_runsRoot);
        // One folder per run, never reused: a second start within the same second gets a numeric suffix.
        string? folder = null;
        for (var attempt = 1; attempt <= 20 && folder is null; attempt++)
        {
            var candidate = Path.Combine(_runsRoot, attempt == 1 ? stamp : $"{stamp}-{attempt}");
            if (Directory.Exists(candidate)) { continue; }
            try { Directory.CreateDirectory(candidate); folder = candidate; }
            catch (IOException) { }
        }
        if (folder is null) { return "folder_unavailable"; }
        var launch = new CardScanLaunch("card-scan-ui-" + Path.GetFileName(folder), folder, Path.Combine(folder, "config.json"), Path.Combine(folder, "events.jsonl"),
            Path.Combine(folder, "stop.flag"), Path.Combine(folder, "summary.json"), session);
        using (var stream = new FileStream(launch.ConfigPath, FileMode.CreateNew, FileAccess.Write))
        { stream.Write(Encoding.UTF8.GetBytes(BuildConfig(req, _scanId, resumeRecord).ToJsonString(UiMessageRouter.JsonOptions))); }

        ProcessStartInfo info;
        try { info = _command(launch); }
        catch (InvalidOperationException exception) { return ReasonOf(exception.Message, "launch_failed"); }
        var process = new Process { StartInfo = info, EnableRaisingEvents = false };
        var run = new Run(launch, _clockMs(), DateTime.UtcNow)
        { DeadlineMs = (long)(SessionMinutes * 60_000L) + _limits.DeadlineMarginMs };
        process.OutputDataReceived += (_, line) => { if (line.Data is not null && run.Stdout.Count < 2_000) { run.Stdout.Enqueue(line.Data); } };
        process.ErrorDataReceived += (_, line) => { if (line.Data is not null && run.Stderr.Count < 2_000) { run.Stderr.Enqueue(line.Data); } };
        try { if (!process.Start()) { process.Dispose(); return "launch_failed"; } }
        catch (System.ComponentModel.Win32Exception) { process.Dispose(); return "launch_failed"; }
        try { process.StandardInput.Close(); } catch (IOException) { }
        process.BeginOutputReadLine();
        process.BeginErrorReadLine();
        run.Process = process;
        _run = run;
        Log("info", "扫描持有卡已开始：只读、约 10–20 分钟，请不要触碰游戏画面。");
        return null;
    }

    public bool RequestStop() => RequestStop("user_stop");

    private bool RequestStop(string reason)
    {
        var run = _run;
        if (run is null || run.Finalized) { return false; }
        if (run.StopRequestedMs is null)
        {
            run.StopRequestedMs = _clockMs();
            run.StopReason = reason;
            try
            {
                using var _ = new FileStream(run.Launch.StopPath, FileMode.OpenOrCreate, FileAccess.Write, FileShare.ReadWrite);
            }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
            {
                Log("error", "无法写入停止文件；宽限期后将终止扫描进程，结果不确定。");
            }
            Log("warn", reason == "user_stop" ? "正在停止扫描：回到首页后结束。" : "扫描超出预定时长，已请求停止。");
        }
        return true;
    }

    public void Tick()
    {
        var run = _run;
        if (run is null) { return; }
        _ = _blocker();   // keeps the host's click-activity sampling current while this run owns the input
        DrainOutput(run);
        TailEvents(run);
        if (run.Ticks++ % 4 == 0) { CountFrames(run); }
        var now = _clockMs();
        if (run.Process!.HasExited)
        {
            run.Process.WaitForExit(_limits.ExitDrainMs);
            DrainOutput(run);
            TailEvents(run);
            Finalize(run);
            return;
        }
        if (run.StopRequestedMs is null && now - run.StartMs > run.DeadlineMs) { RequestStop("deadline"); }
        if (run.StopRequestedMs is { } stopped && !run.Killed && now - stopped > _limits.CooperativeGraceMs)
        {
            run.Killed = true;
            try { run.Process.Kill(entireProcessTree: true); }
            catch (Exception exception) when (exception is InvalidOperationException or System.ComponentModel.Win32Exception) { }
            Log("error", "扫描进程未在宽限期内停止，已终止；结果不确定，请核对游戏画面。");
        }
    }

    private sealed record ScopeKey(IReadOnlyList<string> Tabs, IReadOnlyList<string> Categories, bool StopBelowSsr);

    private static ScopeKey ParseScope(JsonElement root)
    {
        var tabs = new List<string>();
        var categories = new List<string>();
        var stopBelowSsr = false;
        if (root.TryGetProperty("scope", out var sc) && sc.ValueKind == JsonValueKind.Object)
        {
            if (sc.TryGetProperty("tabs", out var te) && te.ValueKind == JsonValueKind.Array)
            {
                foreach (var item in te.EnumerateArray())
                {
                    if (item.ValueKind == JsonValueKind.String && item.GetString() is string s) { tabs.Add(s); }
                }
            }
            if (sc.TryGetProperty("categories", out var ce) && ce.ValueKind == JsonValueKind.Array)
            {
                foreach (var item in ce.EnumerateArray())
                {
                    if (item.ValueKind == JsonValueKind.String && item.GetString() is string s) { categories.Add(s); }
                }
            }
            if (sc.TryGetProperty("stop_below_ssr", out var se) && se.ValueKind is JsonValueKind.True or JsonValueKind.False)
            {
                stopBelowSsr = se.GetBoolean();
            }
        }
        if (tabs.Count == 0) { tabs.AddRange(ValidTabs); }
        categories.Sort((a, b) => Array.IndexOf(ValidCategories, a).CompareTo(Array.IndexOf(ValidCategories, b)));
        return new ScopeKey(tabs, categories, stopBelowSsr);
    }

    private PendingResumeSummary? ReadPendingResume()
    {
        try
        {
            var dir = new DirectoryInfo(_framesRoot);
            if (!dir.Exists) { _pendingResumeStamp = null; _pendingResumeCache = null; return null; }
            var files = dir.EnumerateFiles("card-scan-*.json").OrderByDescending(f => f.Name, StringComparer.Ordinal).ToList();
            var stamp = string.Join("|", files.Select(f => $"{f.Name}:{f.Length}:{f.LastWriteTimeUtc.Ticks}"));
            if (stamp == _pendingResumeStamp) { return _pendingResumeCache; }

            var prefixLen = "card-scan-yyyyMMddTHHmmssZ".Length;
            string? newestComplete = null;
            foreach (var file in files)
            {
                if (file.Name.EndsWith("-partial.json", StringComparison.Ordinal)) { continue; }
                if (file.Length <= 0 || file.Length > 16 * 1024 * 1024) { continue; }
                try
                {
                    using var doc = JsonDocument.Parse(File.ReadAllText(file.FullName));
                    if (doc.RootElement.ValueKind != JsonValueKind.Object) { continue; }
                    var prefix = file.Name.Length >= prefixLen ? file.Name[..prefixLen] : file.Name;
                    if (newestComplete is null || string.CompareOrdinal(prefix, newestComplete) > 0) { newestComplete = prefix; }
                }
                catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or JsonException) { }
            }

            var candidates = new List<(string Name, string ScanId, int CardsRead, int SkippedRows, ScopeKey Scope, IReadOnlyList<string> CompletedTabs)>();
            foreach (var file in files)
            {
                if (!file.Name.EndsWith("-partial.json", StringComparison.Ordinal)) { continue; }
                if (file.Length <= 0 || file.Length > 16 * 1024 * 1024) { continue; }
                var partialPrefix = file.Name.Length >= prefixLen ? file.Name[..prefixLen] : file.Name;
                if (newestComplete is not null && string.CompareOrdinal(newestComplete, partialPrefix) >= 0) { continue; }
                try
                {
                    using var doc = JsonDocument.Parse(File.ReadAllText(file.FullName));
                    var root = doc.RootElement;
                    if (root.ValueKind != JsonValueKind.Object) { continue; }
                    if (!root.TryGetProperty("complete", out var cProp) || cProp.ValueKind != JsonValueKind.False) { continue; }
                    if (!root.TryGetProperty("tab_checkpoints", out var tc) || tc.ValueKind != JsonValueKind.Object) { continue; }
                    var scope = ParseScope(root);
                    var scanId = root.TryGetProperty("scan_id", out var sid) && sid.ValueKind == JsonValueKind.String ? sid.GetString() ?? "" : "";
                    var ids = new HashSet<string>(StringComparer.Ordinal);
                    if (root.TryGetProperty("cards", out var cards) && cards.ValueKind == JsonValueKind.Object)
                    {
                        foreach (var prop in cards.EnumerateObject()) { ids.Add(prop.Name); }
                    }
                    if (root.TryGetProperty("candidates", out var cands) && cands.ValueKind == JsonValueKind.Object)
                    {
                        foreach (var prop in cands.EnumerateObject()) { ids.Add(prop.Name); }
                    }
                    if (ids.Count <= 0) { continue; }
                    var skippedRows = 0;
                    var completedTabs = new List<string>();
                    foreach (var tabProp in tc.EnumerateObject())
                    {
                        if (tabProp.Value.ValueKind != JsonValueKind.Object) { continue; }
                        if (tabProp.Value.TryGetProperty("max_row", out var mr) && mr.ValueKind == JsonValueKind.Number
                            && mr.TryGetInt32(out var mrVal) && mrVal >= 0)
                        { skippedRows += mrVal + 1; }
                        if (tabProp.Value.TryGetProperty("complete", out var tcDone) && tcDone.ValueKind == JsonValueKind.True)
                        { completedTabs.Add(tabProp.Name); }
                    }
                    candidates.Add((file.Name, scanId, ids.Count, skippedRows, scope, completedTabs));
                }
                catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or JsonException) { }
            }

            PendingResumeSummary? chosen = null;
            if (candidates.Count > 0)
            {
                var targetId = candidates[0].ScanId;
                var picked = candidates
                    .Where(c => !string.IsNullOrEmpty(targetId) && c.ScanId == targetId)
                    .OrderByDescending(c => c.CardsRead)
                    .ThenByDescending(c => c.Name, StringComparer.Ordinal)
                    .FirstOrDefault();
                if (string.IsNullOrEmpty(picked.Name)) { picked = candidates[0]; }
                chosen = new PendingResumeSummary(picked.CardsRead, picked.SkippedRows, picked.Scope.Tabs,
                    picked.Scope.Categories, picked.Scope.StopBelowSsr, picked.CompletedTabs);
            }
            _pendingResumeStamp = stamp;
            _pendingResumeCache = chosen;
            return chosen;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { return null; }
    }

    private JsonObject? PendingResume()
    {
        if (ReadPendingResume() is not { } s) { return null; }
        return new JsonObject
        {
            ["cards_read"] = s.CardsRead,
            ["skipped_rows"] = s.SkippedRows,
            ["tabs"] = new JsonArray(s.Tabs.Select(t => (JsonNode)JsonValue.Create(t)!).ToArray()),
            ["categories"] = new JsonArray(s.Categories.Select(c => (JsonNode)JsonValue.Create(c)!).ToArray()),
            ["stop_below_ssr"] = s.StopBelowSsr,
            ["completed_tabs"] = new JsonArray(s.CompletedTabs.Select(t => (JsonNode)JsonValue.Create(t)!).ToArray()),
            ["same_session"] = Resumable,
        };
    }

    public JsonObject Status()
    {
        var run = _run;
        var status = new JsonObject
        {
            ["state"] = run is null ? (_last is null ? "idle" : "finished") : run.StopRequestedMs is null ? "running" : "stopping",
            ["blocker"] = run is null ? _blocker() : null,
            ["finished_seq"] = _finishedSeq,
        };
        if (run is not null)
        {
            status["tab"] = run.Tab;
            status["phase"] = run.Phase;
            status["scrolls"] = run.Scrolls;
            status["frames"] = run.Frames;
            status["elapsed_s"] = (int)Math.Max(0, (_clockMs() - run.StartMs) / 1000);
        }
        else if (_last is not null)
        {
            foreach (var (key, value) in _last) { status[key] = value?.DeepClone(); }
        }
        status["resumable"] = Resumable;
        status["pending_resume"] = run is null ? PendingResume() : null;
        return status;
    }

    private void DrainOutput(Run run)
    {
        while (run.Stdout.TryDequeue(out _)) { }
        while (run.Stderr.TryDequeue(out _)) { }
    }

    /// <summary>Reads appended complete lines of the private events file: the selected tab and the wheel steps.</summary>
    private void TailEvents(Run run)
    {
        try
        {
            var info = new FileInfo(run.Launch.EventsPath);
            if (!info.Exists || info.Length <= run.EventsOffset || info.Length > _limits.MaxEventBytes) { return; }
            using var stream = new FileStream(info.FullName, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            stream.Seek(run.EventsOffset, SeekOrigin.Begin);
            var buffer = new byte[Math.Min(info.Length - run.EventsOffset, 256 * 1024)];
            var read = stream.Read(buffer, 0, buffer.Length);
            var end = -1;
            for (var index = read - 1; index >= 0; index--) { if (buffer[index] == (byte)'\n') { end = index; break; } }
            if (end < 0)
            {
                // No complete line yet; a buffer-sized run without a newline is garbage and is skipped, never re-read forever.
                if (read == buffer.Length) { run.EventsOffset += read; }
                return;
            }
            run.EventsOffset += end + 1;
            foreach (var line in Encoding.UTF8.GetString(buffer, 0, end).Split('\n'))
            {
                if (line.Length == 0 || line.Length > _limits.MaxLineBytes) { continue; }
                ApplyEvent(run, line);
            }
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { }
    }

    internal static void ApplyEvent(Run run, string line)
    {
        try
        {
            using var doc = JsonDocument.Parse(line);
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object
                || !root.TryGetProperty("event", out var kind) || kind.GetString() != "node"
                || !root.TryGetProperty("status", out var status) || status.GetString() != "succeeded"
                || !root.TryGetProperty("node", out var node) || node.GetString() is not string name) { return; }
            switch (name)
            {
                case "SC.CardScan.List.TapSupport": run.Tab = "support"; run.Phase = "scan"; break;
                case "SC.CardScan.List.TapProduce": run.Tab = "produce"; run.Phase = "scan"; break;
                case "SC.CardScan.List.ScrollDown":
                case "SC.CardScan.List.ScrollDownFast":
                case "SC.CardScan.List.ScrollUp": run.Scrolls++; run.Phase = "scan"; break;
                default:
                    if (name.StartsWith("SC.CardScan.Filter.", StringComparison.Ordinal)) { run.Phase = "filter"; }
                    else if (name.StartsWith("SC.CardScan.Detail.", StringComparison.Ordinal)
                             || name.StartsWith("SC.CardScan.List.TapTile", StringComparison.Ordinal))
                    { run.Phase = "detail"; }
                    break;
            }
        }
        catch (JsonException) { }
    }

    /// <summary>Frames the scanner saved for this run: the newest card-scan-&lt;UTC&gt; folder created after the launch.</summary>
    private void CountFrames(Run run)
    {
        try
        {
            if (!Directory.Exists(_framesRoot)) { return; }
            DirectoryInfo? newest = null;
            foreach (var dir in new DirectoryInfo(_framesRoot).EnumerateDirectories("card-scan-*"))
            {
                if (dir.CreationTimeUtc >= run.StartUtc.AddSeconds(-5) && (newest is null || dir.CreationTimeUtc > newest.CreationTimeUtc)) { newest = dir; }
            }
            if (newest is not null) { run.Frames = newest.EnumerateFiles("frame-*.png").Count(); }
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { }
    }

    private void Finalize(Run run)
    {
        run.Finalized = true;
        var exitCode = run.Process!.ExitCode;
        var result = ReadResult(run, exitCode);
        run.Process.Dispose();
        _run = null;
        _finishedSeq++;
        result["finished_seq"] = _finishedSeq;
        result["elapsed_s"] = (int)Math.Max(0, (_clockMs() - run.StartMs) / 1000);
        _pendingResumeStamp = null;
        _pendingResumeCache = null;
        _last = result;
        var outcome = (string)result["outcome"]!;
        if (outcome == "scanned")
        {
            _scanId = null;
            _resumeActivity = null;
        }
        else if (outcome is "partial" or "stopped")
        {
            _resumeActivity = InputActivity(_hostStatus?.Invoke());
        }
        else
        {
            _scanId = null;
            _resumeActivity = null;
        }
        var imported = result["imported"]!.GetValue<bool>();
        Log(outcome == "scanned" ? "info" : "warn", outcome == "scanned"
            ? (imported ? "扫描完成，结果已写入本机导入文件。" : "扫描完成，但没有写出导入文件。")
            : imported ? $"扫描未完整完成（{outcome}）；已读结果已保存，下次可继续扫描。"
            : $"扫描未完整完成（{outcome}）；已保存断点进度，下次可继续扫描。");
    }

    /// <summary>Outcome strictly from the run summary: scanned only for a complete scan that wrote both import modules.</summary>
    private JsonObject ReadResult(Run run, int exitCode)
    {
        var result = new JsonObject { ["outcome"] = "failed", ["reason"] = $"engine_exit_{exitCode}", ["imported"] = false, ["cards"] = null, ["unconfirmed"] = null, ["tabs"] = new JsonArray() };
        if (run.Killed) { result["outcome"] = "uncertain"; result["reason"] = "killed_after_stop"; return result; }
        JsonElement report = default;
        var stopped = "";
        try
        {
            var info = new FileInfo(run.Launch.SummaryPath);
            if (!info.Exists || info.Length > _limits.MaxSummaryBytes)
            {
                if (run.StopReason is not null) { result["outcome"] = "stopped"; result["reason"] = run.StopReason; }
                return result;
            }
            using var doc = JsonDocument.Parse(File.ReadAllText(info.FullName));
            if (doc.RootElement.TryGetProperty("tasks", out var tasks) && tasks.ValueKind == JsonValueKind.Array && tasks.GetArrayLength() > 0
                && tasks[0].TryGetProperty("reports", out var reports) && reports.ValueKind == JsonValueKind.Array)
            {
                foreach (var item in reports.EnumerateArray())
                {
                    if (!item.TryGetProperty("kind", out var k) || k.GetString() != "card_scan" || !item.TryGetProperty("outcome", out var o)) { continue; }
                    var text = o.GetString() ?? "";
                    if (text.StartsWith("stopped:", StringComparison.Ordinal)) { stopped = text["stopped:".Length..]; }
                    else if (report.ValueKind == JsonValueKind.Undefined) { report = item.Clone(); }
                }
                if (report.ValueKind == JsonValueKind.Undefined && tasks[0].TryGetProperty("fail_reasons", out var fails)
                    && fails.ValueKind == JsonValueKind.Array && fails.GetArrayLength() > 0)
                { result["reason"] = ReasonOf(fails[0].GetString(), (string)result["reason"]!); }
            }
            if (report.ValueKind == JsonValueKind.Undefined)
            {
                if (stopped.Length > 0) { result["outcome"] = "stopped"; result["reason"] = ReasonOf(stopped, "stopped"); }
                else if (run.StopReason is not null) { result["outcome"] = "stopped"; result["reason"] = run.StopReason; }
                return result;
            }
            var outcome = report.GetProperty("outcome").GetString() ?? "";
            if (report.TryGetProperty("cards", out var cards) && cards.TryGetInt32(out var count)) { result["cards"] = count; }
            if (report.TryGetProperty("unconfirmed", out var unc) && unc.TryGetInt32(out var uncCount) && uncCount >= 0) { result["unconfirmed"] = uncCount; }
            if (report.TryGetProperty("tabs", out var tabs) && tabs.ValueKind == JsonValueKind.Array)
            {
                var list = new JsonArray();
                foreach (var tab in tabs.EnumerateArray().Take(4))
                {
                    list.Add(new JsonObject
                    {
                        ["tab"] = ReasonOf(tab.TryGetProperty("tab", out var t) ? t.GetString() : null, "?"),
                        ["complete"] = tab.TryGetProperty("complete", out var c) && c.ValueKind == JsonValueKind.True,
                        ["scrolls"] = tab.TryGetProperty("scrolls", out var s) && s.TryGetInt32(out var n) ? n : 0,
                        ["accepted"] = tab.TryGetProperty("slots_accepted", out var a) && a.TryGetInt32(out var m) ? m : 0,
                        ["end_reason"] = tab.TryGetProperty("end_reason", out var e) && e.ValueKind == JsonValueKind.String ? ReasonOf(e.GetString(), "?") : null,
                    });
                }
                result["tabs"] = list;
            }
            var written = report.TryGetProperty("written", out var w) && w.ValueKind == JsonValueKind.Array
                ? w.EnumerateArray().Select(x => x.GetString() ?? "").ToList() : new List<string>();
            if (outcome == "scanned")
            {
                var complete = ImportModules.All(name => written.Contains("ui/game-assets/" + name));
                var published = complete && PublishImports(run);
                result["outcome"] = "scanned";
                result["imported"] = published;
                result["reason"] = !complete ? "import_files_missing" : published ? null : "import_copy_failed";
            }
            else if (outcome.StartsWith("partial:", StringComparison.Ordinal))
            {
                result["outcome"] = run.StopReason is not null || stopped.Length > 0 ? "stopped" : "partial";
                result["reason"] = run.StopReason ?? ReasonOf(outcome["partial:".Length..], "partial");
                // 2026-11-28: the cards a partial scan read are imported too (flagged complete=false; suggestions only).
                if (ImportModules.All(name => written.Contains("ui/game-assets/" + name))) { result["imported"] = PublishImports(run); }
            }
            else { result["reason"] = ReasonOf(stopped.Length > 0 ? stopped : outcome, "failed"); }
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or JsonException or InvalidOperationException)
        {
            result["outcome"] = "failed";
            result["reason"] = "summary_unreadable";
        }
        return result;
    }

    /// <summary>
    /// The scan writes the repo's ui/game-assets; the panel is served from the host's output ui folder, so the two module files
    /// (fixed names, written by this run) are copied there. Nothing else is copied and nothing is saved into the profile.
    /// </summary>
    private bool PublishImports(Run run)
    {
        try
        {
            var source = Path.GetFullPath(Path.Combine(_repoRoot, "ui", "game-assets"));
            Directory.CreateDirectory(_outputGameAssets);
            foreach (var name in ImportModules)
            {
                var from = Path.Combine(source, name);
                var info = new FileInfo(from);
                if (!info.Exists || info.Length > 8 * 1024 * 1024 || info.LastWriteTimeUtc < run.StartUtc.AddSeconds(-5)) { return false; }
                var to = Path.Combine(_outputGameAssets, name);
                if (!string.Equals(Path.GetFullPath(from), Path.GetFullPath(to), StringComparison.OrdinalIgnoreCase)) { File.Copy(from, to, overwrite: true); }
            }
            return true;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { return false; }
    }

    private static string ReasonOf(string? text, string fallback) => text is not null && ReasonCode().IsMatch(text) ? text : fallback;

    private void Log(string level, string text) =>
        Output?.Invoke("log.append", new JsonObject { ["level"] = level, ["kind"] = "card_scan", ["text"] = text, ["task"] = "CardScan" });

    public void Dispose()
    {
        var run = _run;
        if (run?.Process is { } process)
        {
            try
            {
                RequestStop("user_stop");
                if (!process.WaitForExit(_limits.EmergencyWaitMs)) { process.Kill(entireProcessTree: true); process.WaitForExit(_limits.KillWaitMs); }
            }
            catch (Exception exception) when (exception is InvalidOperationException or System.ComponentModel.Win32Exception) { }
            process.Dispose();
        }
        _run = null;
    }

    internal sealed class Run
    {
        internal Run(CardScanLaunch launch, long startMs, DateTime startUtc) { Launch = launch; StartMs = startMs; StartUtc = startUtc; }
        internal CardScanLaunch Launch { get; }
        internal long StartMs { get; }
        internal DateTime StartUtc { get; }
        internal long DeadlineMs { get; init; }
        internal Process? Process { get; set; }
        internal System.Collections.Concurrent.ConcurrentQueue<string> Stdout { get; } = new();
        internal System.Collections.Concurrent.ConcurrentQueue<string> Stderr { get; } = new();
        internal long EventsOffset { get; set; }
        internal int Ticks { get; set; }
        internal string? Tab { get; set; }
        internal string Phase { get; set; } = "nav";
        internal int Scrolls { get; set; }
        internal int Frames { get; set; }
        internal long? StopRequestedMs { get; set; }
        internal string? StopReason { get; set; }
        internal bool Killed { get; set; }
        internal bool Finalized { get; set; }
    }
}

/// <summary>
/// Pure readiness gate for 「扫描持有卡」, shared by the page's button state (status.update card_scan.blocker) and the host's
/// own refusal in cards.scan.start. The first failing condition wins; null = nothing blocks a start.
/// </summary>
internal static class UiCardScanGate
{
    /// <param name="host">UiStatus() fields (pipeline_input_enabled, connected, host_guard_reason, click counters).</param>
    /// <param name="policy">UiPolicySummary (card_scan_ready / card_scan_reason).</param>
    /// <param name="engineActive">A UI read-only / replay run is active.</param>
    /// <param name="recentExternalInput">Clicks reached the host within the last seconds without this host launching them.</param>
    internal static string? Blocker(JsonObject host, JsonObject policy, bool engineActive, bool recentExternalInput)
    {
        if (host["pipeline_input_enabled"]?.GetValue<bool>() != true) { return "pipeline_input_disabled"; }
        if (policy["card_scan_ready"] is not JsonValue ready || !ready.TryGetValue<bool>(out var ok) || !ok)
        { return policy["card_scan_reason"] is JsonValue reason && reason.TryGetValue<string>(out var text) ? Sanitize(text) : "card_scan_not_ready"; }
        if (host["connected"]?.GetValue<bool>() != true) { return "host_not_connected"; }
        if (host["host_guard_reason"] is not null) { return "host_guard_active"; }
        if (engineActive) { return "engine_active"; }
        // 2026-10-28: no click caps, no input-budget check.
        if (recentExternalInput) { return "other_input_activity"; }
        return null;
    }

    private static string Sanitize(string text) => text.Length is > 0 and <= 120 && text.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or ':' or ',' or '-') ? text : "card_scan_not_ready";
}
