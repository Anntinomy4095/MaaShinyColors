using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>
/// 「重新生成推荐」 (U05, 2026-10-12): runs the offline recommender <c>.venv python tools/auto_team_propose.py --owned
/// &lt;profile&gt; --p-card &lt;P|auto&gt; --primary &lt;stat|auto&gt; --use-recognised-levels</c>, which rewrites the local
/// <c>ui/game-assets/team-proposal.js</c> for the selected P card (or, with auto, the best owned P card). Local files only: no game frame, no input, no network,
/// never a run authorisation. One request at a time, bounded by a timeout; state is polled into status.update.
/// 推荐进度条: with <c>--progress</c> the recommender prints <c>{"progress": [done, total]}</c> lines (one
/// step per compared P card plus 练级提示); the latest one is shown as <c>progress</c> while running.
/// 推荐引擎: v2 is the default; passes <c>--engine old</c> only when the request names
/// <c>engine: "old"</c> or the profile's hidden setting <c>prefs.team_engine</c> is "old". 锁定 / 排除 (<c>--lock</c> /
/// <c>--exclude</c>) also use v2; a refused lock ends the request with its code (e.g. <c>lock_same_idol</c>) as the error.
/// 常驻进程: v2 requests go to one long-lived <c>tools/team_propose_worker.py</c> (stdin/stdout JSON lines)
/// that keeps the prepared card index in memory; it is started on the first v2 request. If it cannot start, dies, reports
/// its code changed or answers malformed lines, that request runs as the one-shot CLI and the next v2 request starts a
/// new worker. The worker ends on stdin EOF (host exit).
/// </summary>
internal sealed partial class UiTeamPropose : IDisposable
{
    internal const int TimeoutMs = 300_000;   // 推荐编队 compares up to 8 P cards (~12 s each, 2026-10-14)
    internal const int MaxCardIds = 12;
    private const int WorkerStale = 75;
    private const int ConstraintRefused = 3;
    private readonly string _repoRoot;
    private readonly Func<string> _profilePath;
    private readonly Func<string, string, ProcessStartInfo>? _command;
    private readonly Func<ProcessStartInfo>? _workerCommand;
    private readonly object _gate = new();
    private Process? _process;
    private long _startedMs;
    private string _state = "idle";
    private string? _error;
    private string? _pCard;
    private string? _finishedAt;
    private int _generation;
    private int[]? _progress;
    private string? _progressStage;
    private string? _lineError;             // {"error": code} from the running request
    private string? _via;                   // "worker" / "cli"
    private readonly string _outputGameAssets;
    // worker state (guarded by _gate)
    private Process? _worker;
    private int _workerRequest;              // id of the request in flight (0 = none)
    private int _workerNextId;
    private int? _workerExit;                // exit code reported by worker_done for _workerRequest
    private bool _workerFailed;              // the worker died or misbehaved during _workerRequest
    private List<string>? _requestArgs;      // arguments of the request in flight (for the CLI fallback)
    // 预计算: background tools/team_precompute.py after the profile, card library or recognised levels change
    private Process? _precompute;
    private string? _precomputeInputs;
    private long? _precomputeCheckedMs;
    private JsonObject? _cacheStatus;
    internal const int PrecomputeCheckMs = 5_000;
    private bool? _optimal;
    private bool _mainV2;
    private bool _workerWarmAttempted;
    private const long OutputDrainMs = 2_000;
    private bool _outputClosed;      // stdout of the one-shot process reached its end
    private long? _exitSeenMs;

    internal UiTeamPropose(string repoRoot, Func<string> profilePath, Func<string, string, ProcessStartInfo>? command = null,
        string? outputGameAssets = null, Func<ProcessStartInfo>? workerCommand = null)
    {
        _repoRoot = repoRoot;
        _outputGameAssets = Path.GetFullPath(outputGameAssets ?? Path.Combine(UiPaths.OutputUiFolder(), "game-assets"));
        _profilePath = profilePath;
        _command = command;
        _workerCommand = workerCommand;
    }

