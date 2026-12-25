using System.Diagnostics;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>--self-test-ui phase F: closing with work active, a page loaded again beside a run, and screenshots that never
/// come. Own child processes and folders only.</summary>
internal static partial class UiSelfTest
{
    private static void ClosePhase(Checks checks, string folder)
    {
        CloseGateRules(checks);
        CloseWithRun(checks, folder);
        CloseWithScan(checks, folder);
        CaptureDeadlineRules(checks);
    }

    private static void CloseGateRules(Checks checks)
    {
        long now = 0;
        var log = new List<string>();
        var busy = true;
        UiCloseGate New() { log.Clear(); busy = true; now = 0; return new(() => busy, () => log.Add("stop"), () => log.Add("kill"), () => log.Add("close"), () => now, 1_000, 500); }

        var gate = New();
        busy = false;
        checks.Add("F", "idle_window_closes_at_once", !gate.Hold(CloseReason.UserClosing) && !gate.Closing && log.Count == 0, log);

        gate = New();
        var held = gate.Hold(CloseReason.UserClosing) && gate.Hold(CloseReason.UserClosing);   // pressed twice
        now = 900; gate.Tick();
        var waited = log.SequenceEqual(["stop"]);
        busy = false; gate.Tick(); gate.Tick();
        checks.Add("F", "close_waits_for_the_run_then_closes_once", held && waited && log.SequenceEqual(["stop", "close"]) && !gate.Hold(CloseReason.UserClosing), log.ToList());

        gate = New();
        gate.Hold(CloseReason.UserClosing);
        now = 1_000; gate.Tick();
        now = 1_400; gate.Tick();
        var ended = log.SequenceEqual(["stop", "kill"]);
        now = 1_500; gate.Tick();
        checks.Add("F", "close_is_bounded_when_nothing_ends", ended && log.SequenceEqual(["stop", "kill", "close"]) && !gate.Hold(CloseReason.UserClosing), log.ToList());

        gate = New();
        var free = !gate.Hold(CloseReason.WindowsShutDown) && log.Count == 0;   // Windows asks: nothing ends yet
        gate.Closed(); gate.Closed();
        checks.Add("F", "windows_shutdown_is_not_held", free && log.SequenceEqual(["stop", "kill"]), log.ToList());

        gate = New();
        gate.Hold(CloseReason.WindowsShutDown);   // and is then cancelled: work goes on, a later 关闭 waits as usual
        var untouched = !gate.Closing && log.Count == 0;
        var waits = gate.Hold(CloseReason.UserClosing) && log.SequenceEqual(["stop"]);
        busy = false; gate.Tick(); gate.Closed();
        checks.Add("F", "cancelled_shutdown_changes_nothing", untouched && waits && log.SequenceEqual(["stop", "close"]), log.ToList());

        gate = New();
        gate.Hold(CloseReason.UserClosing);
        gate.Hold(CloseReason.WindowsShutDown);   // cancelled while 关闭 was already waiting: it still closes by itself
        busy = false; gate.Tick();
        checks.Add("F", "cancelled_shutdown_keeps_a_requested_close", log.SequenceEqual(["stop", "close"]), log.ToList());
    }

    private static UiEngineSupervisor FakeEngine(string repo, string scenario, string runs)
    {
        var root = UiPaths.RepoRoot();
        return new UiEngineSupervisor(repo, launch =>
        {
            var info = UiEngineSupervisor.NewStartInfo(root, Path.Combine(root, ".venv", "Scripts", "python.exe"));
            foreach (var argument in new[] { "-X", "utf8", Path.Combine(root, "tests", "fixtures", "ui", "fake_engine.py"), "--scenario", scenario })
            { info.ArgumentList.Add(argument); }
            UiEngineSupervisor.AddEngineArguments(info, launch);
            return info;
        }, limits: new UiEngineLimits(ExitDrainMs: 1_000), runsRoot: Path.Combine(repo, "dev_assets", "private", "ui", runs));
    }

