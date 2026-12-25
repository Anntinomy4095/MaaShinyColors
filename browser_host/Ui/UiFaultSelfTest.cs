using System.Diagnostics;
using System.Drawing;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>
/// --self-test-ui phase F: a fault beside the work (a dead page, a failing status read, a damaged file) never leaves a run,
/// scan or recommendation active, and never loses the saved profile. Own child processes and folders only.
/// </summary>
internal static partial class UiSelfTest
{
    private static COMException WrongThread() => new("fixture", unchecked((int)0x8001010E));

    private static void FaultPhase(Checks checks, string output)
    {
        var folder = Path.Combine(output, "faults");
        Directory.CreateDirectory(folder);
        EngineListenerFaults(checks, folder);
        ScanStatusFaults(checks, folder);
        RouterFaults(checks, folder);
        TeamProposeFaults(checks, folder);
        ProfileFaults(checks, folder);
        PublishFaults(checks, folder);
        ClosePhase(checks, folder);

        var ran = new List<string>();
        checks.Add("F", "failing_close_step_does_not_skip_the_next", !UiHostErrorLog.Guard(folder, "fixture", () => throw WrongThread())
            && UiHostErrorLog.Guard(folder, "fixture", () => ran.Add("next")) && ran.Count == 1);

        var left = new Rectangle(0, 0, 1920, 1040);
        var right = new Rectangle(1920, 0, 1920, 1040);
        var window = new Rectangle(2500, 100, 1680, 788);
        checks.Add("F", "restored_window_stays_on_a_screen", BackgroundKeeper.OnScreen(window, [left, right]) == window.Location
            && BackgroundKeeper.OnScreen(window, [left]) == new Point(240, 100)
            && BackgroundKeeper.OnScreen(window with { X = -3000, Y = -900 }, [left]) == new Point(0, 0)
            && BackgroundKeeper.OnScreen(window with { Width = 2400, Height = 1300, X = 9000 }, [left]) == new Point(0, 0)
            && BackgroundKeeper.OnScreen(window, []) == window.Location);
    }

    private static void EngineListenerFaults(Checks checks, string folder)
    {
        var root = UiPaths.RepoRoot();
        foreach (var scenario in new[] { "ok", "hang" })
        {
            Process? child = null;
            var repo = Path.Combine(folder, "engine-repo");   // the fault log of this phase never goes to the user's folder
            var supervisor = new UiEngineSupervisor(repo, launch =>
            {
                var info = UiEngineSupervisor.NewStartInfo(root, Path.Combine(root, ".venv", "Scripts", "python.exe"));
                foreach (var argument in new[] { "-X", "utf8", Path.Combine(root, "tests", "fixtures", "ui", "fake_engine.py"), "--scenario", scenario })
                { info.ArgumentList.Add(argument); }
                UiEngineSupervisor.AddEngineArguments(info, launch);
                return info;
            }, limits: new UiEngineLimits(StartupTimeoutMs: 20_000, CooperativeGraceMs: 500, EmergencyGraceMs: 500, ExitDrainMs: 1_000),
                runsRoot: Path.Combine(repo, "dev_assets", "private", "ui", "runs-" + scenario));
            var seen = new List<string>();
            var failing = false;
            supervisor.Output += (_, _) => { if (failing) { throw WrongThread(); } };   // the page's WebView2 is gone
            supervisor.Output += (name, data) => seen.Add(name + ":" + ((string?)data["state"] ?? (string?)data["kind"]));
            var ended = new List<bool>();
            for (var round = 0; round < 2; round++)
            {
                failing = false;
                supervisor.Start("offline_replay", JsonNode.Parse("[{\"name\":\"Startup\",\"enabled\":true}]")!.AsArray(), null, null, folder);
                child = Field<Process>(Field<object>(supervisor, "_run")!, "<Process>k__BackingField");
                var pid = child?.Id;
                var watch = Stopwatch.StartNew();
                while (supervisor.Active && watch.ElapsedMilliseconds < 30_000)
                {
                    failing = true;
                    try { supervisor.Tick(); } catch (COMException) { }   // the panel timer goes on after a fault, too
                    if (scenario == "hang" && seen.Contains("run.update:running")) { supervisor.RequestStop("cooperative"); }
                    Thread.Sleep(30);
                }
                ended.Add(!supervisor.Active && pid is int id && Gone(id));
                seen.Clear();
            }
            checks.Add("F", $"engine_run_ends_when_the_page_fails:{scenario}", ended is [true, true], ended);
            supervisor.Dispose();
        }
    }