    [GeneratedRegex(@"^1\d{9}$")]
    private static partial Regex PCardId();

    [GeneratedRegex(@"^[12]\d{9}$")]
    private static partial Regex CardId();

    [GeneratedRegex(@"^\{""progress"": \[(\d{1,3}), (\d{1,3})\](?:, ""stage"": ""(1\d{9}|hints)"")?\}$")]
    private static partial Regex ProgressLine();

    [GeneratedRegex(@"^\{""error"": ""([a-z_]{3,40})""")]
    private static partial Regex ErrorLine();

    /// <summary>[done, total] from one recommender stdout line, or null (anything else, or done &gt; total).</summary>
    internal static int[]? ParseProgress(string? line)
    {
        var match = ProgressLine().Match(line ?? "");
        if (!match.Success) { return null; }
        int done = int.Parse(match.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture);
        int total = int.Parse(match.Groups[2].Value, System.Globalization.CultureInfo.InvariantCulture);
        return total > 0 && done <= total ? new[] { done, total } : null;
    }

    /// <summary>What the step does: the compared P card's id or "hints" (练级提示); null when absent.</summary>
    internal static string? ParseProgressStage(string? line)
    {
        var match = ProgressLine().Match(line ?? "");
        return match.Success && match.Groups[3].Success ? match.Groups[3].Value : null;
    }

    /// <summary>The short code of a recommender <c>{"error": code, ...}</c> line (e.g. lock_same_idol), else null.</summary>
    internal static string? ParseErrorLine(string? line)
    {
        var match = ErrorLine().Match(line ?? "");
        return match.Success ? match.Groups[1].Value : null;
    }

    /// <summary>(id, exit) of a worker <c>{"worker_done": id, "exit": n, ...}</c> line, else null.</summary>
    internal static (int Id, int Exit)? ParseWorkerDone(string? line)
    {
        if (line is null || !line.StartsWith("{\"worker_done\": ", StringComparison.Ordinal)) { return null; }
        try
        {
            var node = JsonNode.Parse(line);
            if (node?["worker_done"]?.GetValueKind() != JsonValueKind.Number || node["exit"]?.GetValueKind() != JsonValueKind.Number)
            { return null; }
            return (node["worker_done"]!.GetValue<int>(), node["exit"]!.GetValue<int>());
        }
        catch (Exception exception) when (exception is JsonException or FormatException or InvalidOperationException) { return null; }
    }

    /// <summary>pCard: a P card id, or "auto" (推荐编队, 2026-10-14: Maa picks the P card); primary: Vo/Da/Vi or "auto"
    /// (each P card's own specialty).</summary>
    internal static bool ValidRequest(string? pCard, string? primary) =>
        pCard is not null && (pCard == "auto" || PCardId().IsMatch(pCard)) && primary is "Vo" or "Da" or "Vi" or "auto";

    /// <summary>锁定 / 排除 ids: at most <see cref="MaxCardIds"/> distinct 10-digit card ids each (null = none).</summary>
    internal static bool ValidCards(IReadOnlyList<string>? ids) =>
        ids is null || (ids.Count <= MaxCardIds && ids.All(id => CardId().IsMatch(id)) && ids.Distinct(StringComparer.Ordinal).Count() == ids.Count);

    internal static bool CanCheckPrecompute(long now, long? last) => last is null || now - last.Value >= PrecomputeCheckMs;

    /// <summary>"v2" or "old": the request's engine when valid, else the profile's <c>prefs.team_engine</c>, else "v2".</summary>
    internal static string ResolveEngine(string? requested, string? profileJson)
    {
        if (requested is "old" or "v2") { return requested; }
        if (string.IsNullOrWhiteSpace(profileJson)) { return "v2"; }
        try
        {
            var prefs = JsonNode.Parse(profileJson)?["prefs"];
            return prefs?["team_engine"]?.GetValueKind() == JsonValueKind.String
                && prefs["team_engine"]!.GetValue<string>() == "old" ? "old" : "v2";
        }
        catch (Exception exception) when (exception is JsonException or InvalidOperationException) { return "v2"; }
    }

