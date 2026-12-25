using System.Globalization;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>
/// 设置 → 存储: disk usage of the local data under dev_assets/private by player category, per-category 清理 and
/// optional 自动清理 (default off; files older than N days, at host start and after a run ends). Only files the shipped app
/// writes are categorised (<see cref="Classify"/>); everything else is 其他 and never deleted. Protected data (settings,
/// WebView2 profiles / login, scan records, ledgers, memory, readings, live status, policy / risk / spend files) is excluded
/// by <see cref="IsProtected"/> before any category rule. Deletion resolves real paths inside the private root, never
/// enters or deletes reparse points (symlinks / junctions), deletes files then the emptied folders and reports freed bytes.
/// Scans and deletions run on a background thread; the UI thread only reads the cached snapshot. Refused while a run, a
/// scan or a recording is active (busy delegate); the active recording file is always skipped. Never touches the game.
/// </summary>
internal sealed class UiStorage
{
    internal const string Samples = "samples";
    internal const string Videos = "videos";
    internal const string Logs = "logs";
    /// <summary>手牌识别: W.I.N.G. hand-card portraits (wing-cache/); derived data, never auto-pruned.</summary>
    internal const string Cache = "cache";
    internal static readonly string[] Categories = { Samples, Videos, Logs, Cache };
    /// <summary>空间清理 kinds: finer rows inside the categories; each one is cleared on its own by storage.clean.</summary>
    internal const string Failures = "failures";     // 失败截图: run_logs/diagnostics/failures
    internal const string Diag = "diag";             // 诊断样本: task sample / diagnostic frames, wing_unknown / wing_timing* / ocr-eval
    internal const string Manual = "manual";         // 手动采样: wing_samples, captures-*, browser_captures; never pruned automatically
    internal const string ScanFrames = "scanframes"; // 扫描记录帧: card-scan / knowhow-scan frame folders (the top-level JSON records are protected)
    internal static readonly string[] Kinds = { Failures, Diag, Manual, ScanFrames, Logs, Videos, Cache };
    /// <summary>storage.clean only: every kind above in one go.</summary>
    internal const string All = "all";
    /// <summary>storage.clean only: 截图样本 + 运行记录 in one go.</summary>
    internal const string Diagnostics = "diagnostics";
    internal static readonly int[] RetentionDays = { 7, 14, 30 };
    internal const int DefaultDays = 14;
    /// <summary>
    /// 自动清理 (2026-12-03, like MAA): only the most recent error diagnostics are kept. 失败截图: newest <see cref="FailuresKept"/> files
    /// and none older than <see cref="FailuresMaxAge"/>; 诊断样本 / 扫描记录帧 older than <see cref="SampleMaxAge"/>; 运行记录 older than
    /// <see cref="LogMaxAge"/>. 手动采样, 录像 and the hand-card cache are never pruned automatically.
    /// </summary>
    internal const int FailuresKept = 20;
    internal static readonly TimeSpan FailuresMaxAge = TimeSpan.FromDays(7);
    internal static readonly TimeSpan SampleMaxAge = TimeSpan.FromHours(24);
    internal static readonly TimeSpan LogMaxAge = TimeSpan.FromDays(7);
    /// <summary>Files younger than this are never pruned automatically (a run that just ended may still be read).</summary>
    internal static readonly TimeSpan RecentSampleGuard = TimeSpan.FromHours(2);
    /// <summary>运行记录 newer than this are kept: today's / yesterday's game-day logs feed daily progress and session caps.</summary>
    internal static readonly TimeSpan RecentLogGuard = TimeSpan.FromHours(48);
    /// <summary>A cached size older than this is refreshed when the page asks (storage.status).</summary>
    internal static readonly TimeSpan StaleAfter = TimeSpan.FromMinutes(5);

    // First path segment (case-insensitive) of folders that are never deleted, whatever their content.
    // "translation" (v0.2): the community translation library downloaded from 「资源」 (translation/sc-text).
    // "stage283" (v0.2): the 283 Stage 半自动 session (stage283/session.json: insights and stage rules of the current run).
    private static readonly HashSet<string> ProtectedTop = new(StringComparer.OrdinalIgnoreCase)
    {
        "readings", "live-status", "mission-claim", "present", "daily_shop", "daily_grade", "daily_shop_native", "daily_grade_native",
        "daily_navigation", "daily_navigation_loop", "daily_navigation_repeatable", "readonly_scroll", "composition_navigation",
        "resource_native", "models", "game-assets-src", "true_end", "checkpoints", "translation", "stage283",
    };

