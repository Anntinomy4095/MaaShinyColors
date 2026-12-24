using System.Diagnostics;
using System.Globalization;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
using System.Text;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>Public card-data updater. It has no game/input dependency and accepts no page-supplied command or paths.</summary>
internal sealed class UiCardLibrary : IDisposable
{
    /// <summary>2026-12-15 (user): no fixed 90-minute kill. The updater prints a progress line for every card (and for
    /// every source backoff); this long without any output means it is stuck, so it is stopped and can be resumed.</summary>
    internal static readonly TimeSpan DefaultStallTimeout = TimeSpan.FromMinutes(5);
    /// <summary>A pause lets the current request finish; an updater that has not exited by then is stopped (the per-card
    /// files are on disk and the next run continues from them).</summary>
    internal static readonly TimeSpan DefaultPauseGrace = TimeSpan.FromSeconds(60);
    internal const string StopFileName = "pause.request";
    /// <summary>2026-10-31 (user): reading the card library (panel start, 推荐编队, 扫描持有卡) refreshes it first, at most
    /// once per interval; a failed or offline attempt also waits. The manual 「更新卡资料」 stays as it is.</summary>
    internal static readonly TimeSpan AutoInterval = TimeSpan.FromHours(12);
    private const int MaxOutputChars = 16 * 1024 * 1024;
    private readonly string _repoRoot;
    private readonly string _outputGameAssets;
    private readonly Func<ProcessStartInfo>? _command;
    private readonly object _gate = new();
    /// <summary>Raised on the caller's or a pool thread. A listener that touches a window marshals itself.</summary>
    internal event Action? Changed;
    private Process? _process;
    private SafeFileHandle? _workerJob;
    private Task? _pending;
    private bool _disposed;
    private bool _stopRequested;
    private bool _pauseRequested;
    private readonly TimeSpan _stallTimeout;
    private readonly TimeSpan _pauseGrace;
    private long _outputCount;   // lines the updater wrote; the stall watchdog compares it between polls
    private bool _iconsReady;
    private bool _ownedKnown;
    private bool _ownedReady;
    private int _ownedDone;
    private int _ownedTotal;
    private int _restDone;
    private int _restTotal;
    private int _etaSeconds;
    private int _retryIn;
    private string? _retryKind;   // "busy" (the source asked to wait) or "network"
    /// <summary>2026-12-24: what the updater is doing inside a phase, so a slow check is never a bare 「检查更新…」.</summary>
    private string? _step;
    private int _verifyDone;
    private int _verifyTotal;
    private int _attempt;
    private int _attempts;
    private string _state = "idle";
    private string? _phase;
    private string? _error;
    private string? _errorDetail;
    private int _updatedCards;
    private int _totalCards;
    private int _catalogDone;
    private int _catalogTotal;
    private int _itemsDone;
    private int _itemsTotal;
    private int _updatedIcons;
    private int _totalIcons;
    private int _finishedSeq;
    private JsonObject? _last;
    /// <summary>2026-12-24 (user): counts of what the next update has to do, from the updater's library index.</summary>
    private JsonObject? _todo;
    private DateTimeOffset? _lastChecked;
    private DateTimeOffset? _lastAuto;
    private bool _auto;

    internal UiCardLibrary(string repoRoot, Func<ProcessStartInfo>? command = null, string? outputGameAssets = null,
        TimeSpan? stallTimeout = null, TimeSpan? pauseGrace = null)
    {
        _repoRoot = Path.GetFullPath(repoRoot);
        _stallTimeout = stallTimeout ?? DefaultStallTimeout;
        _pauseGrace = pauseGrace ?? DefaultPauseGrace;
        _outputGameAssets = Path.GetFullPath(outputGameAssets ?? Path.Combine(UiPaths.OutputUiFolder(), "game-assets"));
        _command = command;
        try
        {
            var path = Path.Combine(_repoRoot, "dev_assets", "private", "shinycolorsdb", "last-update.json");
            if (File.Exists(path) && JsonNode.Parse(File.ReadAllText(path)) is JsonObject report && ValidReport(report))
            {
                _last = Summary(report);
                _lastChecked = DateTimeOffset.TryParse(Text(report["checked_at"]), CultureInfo.InvariantCulture,
                    DateTimeStyles.AssumeUniversal, out var at) ? at : new DateTimeOffset(File.GetLastWriteTimeUtc(path));
            }
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or System.Text.Json.JsonException) { }
        _todo = ReadTodo();
        // 2026-11-23: icons unpacked into the install folder (the private resource pack) or left by an earlier update
        // reach the served UI copy once, at start, instead of waiting for the next card-library update.
        if (!AssetsMissing && !PublishedManifestMatches()) { PublishAssets(); }
    }