    private string ProfileEngine(string? requested)
    {
        if (requested is "old" or "v2") { return requested; }
        try { return ResolveEngine(null, File.ReadAllText(_profilePath())); }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { return "v2"; }
    }

    /// <summary>The recommender arguments after the script name (shared by the CLI and the worker request).</summary>
    internal List<string> Arguments(string pCard, string primary, string engine, IReadOnlyList<string>? lockIds = null,
        IReadOnlyList<string>? excludeIds = null)
    {
        var args = new List<string> { "--owned", _profilePath(), "--p-card", pCard, "--primary", primary, "--use-recognised-levels", "--progress" };
        if (engine == "v2") { args.Add("--engine"); args.Add("v2"); }
        if (lockIds is { Count: > 0 }) { args.Add("--lock"); args.Add(string.Join(",", lockIds)); }
        if (excludeIds is { Count: > 0 }) { args.Add("--exclude"); args.Add(string.Join(",", excludeIds)); }
        return args;
    }

    private string Python()
    {
        var python = Path.Combine(_repoRoot, ".venv", "Scripts", "python.exe");
        if (!File.Exists(python)) { throw new InvalidOperationException("python_env_missing"); }
        return python;
    }

    internal ProcessStartInfo DefaultCommand(string pCard, string primary) => DefaultCommand(pCard, primary, "old");

    internal ProcessStartInfo DefaultCommand(string pCard, string primary, string engine) =>
        CliCommand(Arguments(pCard, primary, engine));

    private ProcessStartInfo CliCommand(List<string> args)
    {
        var info = UiEngineSupervisor.NewStartInfo(_repoRoot, Python());
        info.RedirectStandardInput = false;
        info.ArgumentList.Add("tools/auto_team_propose.py");
        foreach (var arg in args) { info.ArgumentList.Add(arg); }
        return info;
    }

    internal ProcessStartInfo WorkerCommand()
    {
        var info = UiEngineSupervisor.NewStartInfo(_repoRoot, Python());
        info.StandardInputEncoding = new System.Text.UTF8Encoding(false);
        info.ArgumentList.Add("tools/team_propose_worker.py");
        info.ArgumentList.Add("--warm");
        return info;
    }

    /// <summary>Null when started; otherwise a refusal code.</summary>
    internal string? Start(string pCard, string primary, string? engine = null, IReadOnlyList<string>? lockIds = null,
        IReadOnlyList<string>? excludeIds = null)
    {
        if (!ValidRequest(pCard, primary) || engine is not (null or "old" or "v2") || !ValidCards(lockIds) || !ValidCards(excludeIds))
        { return "invalid_request"; }
        if (lockIds is not null && excludeIds is not null && lockIds.Intersect(excludeIds, StringComparer.Ordinal).Any())
        { return "lock_excluded"; }
        lock (_gate)
        {
            Poll();
            if (_process is not null || _workerRequest != 0) { return "already_running"; }
            var constrained = lockIds is { Count: > 0 } || excludeIds is { Count: > 0 };
            string resolved;
            List<string> args;
            try
            {
                resolved = constrained ? "v2" : ProfileEngine(engine);
                args = Arguments(pCard, primary, resolved, lockIds, excludeIds);
            }
            catch (InvalidOperationException) { return "python_env_missing"; }
            var useWorker = _command is null && resolved == "v2";
            ProcessStartInfo? info = null;
            if (!useWorker)
            {
                try { info = _command is not null ? _command(pCard, primary) : CliCommand(args); }
                catch (InvalidOperationException) { return "python_env_missing"; }
            }
            BeginRequest(pCard);
            _mainV2 = resolved == "v2" && _command is null;
            _optimal = null;
            if (useWorker)
            {
                if (SendToWorker(args)) { return null; }
                try { info = CliCommand(args); }
                catch (InvalidOperationException) { Finish("failed", "python_env_missing"); return "python_env_missing"; }
            }
            return StartCli(info!) ? null : "start_failed";
        }
    }