    private readonly string _root;
    private readonly Func<string?> _busy;
    private readonly Func<DateTime> _utcNow;
    private readonly object _sync = new();
    private Func<(bool Auto, int Days)> _readPrefs;
    private Func<bool, int, bool> _writePrefs;
    private JsonObject? _snapshot;          // last finished size scan (categories / other / total)
    private DateTime? _scannedAt;
    private string _state = "idle";         // idle / scanning / cleaning
    private JsonObject? _last;              // last clean / prune result
    private Task? _work;
    private bool _started;
    private bool _wasBusy;
    private bool _prunePending;

    internal UiStorage(string privateRoot, Func<string?> busy, Func<(bool Auto, int Days)> readPrefs, Func<bool, int, bool> writePrefs,
        Func<DateTime>? utcNow = null)
    {
        _root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(privateRoot));
        _busy = busy;
        _readPrefs = readPrefs;
        _writePrefs = writePrefs;
        _utcNow = utcNow ?? (() => DateTime.UtcNow);
    }

    /// <summary>Extra host activity (recording, developer recorder, a CLI run sharing the host); null = idle.</summary>
    internal Func<string?>? HostBusy { get; set; }
    /// <summary>Full path of the recording being written or finalised (never deleted); null = none.</summary>
    internal Func<string?>? ActiveFile { get; set; }
    internal string Root => _root;

    /// <summary>The game host owns the host prefs record (it rewrites the whole file): route storage prefs through it.</summary>
    internal void BindPrefs(Func<(bool Auto, int Days)> read, Func<bool, int, bool> write)
    {
        _readPrefs = read;
        _writePrefs = write;
    }

    internal (bool Auto, int Days) Prefs
    {
        get
        {
            var (auto, days) = _readPrefs();
            return (auto, RetentionDays.Contains(days) ? days : DefaultDays);
        }
    }

    internal bool Working { get { lock (_sync) { return _state != "idle"; } } }

    /// <summary>First reason nothing may be deleted now (null = idle): engine run, scans, recording, CLI run.</summary>
    internal string? Blocker() => _busy() ?? HostBusy?.Invoke();

    // ------------------------------------------------------------------ classification

    /// <summary>
    /// Category of a file path relative to the private root ('/' or '\' separators), or null (其他 / never deleted).
    /// KeepDepth = number of leading segments of the folder that is kept even when it becomes empty.
    /// </summary>
    internal static (string Category, int KeepDepth)? Classify(string relative)
    {
        var s = Segments(relative);
        if (s.Length == 0 || IsProtected(relative)) { return null; }
        var top = s[0].ToLowerInvariant();
        var name = s[^1];
        // 录像: host MP4s (设置 → 录像) and older demo recordings.
        if (top == "videos" && s.Length >= 2) { return (Videos, 1); }
        if (top == "recordings" && s.Length >= 2) { return (Videos, 1); }
        // 截图样本: task sample / diagnostic frames, scan frame folders (records stay), developer recorder, agent frames.
        if (top == "run_logs" && s.Length >= 3 && s[1].ToLowerInvariant() is "samples" or "diagnostics") { return (Samples, 2); }
        if (top is "card-scan" or "knowhow-scan" && s.Length >= 3) { return (Samples, 1); }
        if (top.StartsWith("captures-", StringComparison.Ordinal) && top.Length > 9 && char.IsAsciiDigit(top[9]) && s.Length >= 2) { return (Samples, 0); }
        if (top == "browser_captures" && s.Length >= 2) { return (Samples, 1); }
        // Development sampling folders (W.I.N.G. unknown screens, OCR evaluation, APPEAL timing frames, explore captures).
        if (top is "wing_unknown" or "wing_timing" or "wing_timing_burst" or "ocr-eval" or "wing_samples" && s.Length >= 2) { return (Samples, 1); }
        // 运行记录: per-day task / host logs and run summaries, UI run folders, scan run folders, decision logs, agent requests.
        if (top == "run_logs" && s.Length == 2 && HasExtension(name, ".jsonl", ".json", ".log", ".txt")) { return (Logs, 1); }
        if (top == "ui" && s.Length >= 4 && s[1].Equals("runs", StringComparison.OrdinalIgnoreCase)) { return (Logs, 2); }
        if (top is "card-scan-ui" or "knowhow-scan-ui" && s.Length >= 3) { return (Logs, 1); }
        if (top == "wing-ui" && s.Length >= 3 && s[1].Equals("decision-log", StringComparison.OrdinalIgnoreCase)) { return (Logs, 2); }
        // 手牌识别: re-learned by one inspect tap per card when deleted.
        if (top == "wing-cache" && s.Length >= 2) { return (Cache, 1); }
        return null;
    }

    /// <summary>
    /// Never deleted, whatever a category rule says: settings / profiles / window prefs, WebView2 profiles (login), scan
    /// records (top-level JSON of card-scan / knowhow-scan, used for resume), W.I.N.G. memory / settings / spend ledger,
    /// readings, live status, claim / shop / grade / navigation ledgers, policy / risk / spend / ledger / session files.
    /// </summary>
    internal static bool IsProtected(string relative)
    {
        var s = Segments(relative);
        if (s.Length == 0) { return true; }
        var top = s[0];
        var name = s[^1].ToLowerInvariant();
        if (ProtectedTop.Contains(top)) { return true; }
        if (s.Any(part => part.Contains("webview2", StringComparison.OrdinalIgnoreCase) || part.EndsWith("-profile", StringComparison.OrdinalIgnoreCase)))
        { return true; }
        if (top.Equals("ui", StringComparison.OrdinalIgnoreCase) && (s.Length <= 2 || !s[1].Equals("runs", StringComparison.OrdinalIgnoreCase))) { return true; }
        if (top.Equals("wing-ui", StringComparison.OrdinalIgnoreCase) && s.Length <= 2) { return true; }
        if ((top.Equals("card-scan", StringComparison.OrdinalIgnoreCase) || top.Equals("knowhow-scan", StringComparison.OrdinalIgnoreCase)) && s.Length <= 2)
        { return true; }
        if (s.Length == 1) { return true; }   // files directly under dev_assets/private (e.g. wing-spend-ledger.json)
        foreach (var word in new[] { "host-window", "settings", "memory", "ledger", "spend", "policy", "risk", "session.json", "readings" })
        {
            if (name.Contains(word, StringComparison.Ordinal)) { return true; }
        }
        return false;
    }

    private static string[] Segments(string relative) =>
        relative.Split(new[] { '/', '\\' }, StringSplitOptions.RemoveEmptyEntries);

    private static bool HasExtension(string name, params string[] extensions) =>
        extensions.Any(ext => name.EndsWith(ext, StringComparison.OrdinalIgnoreCase));

    // ------------------------------------------------------------------ walking

    internal sealed record Entry(string FullPath, string Relative, long Length, DateTime WriteUtc, string? Category, int KeepDepth, string? Kind = null);

    /// <summary>Kind (清理 row) of a categorised file; <see cref="Logs"/>, <see cref="Videos"/> and <see cref="Cache"/> are both category and kind.</summary>
    internal static string KindOf(string relative, string category)
    {
        if (category != Samples) { return category; }
        var top = Segments(relative)[0].ToLowerInvariant();
        if (IsUnder(relative, "run_logs/diagnostics/failures")) { return Failures; }
        if (top is "card-scan" or "knowhow-scan") { return ScanFrames; }
        if (top is "wing_samples" or "browser_captures" || top.StartsWith("captures-", StringComparison.Ordinal)) { return Manual; }
        return Diag;
    }

    /// <summary>Every regular file under the root; reparse points (symlinks / junctions) are neither entered nor listed.</summary>
    internal IEnumerable<Entry> Walk()
    {
        if (!Directory.Exists(_root) || IsReparse(_root)) { yield break; }
        var stack = new Stack<string>();
        stack.Push(_root);
        while (stack.Count > 0)
        {
            var dir = stack.Pop();
            IEnumerable<FileSystemInfo> children;
            try { children = new DirectoryInfo(dir).EnumerateFileSystemInfos().ToList(); }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { continue; }
            foreach (var child in children)
            {
                FileAttributes attributes;
                try { attributes = child.Attributes; }
                catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { continue; }
                if (attributes.HasFlag(FileAttributes.ReparsePoint)) { continue; }
                if (attributes.HasFlag(FileAttributes.Directory)) { stack.Push(child.FullName); continue; }
                var info = (FileInfo)child;
                var relative = Path.GetRelativePath(_root, info.FullName);
                var cls = Classify(relative);
                long length;
                DateTime write;
                try { length = info.Length; write = info.LastWriteTimeUtc; }
                catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { continue; }
                yield return new Entry(info.FullName, relative, length, write, cls?.Category, cls?.KeepDepth ?? 0,
                    cls is { } c ? KindOf(relative, c.Category) : null);
            }
        }
    }

    private static bool IsReparse(string path)
    {
        try { return File.GetAttributes(path).HasFlag(FileAttributes.ReparsePoint); }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { return true; }
    }

    /// <summary>True when an entry may be deleted by 清理 (olderThanUtc = null) or by 自动清理 (files written before it).</summary>
    internal bool Eligible(Entry entry, string? category, DateTime? olderThanUtc, string? activeFile)
    {
        if (entry.Category is null || (category is not null && entry.Category != category && entry.Kind != category)) { return false; }
        if (_utcNow() - entry.WriteUtc < RecentSampleGuard) { return false; }          // a run that just ended may still be reading it
        if (olderThanUtc is not null && entry.Kind == Manual) { return false; }       // 手动采样 is only cleared by hand
        if (activeFile is not null && string.Equals(Path.GetFullPath(activeFile), entry.FullPath, StringComparison.OrdinalIgnoreCase)) { return false; }
        if (entry.Category == Logs && _utcNow() - entry.WriteUtc < RecentLogGuard) { return false; }
        if (olderThanUtc is not null && entry.Category == Cache) { return false; }   // 自动清理 keeps the cache
        if (olderThanUtc is { } limit && entry.WriteUtc >= limit) { return false; }
        return true;
    }

    /// <summary>Synchronous size scan (background thread in the host; direct in the self-test).</summary>
    internal JsonObject ScanNow()
    {
        var active = SafeActiveFile();
        var totals = Categories.ToDictionary(key => key, _ => new long[4]);   // bytes, files, cleanable bytes, cleanable files
        var kinds = Kinds.ToDictionary(key => key, _ => new long[4]);
        var ages = Kinds.ToDictionary(key => key, _ => new DateTime?[2]);      // oldest, newest write time
        long other = 0, otherFiles = 0;
        foreach (var entry in Walk())
        {
            if (entry.Category is null) { other += entry.Length; otherFiles++; continue; }
            var t = totals[entry.Category];
            t[0] += entry.Length; t[1]++;
            var k = kinds[entry.Kind!];
            k[0] += entry.Length; k[1]++;
            var a = ages[entry.Kind!];
            if (a[0] is null || entry.WriteUtc < a[0]) { a[0] = entry.WriteUtc; }
            if (a[1] is null || entry.WriteUtc > a[1]) { a[1] = entry.WriteUtc; }
            if (Eligible(entry, null, null, active)) { t[2] += entry.Length; t[3]++; k[2] += entry.Length; k[3]++; }
        }
        var categories = new JsonArray();
        long total = other;
        foreach (var key in Categories)
        {
            var t = totals[key];
            total += t[0];
            categories.Add(new JsonObject { ["key"] = key, ["bytes"] = t[0], ["files"] = t[1], ["cleanable_bytes"] = t[2], ["cleanable_files"] = t[3] });
        }
        var kindRows = new JsonArray();
        foreach (var key in Kinds)
        {
            var k = kinds[key];
            kindRows.Add(new JsonObject
            {
                ["key"] = key, ["bytes"] = k[0], ["files"] = k[1], ["cleanable_bytes"] = k[2], ["cleanable_files"] = k[3],
                ["oldest"] = ages[key][0]?.ToString("O", CultureInfo.InvariantCulture), ["newest"] = ages[key][1]?.ToString("O", CultureInfo.InvariantCulture),
            });
        }
        return new JsonObject { ["categories"] = categories, ["kinds"] = kindRows, ["other_bytes"] = other, ["other_files"] = otherFiles, ["total_bytes"] = total };
    }

    internal sealed record CleanResult(long FreedBytes, int Files, int Failed);

    /// <summary>Deletes eligible files (one category, or every category for a prune), then their emptied folders.</summary>
    internal CleanResult DeleteNow(string? category, DateTime? olderThanUtc)
    {
        var active = SafeActiveFile();
        return DeleteEntries(Walk().Where(entry => Eligible(entry, category, olderThanUtc, active)).ToList());
    }

    /// <summary>Deletes the given categorised files (re-checked per file), then their emptied folders.</summary>
    private CleanResult DeleteEntries(List<Entry> candidates)
    {
        long freed = 0;
        int files = 0, failed = 0;
        var folders = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        var reparseCache = new Dictionary<string, bool>(StringComparer.OrdinalIgnoreCase);
        var prefix = _root + Path.DirectorySeparatorChar;
        foreach (var entry in candidates)
        {
            var full = Path.GetFullPath(entry.FullPath);
            // Re-checked at delete time: inside the root, still a regular file, no reparse point on the way, still categorised.
            if (!full.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) || Classify(Path.GetRelativePath(_root, full)) is null
                || IsReparse(full) || AncestorReparse(Path.GetDirectoryName(full)!, reparseCache))
            { failed++; continue; }
            try
            {
                var info = new FileInfo(full);
                if (!info.Exists) { continue; }
                var length = info.Length;
                if (info.IsReadOnly) { info.IsReadOnly = false; }
                info.Delete();
                freed += length;
                files++;
                folders[Path.GetDirectoryName(full)!] = entry.KeepDepth;
            }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { failed++; }
        }
        foreach (var (folder, keepDepth) in folders.OrderByDescending(pair => pair.Key.Length)) { RemoveEmpty(folder, keepDepth); }
        return new CleanResult(freed, files, failed);
    }

    /// <summary>自动清理: see <see cref="FailuresKept"/>. Only eligible, categorised files (never recent ones) are picked.</summary>
    internal CleanResult AutoPrune()
    {
        var active = SafeActiveFile();
        var now = _utcNow();
        var victims = new List<Entry>();
        var failures = new List<Entry>();
        foreach (var e in Walk())
        {
            if (e.Category is null || e.Kind is Manual or Videos or Cache) { continue; }
            if (e.Kind == Failures) { failures.Add(e); continue; }
            var age = now - e.WriteUtc;
            if (Eligible(e, null, null, active) && age >= (e.Kind == Logs ? LogMaxAge : SampleMaxAge)) { victims.Add(e); }
        }
        var newest = failures.OrderByDescending(e => e.WriteUtc).ToList();
        for (var i = 0; i < newest.Count; i++)
        {
            if ((i >= FailuresKept || now - newest[i].WriteUtc >= FailuresMaxAge) && Eligible(newest[i], null, null, active)) { victims.Add(newest[i]); }
        }
        return DeleteEntries(victims);
    }

    private static bool IsUnder(string relative, string folder)
    {
        var s = Segments(relative);
        var f = Segments(folder);
        return s.Length > f.Length && f.Select((part, i) => string.Equals(s[i], part, StringComparison.OrdinalIgnoreCase)).All(x => x);
    }

    private bool AncestorReparse(string dir, Dictionary<string, bool> cache)
    {
        var current = dir;
        while (current.Length > _root.Length)
        {
            if (!cache.TryGetValue(current, out var reparse)) { cache[current] = reparse = IsReparse(current); }
            if (reparse) { return true; }
            current = Path.GetDirectoryName(current)!;
        }
        return false;
    }

    /// <summary>Removes the folder and its empty parents (non-recursive deletes) while deeper than keepDepth segments.</summary>
    private void RemoveEmpty(string folder, int keepDepth)
    {
        var current = folder;
        while (current.StartsWith(_root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)
            && Segments(Path.GetRelativePath(_root, current)).Length > keepDepth)
        {
            try
            {
                if (IsReparse(current) || Directory.EnumerateFileSystemEntries(current).Any()) { return; }
                Directory.Delete(current, recursive: false);
            }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { return; }
            current = Path.GetDirectoryName(current)!;
        }
    }

    private string? SafeActiveFile()
    {
        try { return ActiveFile?.Invoke(); }
        catch (InvalidOperationException) { return null; }
    }

    // ------------------------------------------------------------------ host commands (UI thread)

    /// <summary>storage.status: the cached snapshot; refresh (or a stale / missing one) starts a background size scan.</summary>
    internal JsonObject Status(bool refresh = false)
    {
        if (refresh || _scannedAt is null || _utcNow() - _scannedAt > StaleAfter) { StartScan(); }
        return Snapshot();
    }

    /// <summary>status.update storage: no paths, sizes only.</summary>
    internal JsonObject Snapshot()
    {
        var (auto, days) = Prefs;
        lock (_sync)
        {
            var result = _snapshot is null ? new JsonObject { ["categories"] = null, ["other_bytes"] = null, ["total_bytes"] = null } : (JsonObject)_snapshot.DeepClone();
            result["state"] = _state;
            result["scanned_at"] = _scannedAt?.ToString("O", CultureInfo.InvariantCulture);
            result["auto"] = new JsonObject { ["enabled"] = auto, ["days"] = days };
            result["blocker"] = Blocker();
            result["last"] = _last?.DeepClone();
            return result;
        }
    }

    /// <summary>storage.clean: refusal text or null (accepted; the result arrives in status.update storage.last).</summary>
    internal string? Clean(string category)
    {
        if (category != Diagnostics && category != All && !Categories.Contains(category) && !Kinds.Contains(category)) { return "没有这个分类。"; }
        if (Blocker() is string busy) { return BusyText(busy); }
        lock (_sync)
        {
            if (_state != "idle") { return _state == "cleaning" ? "正在清理，请稍候。" : "正在计算占用，请稍候。"; }
            _state = "cleaning";
        }
        Run(() => Finish("clean", category, category == Diagnostics ? DeleteBoth() : DeleteNow(category == All ? null : category, null)));
        return null;
    }

    /// <summary>设置 → 存储「诊断与日志」清理: 截图样本 + 运行记录 together (never videos or cache).</summary>
    private CleanResult DeleteBoth()
    {
        var a = DeleteNow(Samples, null);
        var b = DeleteNow(Logs, null);
        return new CleanResult(a.FreedBytes + b.FreedBytes, a.Files + b.Files, a.Failed + b.Failed);
    }

    /// <summary>storage.auto: saves the switch and retention days; refusal text or null.</summary>
    internal string? SetAuto(bool enabled, int days)
    {
        if (!RetentionDays.Contains(days)) { return "保留天数只能是 7、14 或 30 天。"; }
        if (!_writePrefs(enabled, days)) { return "设置保存失败。"; }
        if (enabled) { _prunePending = true; }
        return null;
    }

    /// <summary>UI thread, often: 自动清理 once at host start and once after each run / scan / recording ends.</summary>
    internal void Tick()
    {
        var busy = Blocker() is not null;
        if (!_started) { _started = true; _prunePending = true; }
        if (_wasBusy && !busy) { _prunePending = true; }
        _wasBusy = busy;
        if (!_prunePending || busy || Working) { return; }
        _prunePending = false;
        var (auto, _) = Prefs;
        if (!auto) { return; }
        lock (_sync) { _state = "cleaning"; }
        Run(() => Finish("prune", null, AutoPrune()));
    }

    /// <summary>Self-test helper: waits for background work.</summary>
    internal bool Wait(TimeSpan timeout) => _work?.Wait(timeout) ?? true;

    private void StartScan()
    {
        lock (_sync)
        {
            if (_state != "idle") { return; }
            _state = "scanning";
        }
        Run(() => { });
    }

    /// <summary>Runs the work and then a size scan on a background thread; the state returns to idle afterwards.</summary>
    private void Run(Action work)
    {
        _work = Task.Run(() =>
        {
            try { work(); }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException or InvalidOperationException)
            {
                WorkFailed(exception);
            }
            catch (Exception exception) { UiHostErrorLog.WriteTo(_root, "storage.work", exception); WorkFailed(exception); }
            JsonObject? snapshot = null;
            try { snapshot = ScanNow(); }
            catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { }
            // the state must return to idle: 「清理中」 would refuse every later clean
            catch (Exception exception) { UiHostErrorLog.WriteTo(_root, "storage.scan", exception); }
            lock (_sync)
            {
                if (snapshot is not null) { _snapshot = snapshot; _scannedAt = _utcNow(); }
                _state = "idle";
            }
        });
    }

    private void WorkFailed(Exception exception)
    {
        lock (_sync) { _last = new JsonObject { ["op"] = "clean", ["ok"] = false, ["reason"] = exception.GetType().Name, ["at"] = Now() }; }
    }

    private void Finish(string op, string? category, CleanResult result, int? days = null)
    {
        lock (_sync)
        {
            _last = new JsonObject
            {
                ["op"] = op, ["category"] = category, ["ok"] = result.Failed == 0, ["freed_bytes"] = result.FreedBytes,
                ["files"] = result.Files, ["failed"] = result.Failed, ["days"] = days, ["at"] = Now(),
            };
        }
    }

    private string Now() => _utcNow().ToString("O", CultureInfo.InvariantCulture);

    internal static string BusyText(string code) => code switch
    {
        "engine_active" => "任务运行中，结束后再清理。",
        "card_scan_active" => "正在扫描持有卡，结束后再清理。",
        "knowhow_scan_active" => "正在扫描ノウハウ，结束后再清理。",
        "video_active" => "正在录像，停止后再清理。",
        "recorder_active" => "正在截图采样，停止后再清理。",
        "external_run" => "有任务正在操作游戏，结束后再清理。",
        _ => "现在不能清理（" + code + "）。",
    };
}