    private static void ScanStatusFaults(Checks checks, string folder)
    {
        var repo = Path.Combine(folder, "scan-repo");
        Directory.CreateDirectory(Path.Combine(repo, "ui", "game-assets"));
        var session = Path.Combine(folder, "scan-session.json");
        File.WriteAllText(session, "{}");
        var limits = new CardScanLimits(CooperativeGraceMs: 300, EmergencyWaitMs: 2_000);
        foreach (var child in new[] { "success", "stall-scan" })
        {
            var faulty = false;
            string? Blocker() => faulty ? throw WrongThread() : null;
            JsonObject Host() => faulty ? throw WrongThread() : new JsonObject { ["manual_click_seq"] = 1 };
            using var card = new UiCardScanSupervisor(repo, Blocker, () => session, _ => FakeWorker(repo, child), limits: limits, hostStatus: Host);
            using var book = new UiKnowhowScanSupervisor(repo, Blocker, () => session, _ => FakeWorker(repo, child), limits: limits, hostStatus: Host);
            foreach (var (name, start, tick, stop, active) in new (string, Func<string?>, Action, Func<bool>, Func<bool>)[]
            {
                ("card_scan", () => card.Start(), card.Tick, card.RequestStop, () => card.Active),
                ("knowhow_scan", () => book.Start("scan"), book.Tick, book.RequestStop, () => book.Active),
            })
            {
                faulty = false;
                var refusal = start();
                faulty = true;
                if (child == "stall-scan") { stop(); }
                string? fault = null;
                var watch = Stopwatch.StartNew();
                while (active() && watch.ElapsedMilliseconds < 15_000)
                {
                    try { tick(); } catch (Exception exception) { fault = exception.GetType().Name; }
                    Thread.Sleep(30);
                }
                checks.Add("F", $"{name}_ends_when_the_status_fails:{child}", refusal is null && !active() && fault is null, new { refusal, fault });
            }
        }
    }

    private sealed class FailingScan : IUiCardScan
    {
        public bool Active => false;
        public JsonObject Status() => throw WrongThread();
        public string? Start(CardScanRequest? request = null) => null;
        public bool RequestStop() => false;
        public void Tick() => throw WrongThread();
        public event Action<string, JsonObject>? Output { add { } remove { } }
    }

    private static void RouterFaults(Checks checks, string folder)
    {
        var schema = UiTaskSchema.LoadFromUiFolder(UiPaths.OutputUiFolder());
        var statuses = new List<JsonObject>();
        var faults = new List<string>();
        var stored = 0;
        var router = new UiMessageRouter(UiProtocol.LoadEmbedded(), schema, new UiProfileStore(Path.Combine(folder, "router.json"), schema),
            hostStatus: () => new JsonObject { ["connected"] = true }, cardScan: new FailingScan()) { Fault = (source, _) => faults.Add(source) };
        router.EventReady += json =>
        {
            var node = JsonNode.Parse(json)!;
            if ((string?)node["event"] == "status.update") { statuses.Add(node["data"]!.AsObject()); }
        };
        router.Storage = new UiStorage(Path.Combine(folder, "storage"), () => { stored++; return null; }, () => (true, 7), (_, _) => true);
        const string Home = "https://maa-ui.test/index.html";
        router.Handle(Home, "{\"v\":1,\"id\":\"f-1\",\"cmd\":\"status.subscribe\",\"params\":{\"enabled\":true}}");
        string? thrown = null;
        try { router.Tick(); router.Tick(); router.EmitStatus(); } catch (Exception exception) { thrown = exception.GetType().Name; }
        checks.Add("F", "one_failing_part_does_not_stop_the_tick", thrown is null && faults.Count(source => source == "card_scan.tick") == 2 && stored > 0, new { thrown, faults, stored });
        checks.Add("F", "one_failing_part_does_not_hide_the_status", statuses.Count >= 2 && statuses.All(status => (bool?)status["connected"] == true
            && !status.ContainsKey("card_scan") && status["storage"] is JsonObject), statuses.LastOrDefault()?.ToJsonString());
        var reply = router.Handle(Home, "{\"v\":1,\"id\":\"f-2\",\"cmd\":\"cards.scan.status\",\"params\":{}}");
        checks.Add("F", "failing_command_is_answered", reply is not null && (bool?)JsonNode.Parse(reply)!["ok"] == false
            && faults.Contains("panel.command.cards.scan.status"), reply);
    }