    private void BeginRequest(string pCard)
    {
        _progress = null;
        _progressStage = null;
        _lineError = null;
        _startedMs = Environment.TickCount64;
        _state = "running";
        _error = null;
        _pCard = pCard;
        _generation++;
    }

    private bool StartCli(ProcessStartInfo info)
    {
        var process = new Process { StartInfo = info };
        try { if (!process.Start()) { throw new InvalidOperationException("not started"); } }
        catch (Exception exception) when (exception is InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            process.Dispose();
            Finish("failed", "start_failed");
            return false;
        }
        _process = process;
        _outputClosed = false;
        _exitSeenMs = null;
        _via = "cli";
        // Drain the pipes so a chatty process never blocks; keep only this process's latest progress line.
        _process.OutputDataReceived += (_, e) =>
        {
            lock (_gate)
            {
                if (!ReferenceEquals(_process, process)) { return; }
                if (e.Data is null) { _outputClosed = true; return; }
                ReadLine(e.Data);
            }
        };
        _process.ErrorDataReceived += (_, _) => { };
        _process.BeginOutputReadLine();
        _process.BeginErrorReadLine();
        return true;
    }

    /// <summary>Progress / error lines of the request in flight (caller holds _gate).</summary>
    private void ReadLine(string? line)
    {
        if (ParseErrorLine(line) is { } code) { _lineError = code; return; }
        if (ParseProgress(line) is not { } step) { return; }
        _progress = step;
        _progressStage = ParseProgressStage(line);
    }

    /// <summary>Sends the request to the long-lived worker (starting it if needed); false = use the CLI.</summary>
    private bool SendToWorker(List<string> args)
    {
        if (_worker is { HasExited: true }) { DropWorker(); }
        if (_worker is null && !StartWorker()) { return false; }
        var id = ++_workerNextId;
        var request = new JsonObject { ["id"] = id, ["argv"] = new JsonArray(args.Select(a => (JsonNode?)JsonValue.Create(a)).ToArray()) };
        try
        {
            _worker!.StandardInput.WriteLine(request.ToJsonString());
            _worker.StandardInput.Flush();
        }
        catch (Exception exception) when (exception is IOException or InvalidOperationException or ObjectDisposedException)
        {
            DropWorker();
            return false;
        }
        _workerRequest = id;
        _workerExit = null;
        _workerFailed = false;
        _requestArgs = args;
        _via = "worker";
        return true;
    }

    private bool StartWorker()
    {
        ProcessStartInfo info;
        try { info = _workerCommand is not null ? _workerCommand() : WorkerCommand(); }
        catch (InvalidOperationException) { return false; }
        var worker = new Process { StartInfo = info };
        try { if (!worker.Start()) { throw new InvalidOperationException("not started"); } }
        catch (Exception exception) when (exception is InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            worker.Dispose();
            return false;
        }
        worker.OutputDataReceived += (_, e) =>
        {
            lock (_gate)
            {
                if (!ReferenceEquals(_worker, worker) || _workerRequest == 0) { return; }
                if (e.Data is null) { _workerFailed = true; return; }        // stdout closed: the worker ended
                if (ParseWorkerDone(e.Data) is { } done)
                {
                    if (done.Id == _workerRequest) { _workerExit = done.Exit; } else { _workerFailed = true; }
                    return;
                }
                ReadLine(e.Data);
            }
        };
        worker.ErrorDataReceived += (_, _) => { };
        worker.BeginOutputReadLine();
        worker.BeginErrorReadLine();
        _worker = worker;
        return true;
    }