    private JsonObject? ReadTodo()
    {
        try
        {
            using var index = System.Text.Json.JsonDocument.Parse(File.ReadAllBytes(
                Path.Combine(_repoRoot, "dev_assets", "private", "shinycolorsdb", "library-index.json")));
            if (index.RootElement.ValueKind != System.Text.Json.JsonValueKind.Object
                || !index.RootElement.TryGetProperty("todo", out var todo) || todo.ValueKind != System.Text.Json.JsonValueKind.Object) { return null; }
            var counts = new JsonObject();
            foreach (var kind in new[] { "new", "changed", "details", "icons" })
            {
                counts[kind] = todo.TryGetProperty(kind, out var ids) && ids.ValueKind == System.Text.Json.JsonValueKind.Array
                    ? ids.GetArrayLength() : 0;
            }
            return counts;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or System.Text.Json.JsonException) { return null; }
    }

    /// <summary>A failing listener is logged and never reaches the updater, its progress reader or the other listeners.</summary>
    private void NotifyChanged()
    {
        foreach (var listener in Changed?.GetInvocationList() ?? [])
        {
            try { ((Action)listener)(); }
            catch (Exception exception) { UiHostErrorLog.Write(_repoRoot, "card_library.changed", exception); }
        }
    }

    /// <summary>The start-up check rewrote the index.</summary>
    internal void ReloadTodo()
    {
        var todo = ReadTodo();
        lock (_gate) { _todo = todo; }
        NotifyChanged();
    }

    /// <summary>The fixed file the updater polls between requests; created only by <see cref="RequestPause"/>.</summary>
    internal string StopFile => Path.Combine(_repoRoot, "dev_assets", "private", "shinycolorsdb", StopFileName);

    internal ProcessStartInfo DefaultCommand()
    {
        var python = Path.Combine(_repoRoot, ".venv", "Scripts", "python.exe");
        if (!File.Exists(python)) { throw new InvalidOperationException("python_env_missing"); }
        var info = UiEngineSupervisor.NewStartInfo(_repoRoot, python);
        info.RedirectStandardInput = false;
        foreach (var argument in new[] { "-X", "utf8", "tools/update_card_library.py", "--fetch", "--all", "--with-icons", "--progress-json" })
        { info.ArgumentList.Add(argument); }
        return info;
    }

    /// <summary>Null means accepted. Starts only the fixed local updater; completion is observed in Status.</summary>
    internal string? Start()
    {
        string? refusal = null;
        var notify = false;
        lock (_gate)
        {
            if (_disposed) { return "disposed"; }
            if (_process is not null) { return "already_running"; }
            _phase = "catalog"; _updatedCards = 0; _totalCards = 0; _updatedIcons = 0; _totalIcons = 0;
            _error = null; _errorDetail = null; _stopRequested = false; _pauseRequested = false; _auto = false;
            _iconsReady = false; _ownedKnown = false; _ownedReady = false; _ownedDone = 0; _ownedTotal = 0;
            _catalogDone = 0; _catalogTotal = 0; _itemsDone = 0; _itemsTotal = 0;
            _restDone = 0; _restTotal = 0; _etaSeconds = 0; _retryIn = 0;
            _retryKind = null; _step = null; _verifyDone = 0; _verifyTotal = 0; _attempt = 0; _attempts = 0;
            try { File.Delete(StopFile); }   // a pause request belongs to one run only
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { }
            ProcessStartInfo info;
            try { info = (_command ?? DefaultCommand)(); }
            catch (Exception exception) when (exception is InvalidOperationException or IOException or UnauthorizedAccessException)
            { Finish("failed", "python_env_missing"); refusal = "python_env_missing"; notify = true; info = null!; }
            if (refusal is null)
            {
                var process = new Process { StartInfo = info };
                try
                {
                    if (!process.Start()) { throw new InvalidOperationException("not started"); }
                    _workerJob = TrackWorker(process);
                    _process = process; _state = "running"; notify = true;
                    _pending = Task.Run(() => Supervise(process));
                }
                catch (Exception exception) when (exception is InvalidOperationException or System.ComponentModel.Win32Exception or IOException)
                {
                    process.Dispose(); Finish("failed", "start_failed"); refusal = "start_failed"; notify = true;
                }
            }
        }
        if (notify) { NotifyChanged(); }
        return refusal;
    }