    private static void TeamProposeFaults(Checks checks, string folder)
    {
        var repo = Path.Combine(folder, "team-repo");
        Directory.CreateDirectory(Path.Combine(repo, "ui", "game-assets"));
        var profile = Path.Combine(folder, "team-profile.json");
        File.WriteAllText(profile, "{\"schema_version\":1,\"prefs\":{\"team_engine\":\"old\"}}");
        ProcessStartInfo Python(string code)
        {
            var info = UiEngineSupervisor.NewStartInfo(repo, Path.Combine(UiPaths.RepoRoot(), ".venv", "Scripts", "python.exe"));
            info.RedirectStandardInput = false;
            foreach (var argument in new[] { "-X", "utf8", "-c", code }) { info.ArgumentList.Add(argument); }
            return info;
        }

        // The process ends while the reader thread waits for the gate that this Poll already holds.
        JsonObject? status = null;
        string? started = "not_run";
        var window = new Thread(() =>
        {
            var propose = new UiTeamPropose(repo, () => profile, (_, _) => Python("import sys;print('{\"error\": \"lock_same_idol\"}');sys.exit(3)"), folder);
            var gate = Field<object>(propose, "_gate")!;
            lock (gate)
            {
                started = propose.Start("auto", "auto");
                Field<Process>(propose, "_process")!.WaitForExit(20_000);
                Thread.Sleep(300);
                propose.Poll();
            }
            var watch = Stopwatch.StartNew();
            while ((string?)propose.Status()["state"] == "running" && watch.ElapsedMilliseconds < 10_000) { propose.Poll(); Thread.Sleep(20); }
            status = propose.Status();
            propose.Dispose();
        }) { IsBackground = true };
        window.Start();
        var returned = window.Join(35_000);
        checks.Add("F", "ended_recommendation_never_blocks_the_window", returned && started is null && (string?)status?["state"] == "failed"
            && (string?)status["error"] == "lock_same_idol", new { returned, started, status = status?.ToJsonString() });

        var closing = new UiTeamPropose(repo, () => profile, (_, _) => Python("import time;time.sleep(60)"), folder);
        closing.Start("auto", "auto");
        var pid = Field<Process>(closing, "_process")!.Id;
        closing.Dispose();
        checks.Add("F", "closing_ends_a_running_recommendation", Gone(pid));
    }