    private void DropWorker() => EndChild(ref _worker);

    private static void EndChild(ref Process? child)
    {
        var process = child;
        child = null;
        if (process is null) { return; }
        try { if (!process.HasExited) { process.Kill(entireProcessTree: true); } }
        catch (Exception exception) when (exception is InvalidOperationException or System.ComponentModel.Win32Exception
            or AggregateException or NotSupportedException) { }
        process.Dispose();
    }

    /// <summary>Called from the UI timer: finishes or times out the request (a failed worker falls back to the CLI once).</summary>
    internal void Poll()
    {
        lock (_gate)
        {
            if (_workerRequest != 0) { PollWorker(); return; }
            if (_process is null) { return; }
            if (!_process.HasExited)
            {
                if (Environment.TickCount64 - _startedMs < TimeoutMs) { return; }
                try { _process.Kill(entireProcessTree: true); }
                catch (Exception exception) when (exception is InvalidOperationException or System.ComponentModel.Win32Exception or AggregateException) { }
                Finish("failed", "timeout");
                return;
            }
            // The last output lines (the error code) arrive through the callback, which needs _gate: an unbounded
            // WaitForExit() here would wait for them while holding it and freeze the window for good.
            _exitSeenMs ??= Environment.TickCount64;
            if (!_outputClosed && Environment.TickCount64 - _exitSeenMs < OutputDrainMs) { return; }
            Complete(_process.ExitCode);
        }
    }

    private void PollWorker()
    {
        if (_workerExit is { } exit && exit != WorkerStale)
        {
            _workerRequest = 0;
            Complete(exit);
            return;
        }
        var dead = _workerFailed || _workerExit == WorkerStale || _worker is null || _worker.HasExited;
        if (dead)
        {
            // fallback: this request runs as the one-shot CLI; the next v2 request starts a fresh worker
            _workerRequest = 0;
            DropWorker();
            _progress = null;
            _lineError = null;
            ProcessStartInfo info;
            try { info = CliCommand(_requestArgs!); }
            catch (InvalidOperationException)
            {
                Finish("failed", "python_env_missing");
                return;
            }
            StartCli(info);
            return;
        }
        if (Environment.TickCount64 - _startedMs < TimeoutMs) { return; }
        _workerRequest = 0;
        DropWorker();
        Finish("failed", "timeout");
    }

    private void Complete(int exitCode)
    {
        if (exitCode == 0)
        {
            if (!PublishProposal()) { Finish("failed", "publish_failed"); return; }
            Finish("done", null);
            if (_mainV2) { _optimal = ReadProposalHead(ProposalPath())?.Optimal; }
            return;
        }
        Finish("failed", exitCode == ConstraintRefused && _lineError is not null ? _lineError : "exit_" + exitCode);
    }