    internal bool Running { get { lock (_gate) { return _process is not null; } } }

    /// <summary>2026-11-22 (new install): the local card icons that the owned-card scan and the 资源 page need. A fresh
    /// folder, or one whose dev_assets were copied from another PC (last-update.json says "checked"), has none.</summary>
    internal bool AssetsMissing => !File.Exists(Path.Combine(_repoRoot, "ui", "game-assets", "manifest.json"));

    private bool PublishedManifestMatches()
    {
        try
        {
            var published = Path.Combine(_outputGameAssets, "manifest.json");
            return File.Exists(published) && File.Exists(Path.Combine(_outputGameAssets, "manifest.js"))
                && File.ReadAllBytes(published).AsSpan().SequenceEqual(
                    File.ReadAllBytes(Path.Combine(_repoRoot, "ui", "game-assets", "manifest.json")));
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { return false; }
    }

    private bool HasCardImage(string? id) => id is { Length: 10 } && id.All(char.IsAsciiDigit)
        && File.Exists(Path.Combine(_repoRoot, "ui", "game-assets", "cards", id + ".png"));

    // A scan reads the local thumbnails. The last online catalogue check can be much older than an installed pack.
    internal bool HasScanImages()
    {
        try
        {
            var path = Path.Combine(_repoRoot, "ui", "game-assets", "manifest.json");
            if (JsonNode.Parse(File.ReadAllText(path)) is not JsonObject manifest) { return false; }
            foreach (var key in new[] { "cards", "p_cards" })
            {
                if (manifest[key] is not JsonArray { Count: > 0 } rows) { return false; }
                foreach (var row in rows)
                {
                    if (row is not JsonObject card || !HasCardImage(Text(card["id"]))) { return false; }
                }
            }
            return true;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or System.Text.Json.JsonException)
        { return false; }
    }

    internal bool DetailsPending { get { lock (_gate) { return Number(_last?["remaining_cards"]) > 0; } } }

    /// <summary>2026-11-23: the updater fetches images first; once it moves on to the card details the icons are
    /// published and an owned-card scan may start beside the (slow, network-only) details download.</summary>
    internal bool IconsReady
    {
        get
        {
            if (AssetsMissing) { return false; }
            lock (_gate) { return _process is null || _iconsReady || _phase is "owned" or "rest" or "cards"; }
        }
    }

    /// <summary>Null = an automatic refresh started; "fresh" = checked or tried within <see cref="AutoInterval"/>;
    /// otherwise <see cref="Start"/>'s refusal (e.g. "already_running").</summary>
    internal string? StartIfStale(DateTimeOffset now)
    {
        lock (_gate)
        {
            if (_disposed) { return "disposed"; }
            if (_process is not null) { return "already_running"; }
            // missing icons are never "fresh": a stopped or copied-over check must not leave the scan without them
            if (!AssetsMissing && (Recent(_lastChecked, now) || Recent(_lastAuto, now))) { return "fresh"; }
            _lastAuto = now;
        }
        var refusal = Start();
        if (refusal is null) { lock (_gate) { _auto = true; } }
        return refusal;
    }

    /// <summary>Stops only an automatic refresh (a run or scan is starting) and lets the next read try again.</summary>
    internal bool StopAuto()
    {
        lock (_gate)
        {
            if (!_auto || _process is null) { return false; }
            _lastAuto = null;
        }
        return RequestStop();
    }

    private static bool Recent(DateTimeOffset? at, DateTimeOffset now) => at is DateTimeOffset t && t <= now && now - t < AutoInterval;

    internal bool RequestStop()
    {
        lock (_gate)
        {
            if (_process is null || _stopRequested) { return false; }
            _stopRequested = true;
            Kill(_process);
            return true;
        }
    }

    /// <summary>2026-12-15 (user): pause = stop after the current request and keep everything fetched; resume is a
    /// normal start that continues from the saved cards. False when nothing runs or a stop/pause is already pending.</summary>
    internal bool RequestPause()
    {
        Process process;
        lock (_gate)
        {
            if (_process is null || _stopRequested || _pauseRequested) { return false; }
            process = _process;
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(StopFile)!);
                File.WriteAllText(StopFile, "pause");
            }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
            { _pauseRequested = true; Kill(process); return true; }   // per-card files are on disk; the next run resumes
            _pauseRequested = true;
        }
        _ = Task.Delay(_pauseGrace).ContinueWith(_ =>
        {
            lock (_gate) { if (ReferenceEquals(_process, process)) { Kill(process); } }
        }, TaskScheduler.Default);
        NotifyChanged();
        return true;
    }

    // The Windows venv launcher can exit with its direct child while a grandchild is
    // still running. Keep an unnamed job for this update only. Some enclosing jobs
    // refuse nested assignment, in which case keep the existing process-tree fallback.
    [DllImport("kernel32.dll", EntryPoint = "CreateJobObjectW")]
    private static extern SafeFileHandle CreateJobObject(nint attributes, nint name);

    [DllImport("kernel32.dll")]
    private static extern bool AssignProcessToJobObject(SafeFileHandle job, SafeProcessHandle process);

    [DllImport("kernel32.dll")]
    private static extern bool TerminateJobObject(SafeFileHandle job, uint exitCode);

    private static SafeFileHandle? TrackWorker(Process process)
    {
        var job = CreateJobObject(0, 0);
        if (!job.IsInvalid && AssignProcessToJobObject(job, process.SafeHandle)) { return job; }
        job.Dispose();
        return null;
    }

    private void Kill(Process process)
    {
        lock (_gate)
        {
            if (ReferenceEquals(process, _process) && _workerJob is not null)
            { TerminateJobObject(_workerJob, 1); }
        }
        try { if (!process.HasExited) { process.Kill(entireProcessTree: true); } }
        // AggregateException: part of the process tree could not be ended
        catch (Exception exception) when (exception is InvalidOperationException or System.ComponentModel.Win32Exception
            or AggregateException or NotSupportedException) { }
    }

    /// <summary>Whatever ends the supervision, the run ends too: a leftover _process would show 「检查更新…」 and answer
    /// every new start with already_running until the window is closed.</summary>
    private async Task Supervise(Process process)
    {
        try { await SuperviseRun(process); }
        catch (Exception exception) { UiHostErrorLog.Write(_repoRoot, "card_library.supervise", exception); }
        finally
        {
            bool abandoned;
            lock (_gate)
            {
                abandoned = ReferenceEquals(_process, process);
                if (abandoned)
                {
                    try { Kill(process); }   // no fault here may skip Finish
                    catch (Exception exception) { UiHostErrorLog.Write(_repoRoot, "card_library.kill", exception); }
                    if (_stopRequested) { Finish("stopped", null); }
                    else if (_pauseRequested) { Finish("paused", null); }
                    else { Finish("failed", "process_failed"); }
                }
                process.Dispose();
            }
            if (abandoned) { NotifyChanged(); }
        }
    }

    private async Task SuperviseRun(Process process)
    {
        var stdout = DrainOutput(process.StandardOutput);
        var stderr = DrainProgress(process.StandardError);
        string? failure = null;
        string output = "";
        string? stderrTail = null;
        try
        {
            // stall watchdog instead of a fixed run time: a slow but progressing download is never cut off
            // It counts polls, not clock time: after sleep or a clock change the updater gets its full time again.
            var poll = TimeSpan.FromMilliseconds(Math.Clamp(_stallTimeout.TotalMilliseconds / 4, 20, 15_000));
            var quiet = TimeSpan.Zero;
            var seen = Interlocked.Read(ref _outputCount);
            while (!process.HasExited)
            {
                try { await process.WaitForExitAsync().WaitAsync(poll); }
                catch (TimeoutException)
                {
                    var count = Interlocked.Read(ref _outputCount);
                    quiet = count == seen ? quiet + poll : TimeSpan.Zero;
                    seen = count;
                    if (quiet > _stallTimeout) { failure = "stalled"; Kill(process); break; }
                }
            }
            if (!process.HasExited) { await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(5)); }
            await Task.WhenAll((Task)stdout, stderr).WaitAsync(TimeSpan.FromSeconds(5));
            output = await stdout;
            stderrTail = await stderr;
            if (failure is null && process.ExitCode != 0) { failure = "exit_" + process.ExitCode; }
        }
        catch (Exception exception) when (exception is IOException or InvalidOperationException or TimeoutException)
        { failure ??= "process_failed"; Kill(process); }

        JsonObject? report = null;
        try { report = JsonNode.Parse(output) as JsonObject; }
        catch (System.Text.Json.JsonException) { }
        if (report is not null && !ValidReport(report)) { report = null; }
        // 2026-12-24: copying up to 1,500 images under _gate blocked Status() (the UI thread) until it ended.
        var hardFailure = failure is not null && !(failure.StartsWith("exit_", StringComparison.Ordinal) && report is not null
            && Text(report["status"]) == "stopped" && (CardsComplete(report) || Number(report["updated_cards"]) > 0));
        bool publish;
        lock (_gate)
        {
            publish = !_stopRequested && (_pauseRequested || Text(report?["status"]) == "paused" || failure == "stalled"
                || Text(report?["error_kind"]) == "network" || (report is not null && !hardFailure));
            if (publish) { _step = "publish"; _retryIn = 0; _attempt = 0; }
        }
        var imagesCurrent = PublishedManifestMatches();
        if (publish) { NotifyChanged(); }
        var published = publish && PublishAssets();
        var todo = ReadTodo();

        lock (_gate)
        {
            _todo = todo;
            if (report is not null && !_stopRequested) { _lastChecked = DateTimeOffset.UtcNow; }
            var detail = Text(report?["error"]) ?? Text(report?["icons"]?["stopped"]) ?? stderrTail;
            if (!string.IsNullOrWhiteSpace(detail) && detail.Length > 200) { detail = detail[..200]; }
            if (_stopRequested)
            {
                if (report is not null) { _last = Summary(report); }
                Finish("stopped", null);
            }
            else if ((_pauseRequested && Text(report?["status"]) is not ("updated" or "unchanged")) || Text(report?["status"]) == "paused")
            {
                // paused after the current request (or stopped at the end of the grace): cards so far stay enabled
                if (report is not null) { _last = Summary(report); }
                Finish("paused", null);
            }
            else if (failure == "stalled") { Finish("failed", "stalled"); }
            else if (report is not null && Text(report["error_kind"]) == "network")
            {
                _last = Summary(report);
                Finish("failed", "network", string.IsNullOrWhiteSpace(detail) ? null : detail);
            }
            else if (hardFailure)
            { Finish("failed", failure, string.IsNullOrWhiteSpace(detail) ? null : detail); }
            else if (report is null) { Finish("failed", "invalid_report", string.IsNullOrWhiteSpace(detail) ? null : detail); }
            else
            {
                _last = Summary(report);
                _updatedCards = Number(report["updated_cards"]);
                _totalCards = Number(report["catalog_cards"]);
                var stopped = Text(report["status"]) == "stopped";
                var partial = stopped || !CardsComplete(report) || Boolean(report["complete"]) == false
                    || Number(report["remaining_cards"]) > 0 || Count(report["icons"]?["failed"]) > 0
                    || IsStopped(report["icons"]?["stopped"]);
                _last["images_reused"] = Boolean(report["icons"]?["reused"]) == true && imagesCurrent;
                var partialResult = partial || !published;
                // Older updaters use status=stopped even when only optional icons failed.
                var usableResult = CardsComplete(report) || Number(report["updated_cards"]) > 0;
                Finish(stopped && !usableResult ? "stopped" : partialResult ? "partial" : "done",
                    published ? null : "publish_failed",
                    partialResult && !string.IsNullOrWhiteSpace(detail) ? detail : null);
            }
        }
        NotifyChanged();
    }

    private static async Task<string> DrainOutput(StreamReader reader)
    {
        var output = new StringBuilder();
        var buffer = new char[4096];
        int count;
        var overflow = false;
        while ((count = await reader.ReadAsync(buffer.AsMemory())) != 0)
        {
            if (output.Length + count <= MaxOutputChars) { output.Append(buffer, 0, count); }
            else { overflow = true; }
        }
        return overflow ? "" : output.ToString();
    }

    private async Task<string?> DrainProgress(StreamReader reader)
    {
        string? line;
        string? lastText = null;
        while ((line = await reader.ReadLineAsync()) is not null)
        {
            Interlocked.Increment(ref _outputCount);
            JsonObject? progress = null;
            // Count reads the keys now: a repeated key throws ArgumentException, which must not end this reader (the
            // updater would then block on a full pipe until the stall timeout).
            try { progress = JsonNode.Parse(line) as JsonObject; _ = progress?.Count; }
            catch (Exception exception) when (exception is System.Text.Json.JsonException or ArgumentException) { progress = null; }
            if (progress is null || Text(progress["event"]) != "card_library_progress")
            {
                if (!string.IsNullOrWhiteSpace(line)) { lastText = line.Trim(); }
                continue;
            }
            var phase = Text(progress["phase"]);
            if (phase is not ("catalog" or "cards" or "icons" or "owned" or "rest" or "items")) { continue; }
            lock (_gate)
            {
                _phase = phase;
                _step = Text(progress["step"]) is "connect" or "directory" or "verify" or "prepare" or "icons" or "build"
                    or "details" or "items" ? Text(progress["step"]) : null;
                if (progress["verify_done"] is not null) { _verifyDone = Number(progress["verify_done"]); }
                if (progress["verify_total"] is not null) { _verifyTotal = Number(progress["verify_total"]); }
                _attempt = Number(progress["attempt"]);
                _attempts = Number(progress["attempts"]);
                _retryKind = Text(progress["retry_kind"]) is "network" ? "network" : null;
                if (progress["catalog_done"] is not null) { _catalogDone = Number(progress["catalog_done"]); }
                if (progress["catalog_total"] is not null) { _catalogTotal = Number(progress["catalog_total"]); }
                if (progress["items_done"] is not null) { _itemsDone = Number(progress["items_done"]); }
                if (progress["items_total"] is not null) { _itemsTotal = Number(progress["items_total"]); }
                if (progress["updated_cards"] is not null) { _updatedCards = Number(progress["updated_cards"]); }
                if (progress["total_cards"] is not null) { _totalCards = Number(progress["total_cards"]); }
                if (progress["updated_icons"] is not null) { _updatedIcons = Number(progress["updated_icons"]); }
                if (progress["total_icons"] is not null) { _totalIcons = Number(progress["total_icons"]); }
                if (Boolean(progress["icons_ready"]) is bool iconsReady) { _iconsReady = iconsReady; }
                if (Boolean(progress["owned_known"]) is bool ownedKnown) { _ownedKnown = ownedKnown; }
                if (Boolean(progress["owned_ready"]) is bool ownedReady) { _ownedReady = ownedReady; }
                if (progress["owned_done"] is not null) { _ownedDone = Number(progress["owned_done"]); }
                if (progress["owned_total"] is not null) { _ownedTotal = Number(progress["owned_total"]); }
                if (progress["rest_done"] is not null) { _restDone = Number(progress["rest_done"]); }
                if (progress["rest_total"] is not null) { _restTotal = Number(progress["rest_total"]); }
                if (progress["eta_s"] is not null) { _etaSeconds = Number(progress["eta_s"]); }
                _retryIn = Number(progress["retry_in"]);
            }
            NotifyChanged();
        }
        return lastText;
    }

    /// <summary>Publish only public generated data. Never overwrite owned/book/team/personal modules. Images whose size
    /// and write time already match the served copy are not copied again (a copy keeps the source's write time).</summary>
    private bool PublishAssets()
    {
        try
        {
            var source = Path.GetFullPath(Path.Combine(_repoRoot, "ui", "game-assets"));
            foreach (var name in new[] { "manifest.json", "manifest.js" })
            { if (!File.Exists(Path.Combine(source, name))) { return false; } }
            if (string.Equals(source.TrimEnd(Path.DirectorySeparatorChar), _outputGameAssets.TrimEnd(Path.DirectorySeparatorChar), StringComparison.OrdinalIgnoreCase))
            { return true; }
            Directory.CreateDirectory(_outputGameAssets);
            foreach (var name in new[] { "cards", "items", "icons" })
            {
                var folder = Path.Combine(source, name);
                if (Directory.Exists(folder)) { CopyPublicFolder(folder, Path.Combine(_outputGameAssets, name)); }
            }
            // Last, and manifest.json at the very end: PublishedManifestMatches() repairs a copy that was interrupted before it.
            foreach (var name in new[] { "manifest.js", "manifest.json" })
            {
                var target = Path.Combine(_outputGameAssets, name);
                File.Copy(Path.Combine(source, name), target + ".part", overwrite: true);
                File.Move(target + ".part", target, overwrite: true);
            }
            return true;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { return false; }
    }

    private static void CopyPublicFolder(string source, string target)
    {
        if ((File.GetAttributes(source) & FileAttributes.ReparsePoint) != 0) { throw new IOException("linked_asset_folder"); }
        Directory.CreateDirectory(target);
        // Directory enumeration returns file metadata on Windows. Still restore missing served images.
        var existing = new DirectoryInfo(target).EnumerateFiles().ToDictionary(file => file.Name, StringComparer.OrdinalIgnoreCase);
        foreach (var file in new DirectoryInfo(source).EnumerateFiles())
        {
            if ((file.Attributes & FileAttributes.ReparsePoint) != 0) { throw new IOException("linked_asset_file"); }
            if (existing.TryGetValue(file.Name, out var copy)
                && copy.Length == file.Length && copy.LastWriteTimeUtc == file.LastWriteTimeUtc) { continue; }
            file.CopyTo(Path.Combine(target, file.Name), overwrite: true);
        }
        foreach (var path in Directory.EnumerateDirectories(source))
        { CopyPublicFolder(path, Path.Combine(target, Path.GetFileName(path))); }
    }

    private void Finish(string state, string? error, string? errorDetail = null)
    {
        _workerJob?.Dispose();
        _workerJob = null;
        _process = null; _state = state; _error = error; _errorDetail = errorDetail; _phase = null; _step = null; _finishedSeq++;
    }

    private static string? Text(JsonNode? value) => value is JsonValue scalar && scalar.TryGetValue<string>(out var text) ? text : null;
    private static bool? Boolean(JsonNode? value) => value is JsonValue scalar && scalar.TryGetValue<bool>(out var flag) ? flag : null;
    private static bool IsStopped(JsonNode? value) => Boolean(value) == true || !string.IsNullOrWhiteSpace(Text(value));
    private static int Number(JsonNode? value) => value is JsonValue scalar && scalar.TryGetValue<int>(out var count) ? Math.Max(0, count) : 0;
    private static int Count(JsonNode? value) => value is JsonArray array ? array.Count : 0;
    private static bool ValidReport(JsonObject report)
    {
        if (Text(report["status"]) is not ("updated" or "unchanged" or "stopped" or "paused")) { return false; }
        if (report["icons"] is not null && report["icons"] is not JsonObject) { return false; }
        if (report["icons"]?["failed"] is not null && report["icons"]?["failed"] is not JsonArray) { return false; }
        foreach (var field in new[] { "added", "changed" })
        { if (report[field] is not null && report[field] is not JsonArray) { return false; } }
        foreach (var field in new[] { "complete", "cards_complete" })
        { if (report[field] is not null && Boolean(report[field]) is null) { return false; } }
        return true;
    }
    private static bool CardsComplete(JsonObject report) => Boolean(report["cards_complete"])
        ?? (Text(report["status"]) is "updated" or "unchanged" && Number(report["remaining_cards"]) == 0);

    private static int LocalCards(JsonObject report)
    {
        if (report["local_cards"] is not null) { return Number(report["local_cards"]); }
        var added = report["added"] as JsonArray;
        var enabledAdded = 0;
        if (added is not null)
        {
            // Older successful reports retained the original pending plan even after remaining_cards reached zero.
            if (CardsComplete(report) && Number(report["remaining_cards"]) == 0) { enabledAdded = added.Count; }
            else if (report["pending"] is JsonArray pending)
            {
                var pendingIds = pending.Select(Text).Where(id => id is not null).ToHashSet(StringComparer.Ordinal);
                enabledAdded = added.Count(id => Text(id) is string cardId && !pendingIds.Contains(cardId));
            }
            else
            {
                // The updater enables added ids before changed ids. Never count changed cards as new cards.
                var enabled = report["updated_cards"] is not null ? Number(report["updated_cards"])
                    : Math.Max(0, added.Count + Count(report["changed"]) - Number(report["remaining_cards"]));
                enabledAdded = Math.Min(added.Count, enabled);
            }
        }
        return Number(report["previous_cards"]) + enabledAdded;
    }

    private JsonObject Summary(JsonObject report) => new()
    {
        ["checked_at"] = Text(report["checked_at"]), ["status"] = Text(report["status"]),
        ["cards_complete"] = CardsComplete(report), ["local_cards"] = LocalCards(report),
        ["failed_phase"] = Text(report["failed_phase"]),
        ["catalog_check"] = Text(report["catalog_check"]),
        ["images_reused"] = Boolean(report["icons"]?["reused"]) == true,
        ["catalog_cards"] = Number(report["catalog_cards"]), ["added_cards"] = Count(report["added"]),
        ["changed_cards"] = Count(report["changed"]), ["updated_cards"] = Number(report["updated_cards"]),
        ["remaining_cards"] = Number(report["remaining_cards"]),
        ["skipped_cards"] = Count(report["skipped"]),   // the source had no usable details for them this time
        ["icons_failed"] = report["icons"]?["failed"] is JsonArray failed
            ? failed.Count(item => item is not JsonObject card || !HasCardImage(Text(card["card_id"]))) : 0,
        ["items_failed"] = Number(report["icons"]?["items_failed"]),
        ["icons_stopped"] = IsStopped(report["icons"]?["stopped"]) && Text(report["icons"]?["stopped"]) != "paused",
        // 2026-12-15: readiness by step, the catalogue date and a resumable flag for 「继续」
        ["icons_present"] = Number(report["icons"]?["present"]) + Number(report["icons"]?["downloaded"]),
        ["icons_total"] = Number(report["icons"]?["cards"]),
        ["icons_missing_upstream"] = Count(report["icons"]?["missing_upstream"]),
        ["owned_known"] = Boolean(report["owned_known"]) == true, ["owned_ready"] = Boolean(report["owned_ready"]) == true,
        ["owned_total"] = Number(report["owned_total"]), ["latest_release"] = Text(report["latest_release"]),
        ["resumable"] = Boolean(report["resumable"]) == true, ["error_kind"] = Text(report["error_kind"]),
    };

    internal JsonObject Status()
    {
        lock (_gate)
        {
            return new JsonObject
            {
                ["supported"] = true, ["state"] = _state, ["phase"] = _phase, ["auto"] = _auto,
                ["updated_cards"] = _updatedCards, ["total_cards"] = _totalCards,
                ["catalog_done"] = _catalogDone, ["catalog_total"] = _catalogTotal,
                ["items_done"] = _itemsDone, ["items_total"] = _itemsTotal,
                ["updated_icons"] = _updatedIcons, ["total_icons"] = _totalIcons,
                ["icons_ready"] = _process is not null ? _iconsReady : !AssetsMissing,
                ["owned_known"] = _ownedKnown, ["owned_ready"] = _ownedReady,
                ["owned_done"] = _ownedDone, ["owned_total"] = _ownedTotal,
                ["rest_done"] = _restDone, ["rest_total"] = _restTotal,
                ["eta_s"] = _etaSeconds, ["retry_in"] = _retryIn, ["retry_kind"] = _retryKind,
                ["step"] = _step, ["verify_done"] = _verifyDone, ["verify_total"] = _verifyTotal,
                ["attempt"] = _attempt, ["attempts"] = _attempts, ["pausing"] = _pauseRequested && _process is not null,
                ["resumable"] = _state is "paused" || (_state is "failed" && _error is "network" or "stalled")
                    || (_state is not "running" && Boolean(_last?["resumable"]) == true && Boolean(_last?["cards_complete"]) != true),
                ["finished_seq"] = _finishedSeq,
                ["error"] = _error, ["error_detail"] = _errorDetail, ["last"] = _last?.DeepClone(), ["todo"] = _todo?.DeepClone(),
            };
        }
    }

    public void Dispose()
    {
        Task? pending;
        lock (_gate)
        {
            if (_disposed) { return; }
            _disposed = true;
            if (_process is not null) { _stopRequested = true; Kill(_process); }
            pending = _pending;
        }
        try { pending?.Wait(TimeSpan.FromSeconds(6)); }
        catch (AggregateException) { }
    }
}