    private static void ProfileFaults(Checks checks, string folder)
    {
        var schema = UiTaskSchema.LoadFromUiFolder(UiPaths.OutputUiFolder());
        JsonObject Owned(int count) => new()
        {
            ["schema_version"] = 1,
            ["prefs"] = new JsonObject
            {
                ["owned_cards"] = new JsonObject
                {
                    ["p"] = new JsonArray(),
                    ["s"] = new JsonArray(Enumerable.Range(0, count).Select(i => (JsonNode)$"20400{i:00000}").ToArray()),
                    ["details"] = new JsonObject(Enumerable.Range(0, count).Select(i => KeyValuePair.Create($"20400{i:00000}",
                        (JsonNode?)new JsonObject { ["level"] = 80, ["limit_break"] = 4 }))),
                },
            },
        };
        static int Cards(JsonObject profile) => (profile["prefs"]?["owned_cards"]?["details"] as JsonObject)?.Count ?? 0;
        foreach (var (name, bytes) in new (string, byte[])[]
        {
            ("empty", []), ("zeros", new byte[4096]), ("cut_off", "{\"schema_version\":1,\"prefs\":{\"owned"u8.ToArray()), ("not_an_object", "[]"u8.ToArray()),
        })
        {
            var faults = new List<string>();
            var store = new UiProfileStore(Path.Combine(folder, $"profile-{name}.json"), schema) { Fault = (source, _) => faults.Add(source) };
            store.Save(Owned(3));
            store.Save(Owned(4));
            File.WriteAllBytes(store.Path, bytes);
            var loaded = store.Load();
            store.Save(loaded);
            checks.Add("F", "damaged_profile_keeps_the_owned_cards:" + name, Cards(loaded) == 3 && Cards(store.Load()) == 3
                && File.ReadAllBytes(store.DamagedPath).SequenceEqual(bytes) && faults.Contains("profile.load"), new { cards = Cards(loaded), faults });
        }
        var locked = new UiProfileStore(Path.Combine(folder, "profile-locked.json"), schema);
        locked.Save(Owned(5));
        var hold = new FileStream(locked.Path, FileMode.Open, FileAccess.Read, FileShare.None);
        using var release = new System.Threading.Timer(_ => hold.Dispose(), null, 60, Timeout.Infinite);
        checks.Add("F", "briefly_locked_profile_is_read", Cards(locked.Load()) == 5 && !File.Exists(locked.DamagedPath));

        // 1,000 cards with Lv/凸 used to be the limit: everything above it was dropped without a message.
        var big = new UiProfileStore(Path.Combine(folder, "profile-big.json"), schema);
        long now = 0;
        var router = new UiMessageRouter(UiProtocol.LoadEmbedded(), schema, big, () => now);
        var request = new JsonObject { ["v"] = 1, ["id"] = "f-3", ["cmd"] = "profile.save", ["params"] = new JsonObject { ["profile"] = Owned(1900) } }.ToJsonString();
        var reply = router.Handle("https://maa-ui.test/index.html", request);
        checks.Add("F", "profile_with_1900_card_levels_is_kept", reply is not null && (bool?)JsonNode.Parse(reply)!["ok"] == true && Cards(big.Load()) == 1900,
            new { request.Length, reply, cards = Cards(big.Load()) });
    }

    private static void PublishFaults(Checks checks, string folder)
    {
        var repo = Path.Combine(folder, "publish-repo");
        var source = Path.Combine(repo, "ui", "game-assets");
        var target = Path.Combine(folder, "publish-target");
        Directory.CreateDirectory(Path.Combine(source, "cards"));
        Directory.CreateDirectory(Path.Combine(source, "items"));
        Directory.CreateDirectory(Path.Combine(target, "cards"));
        File.WriteAllText(Path.Combine(source, "manifest.json"), "{\"cards\":[{\"id\":\"2040000001\"}],\"p_cards\":[{\"id\":\"1040000001\"}],\"items\":[1],\"icons\":[1]}");
        File.WriteAllText(Path.Combine(source, "manifest.js"), "export default {}");
        File.WriteAllText(Path.Combine(source, "cards", "2040000001.png"), "new picture");
        File.WriteAllText(Path.Combine(source, "cards", "1040000001.png"), "new picture");
        var copy = Path.Combine(target, "cards", "2040000001.png");
        File.WriteAllText(copy, "old");
        using (new FileStream(copy, FileMode.Open, FileAccess.Read, FileShare.None))
        { using var interrupted = new UiCardLibrary(repo, outputGameAssets: target); }
        using var next = new UiCardLibrary(repo, outputGameAssets: target);
        checks.Add("F", "interrupted_picture_copy_is_repeated", File.ReadAllText(copy) == "new picture" && File.Exists(Path.Combine(target, "manifest.json")),
            File.ReadAllText(copy));
    }

    private static T? Field<T>(object owner, string name) where T : class =>
        owner.GetType().GetField(name, BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public)?.GetValue(owner) as T;

    private static bool Gone(int pid)
    {
        for (var i = 0; i < 60; i++)
        {
            try { using var process = Process.GetProcessById(pid); if (process.HasExited) { return true; } }
            catch (Exception exception) when (exception is ArgumentException or InvalidOperationException) { return true; }
            Thread.Sleep(50);
        }
        return false;
    }
}