    /// <summary>
    /// The recommender writes the repo's ui/game-assets/team-proposal.js; the panel is served from the host's output ui folder
    /// (2026-10-13 live: the panel kept showing 暂无推荐 from the stale copy), so copy it there like the other game assets.
    /// </summary>
    private bool PublishProposal()
    {
        try
        {
            var from = ProposalPath();
            var to = Path.Combine(_outputGameAssets, "team-proposal.js");
            if (!File.Exists(from)) { return false; }
            if (string.Equals(from, Path.GetFullPath(to), StringComparison.OrdinalIgnoreCase)) { return true; }
            Directory.CreateDirectory(_outputGameAssets);
            File.Copy(from, to, overwrite: true);
            return true;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { return false; }
    }

    private string ProposalPath() => Path.GetFullPath(Path.Combine(_repoRoot, "ui", "game-assets", "team-proposal.js"));

    private void Finish(string state, string? error)
    {
        _process?.Dispose();
        _process = null;
        _state = state;
        _error = error;
        _finishedAt = DateTimeOffset.Now.ToString("yyyy-MM-ddTHH:mm:sszzz", System.Globalization.CultureInfo.InvariantCulture);
    }

    /// <summary>(optimal, p_card, primary) of the published proposal file, or null when unreadable.</summary>
    internal static (bool Optimal, string? PCard, string? Primary)? ReadProposalHead(string path)
    {
        try
        {
            var text = File.ReadAllText(path);
            var start = text.IndexOf("export default", StringComparison.Ordinal);
            if (start < 0) { return null; }
            var body = text[(start + "export default".Length)..].Trim().TrimEnd(';').Trim();
            var node = JsonNode.Parse(body);
            var optimal = node?["optimal"]?.GetValueKind() == JsonValueKind.True;
            var team = node?["proposal"];
            string? Str(JsonNode? n) => n?.GetValueKind() == JsonValueKind.String ? n.GetValue<string>() : null;
            return (optimal, Str(team?["p_card"]), Str(node?["primary"]));
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or JsonException
            or InvalidOperationException or FormatException) { return null; }
    }

    /// <summary>Host shutdown: nothing enforces a timeout afterwards, and a child left behind keeps .venv files open that an
    /// update has to replace.</summary>
    public void Dispose()
    {
        lock (_gate)
        {
            _workerRequest = 0;
            DropWorker();
            EndChild(ref _process);
            EndChild(ref _precompute);
        }
    }

    /// <summary>Last-write stamps of the precompute inputs: profile (owned cards, Lv/凸), card library root, recognised levels.</summary>
    private string PrecomputeInputs()
    {
        static string Stamp(string path) => File.Exists(path) ? File.GetLastWriteTimeUtc(path).Ticks.ToString(System.Globalization.CultureInfo.InvariantCulture)
            : Directory.Exists(path) ? Directory.GetLastWriteTimeUtc(path).Ticks.ToString(System.Globalization.CultureInfo.InvariantCulture) : "-";
        var data = PrivateRoot();
        return string.Join("|", Stamp(_profilePath()), Stamp(Path.Combine(data, "shinycolorsdb")),
            Stamp(Path.GetFullPath(Path.Combine(data, "..", "..", "ui", "game-assets", "owned-levels.js"))));
    }

    private string PrivateRoot() => Environment.GetEnvironmentVariable("MAA_PRIVATE_ROOT") is { Length: > 0 } path
        ? Path.GetFullPath(path, _repoRoot) : Path.Combine(_repoRoot, "dev_assets", "private");

    /// <summary>
    /// Starts the background precompute (below-normal priority) when the v2 engine is selected and an input changed since
    /// the last start; reads its progress (team_v2_cache/current.json) for the status. Never blocks a request: the
    /// precompute and the requests run side by side, and the precompute itself exits at once when its cache is complete.
    /// </summary>
    private void MaybePrecompute()
    {
        var now = Environment.TickCount64;
        if (_command is not null || !CanCheckPrecompute(now, _precomputeCheckedMs)) { return; }
        _precomputeCheckedMs = now;
        _cacheStatus = ReadCacheStatus(Path.Combine(PrivateRoot(), "team_v2_cache", "current.json"));
        if (_workerRequest != 0 || _process is not null) { return; }
        if (_precompute is { HasExited: false }) { return; }
        _precompute?.Dispose();
        _precompute = null;
        if (!_mainV2 && ProfileEngine(null) != "v2") { return; }
        string inputs;
        try { inputs = PrecomputeInputs(); }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { return; }
        if (inputs == _precomputeInputs) { return; }
        try
        {
            var info = UiEngineSupervisor.NewStartInfo(_repoRoot, Python());
            info.RedirectStandardInput = false;
            foreach (var arg in new[] { "tools/team_precompute.py", "--owned", _profilePath() }) { info.ArgumentList.Add(arg); }
            var process = new Process { StartInfo = info };
            if (!process.Start()) { process.Dispose(); return; }
            process.OutputDataReceived += (_, _) => { };
            process.ErrorDataReceived += (_, _) => { };
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            try { process.PriorityClass = ProcessPriorityClass.BelowNormal; } catch (InvalidOperationException) { }
            _precompute = process;
            _precomputeInputs = inputs;
        }
        catch (Exception exception) when (exception is InvalidOperationException or System.ComponentModel.Win32Exception) { }
    }

    /// <summary>{state, done, total} of team_v2_cache/current.json (state running/done/partial/failed), else null.</summary>
    internal static JsonObject? ReadCacheStatus(string path)
    {
        try
        {
            if (!File.Exists(path)) { return null; }
            var node = JsonNode.Parse(File.ReadAllText(path));
            var state = node?["state"]?.GetValueKind() == JsonValueKind.String ? node["state"]!.GetValue<string>() : null;
            if (state is not ("running" or "done" or "partial" or "failed")) { return null; }
            int? Count(string key) => node![key]?.GetValueKind() == JsonValueKind.Number ? node[key]!.GetValue<int>() : null;
            var result = new JsonObject { ["state"] = state, ["done"] = Count("done"), ["total"] = Count("total") };
            if (state == "done" && node?["owned_fingerprint"]?.GetValueKind() == JsonValueKind.String
                && node["shortlist"] is JsonObject shortlist)
            {
                result["owned_fingerprint"] = node["owned_fingerprint"]!.DeepClone();
                var pool = new JsonObject();
                foreach (var color in new[] { "Vo", "Da", "Vi" })
                {
                    if (shortlist[color] is not JsonObject roles) { continue; }
                    var row = new JsonObject();
                    foreach (var (role, limit) in new[] { ("active", 4), ("guest", 3) })
                    {
                        var ids = roles[role] as JsonArray ?? new JsonArray();
                        row[role] = new JsonArray(ids.Where(v => v?.GetValueKind() == JsonValueKind.String
                            && v.GetValue<string>().StartsWith('2') && CardId().IsMatch(v.GetValue<string>()))
                            .Select(v => v!.GetValue<string>()).Distinct().Take(limit)
                            .Select(id => (JsonNode?)JsonValue.Create(id)).ToArray());
                    }
                    pool[color] = row;
                }
                result["shortlist"] = pool;
            }
            return result;
        }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or JsonException
            or FormatException or InvalidOperationException) { return null; }
    }