    private static void CloseWithRun(Checks checks, string folder)
    {
        var repo = Path.Combine(folder, "close-repo");
        // The task that was cut short stays 结果不确定 either way; only the one that never answers is killed.
        foreach (var (scenario, killed) in new[] { ("stop", false), ("hang", true) })
        {
            using var engine = FakeEngine(repo, scenario, "close-" + scenario);
            var schema = UiTaskSchema.LoadFromUiFolder(UiPaths.OutputUiFolder());
            var router = new UiMessageRouter(UiProtocol.LoadEmbedded(), schema, new UiProfileStore(Path.Combine(folder, "close-profile.json"), schema),
                hostStatus: () => new JsonObject { ["connected"] = true }, engine: engine);
            JsonObject? status = null;
            router.EventReady += json => { var node = JsonNode.Parse(json)!; if ((string?)node["event"] == "status.update") { status = node["data"]!.AsObject(); } };
            const string Home = "https://maa-ui.test/index.html";
            engine.Start("offline_replay", JsonNode.Parse("[{\"name\":\"Startup\",\"enabled\":true},{\"name\":\"Shop\",\"enabled\":true}]")!.AsArray(), null, null, folder);
            var pid = Field<Process>(Field<object>(engine, "_run")!, "<Process>k__BackingField")!.Id;
            var watch = Stopwatch.StartNew();
            while ((string?)engine.Current()?["tasks"]?[0]?["status"] != "running" && watch.ElapsedMilliseconds < 20_000) { engine.Tick(); Thread.Sleep(20); }
            // A page that is loaded again subscribes and gets the whole run with the first status.
            router.Handle(Home, "{\"v\":1,\"id\":\"c-1\",\"cmd\":\"status.subscribe\",\"params\":{\"enabled\":true}}");
            var current = status?["engine_run"] as JsonObject;
            checks.Add("F", "loaded_page_gets_the_active_run:" + scenario, (string?)current?["run_id"] == engine.ActiveRunId && (bool?)current?["stopping"] == false
                && current?["tasks"] is JsonArray { Count: 2 } rows && (string?)rows[0]!["status"] == "running" && (string?)rows[1]!["status"] == "pending", current?.ToJsonString());

            var closed = false;
            var gate = new UiCloseGate(() => engine.Active, () => { router.Closing = true; engine.RequestStop("cooperative"); }, engine.End, () => closed = true,
                stopMs: scenario == "hang" ? 600 : 15_000);
            var held = gate.Hold(CloseReason.UserClosing);
            var stopping = (bool?)engine.Current()?["stopping"];
            var reply = router.Handle(Home, "{\"v\":1,\"id\":\"c-2\",\"cmd\":\"knowhow.scan.start\",\"params\":{\"confirmed\":true,\"mode\":\"scan\"}}");
            watch.Restart();
            long longest = 0;
            while (!closed && watch.ElapsedMilliseconds < 20_000)
            {
                var step = Stopwatch.StartNew();
                engine.Tick(); gate.Tick();
                longest = Math.Max(longest, step.ElapsedMilliseconds);
                Thread.Sleep(20);
            }
            checks.Add("F", "closing_ends_the_run_with_the_window_alive:" + scenario, held && stopping == true && closed && !engine.Active && Gone(pid) && longest < 1_500
                && (bool?)engine.History[0]["killed"] == killed && (bool?)engine.History[0]["events_complete"] == !killed && engine.Current() is null,
                new { held, stopping, closed, longest, ms = watch.ElapsedMilliseconds, record = engine.History.FirstOrDefault()?.ToJsonString() });
            checks.Add("F", "nothing_starts_while_closing:" + scenario, reply?.Contains("正在关闭") == true, reply);
        }
    }

    private static void CloseWithScan(Checks checks, string folder)
    {
        var repo = Path.Combine(folder, "close-scan-repo");
        Directory.CreateDirectory(Path.Combine(repo, "ui", "game-assets"));
        var session = Path.Combine(folder, "close-scan-session.json");
        File.WriteAllText(session, "{}");
        using var card = new UiCardScanSupervisor(repo, () => null, () => session, _ => FakeWorker(repo, "stall-scan"));
        using var book = new UiKnowhowScanSupervisor(repo, () => null, () => session, _ => FakeWorker(repo, "stall-scan"));
        foreach (var (name, start, tick, stop, end, active) in new (string, Func<string?>, Action, Func<bool>, Action, Func<bool>)[]
        {
            ("card_scan", () => card.Start(), card.Tick, card.RequestStop, card.End, () => card.Active),
            ("knowhow_scan", () => book.Start("scan"), book.Tick, book.RequestStop, book.End, () => book.Active),
        })
        {
            var refusal = start();
            var closed = false;
            var gate = new UiCloseGate(active, () => stop(), end, () => closed = true, stopMs: 600);
            var held = gate.Hold(CloseReason.UserClosing);
            var watch = Stopwatch.StartNew();
            while (!closed && watch.ElapsedMilliseconds < 15_000) { tick(); gate.Tick(); Thread.Sleep(20); }
            checks.Add("F", "closing_ends_a_scan_that_does_not_stop:" + name, refusal is null && held && closed && !active() && watch.ElapsedMilliseconds < 8_000,
                new { refusal, held, closed, ms = watch.ElapsedMilliseconds });
        }
    }

    private static void CaptureDeadlineRules(Checks checks)
    {
        // Off the window thread's context: the test thread does not pump messages.
        var result = Task.Run(async () =>
        {
            static async Task<string> Try(Task<byte[]> capture)
            { try { return "ok:" + (await capture).Length; } catch (TimeoutException) { return "timeout"; } }
            Task Quick(Stream stream) { stream.WriteByte(1); return Task.Delay(60); }

            var deadline = new CaptureDeadline(400, 1_000);
            var overlap = await Task.WhenAll(Try(deadline.Take(Quick)), Try(deadline.Take(Quick)), Try(deadline.Take(Quick)));

            var hung = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var started = 0;
            Task Hang(Stream stream) { started++; return hung.Task; }
            var watch = Stopwatch.StartNew();
            var first = await Try(deadline.Take(Hang));
            var firstMs = watch.ElapsedMilliseconds;
            var second = await Try(deadline.Take(Hang));   // waits for the late one, opens no further capture
            var opened = started;
            _ = Task.Delay(100).ContinueWith(_ => hung.SetResult());
            var after = await Try(deadline.Take(Quick));    // the page answers again: the same request succeeds

            var dead = new CaptureDeadline(200, 500);
            await Try(dead.Take(_ => new TaskCompletionSource().Task));
            await Task.Delay(500);
            var given = await Try(dead.Take(Quick));
            return new { overlap, first, firstMs, second, opened, after, given };
        }).GetAwaiter().GetResult();
        checks.Add("F", "overlapping_captures_are_not_refused", result.overlap.All(item => item == "ok:1"), result);
        checks.Add("F", "hung_capture_fails_in_time_and_opens_no_more", result is { first: "timeout", second: "timeout", opened: 1, firstMs: < 2_000 }, result);
        checks.Add("F", "capture_works_again_after_a_hang", result is { after: "ok:1", given: "ok:1" }, result);
    }
}