    internal static bool CanWarmWorker(bool hasCustomCommand, bool hasWorker, bool warmAttempted,
        int workerRequest, bool hasProcess, string engine, bool scriptExists) =>
        !hasCustomCommand && !hasWorker && !warmAttempted && workerRequest == 0 && !hasProcess && engine == "v2" && scriptExists;

    private void MaybeWarmWorker()
    {
        var engine = _mainV2 ? "v2" : ProfileEngine(null);
        var scriptExists = File.Exists(Path.Combine(_repoRoot, "tools", "team_propose_worker.py"));
        if (!CanWarmWorker(_command is not null || _workerCommand is not null, _worker is not null,
                _workerWarmAttempted, _workerRequest, _process is not null, engine, scriptExists)) { return; }
        _workerWarmAttempted = true;
        StartWorker();
    }

    internal JsonObject Status()
    {
        lock (_gate)
        {
            Poll();
            MaybePrecompute();
            MaybeWarmWorker();
            return new JsonObject
            {
                ["state"] = _state,
                ["error"] = _error,
                ["p_card"] = _pCard,
                ["finished_at"] = _finishedAt,
                ["generation"] = _generation,
                ["via"] = _via,
                ["optimal"] = _optimal,
                ["cache"] = _cacheStatus?.DeepClone(),
                ["progress"] = _state == "running" && _progress is { } step
                    ? new JsonObject { ["done"] = step[0], ["total"] = step[1], ["stage"] = _progressStage } : null,
            };
        }
    }
}
