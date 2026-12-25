using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost;

/// <summary>
/// 283 Stage 半自动 part of --self-test-translation: the highlight layer (visible, click-through, beside the translation
/// layer, hides), the colour precheck, the saved box switch, overrides.json, and the event-driven watch supervisor (idle
/// = no capture; a click = one precheck; frames only inside a window) against a stand-in worker (a PowerShell script
/// speaking from a canned script; it never decodes the frames).
/// Canned frames only: no game, no capture, no input, no network.
/// </summary>
internal static class Stage283SelfTest
{
    [DllImport("user32.dll")] private static extern IntPtr WindowFromPoint(Point point);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll", EntryPoint = "GetWindowLongPtrW")] private static extern IntPtr GetWindowLongPtr(IntPtr window, int index);

    internal static void Run(Form host, Rectangle canvas, Dictionary<string, bool> checks, byte[] patchPng)
    {
        var hit = new Point(canvas.Left + canvas.Width / 2, canvas.Top + canvas.Height / 2);
        var previous = WindowFromPoint(hit);
        using (var layer = new Stage283OverlayWindow(host.Handle))
        using (var translation = new TranslationOverlayWindow(host.Handle))
        using (var patch = new TranslationPatch(new Rectangle(40, 30, 40, 20), patchPng))
        {
            // A box over the middle of the game (the hit point) must not catch the click.
            layer.Show(canvas, [new Rectangle(540, 260, 200, 200)]);
            Application.DoEvents();
            checks["s283_overlay_visible"] = IsWindowVisible(layer.Handle) && layer.Visible;
            checks["s283_overlay_passes_hit_to_host"] = previous == host.Handle && WindowFromPoint(hit) == previous;
            // Independent of other windows on the desktop: layered, transparent to hit-testing, never activated.
            var style = (long)GetWindowLongPtr(layer.Handle, -20);   // GWL_EXSTYLE
            checks["s283_overlay_style_click_through"] = (style & 0x08080020) == 0x08080020;   // NOACTIVATE | LAYERED | TRANSPARENT
            translation.Show(canvas, [patch]);
            layer.Raise();
            Pump(() => false, 200);
            checks["s283_overlay_beside_translation_layer"] = IsWindowVisible(layer.Handle) && IsWindowVisible(translation.Handle)
                && WindowFromPoint(hit) == previous;
            layer.Show(new Rectangle(canvas.Location, HostGuard.Canvas), [new Rectangle(0, 0, 1280, 720), new Rectangle(10, 10, 60, 90)]);
            checks["s283_overlay_redraws_at_new_size"] = IsWindowVisible(layer.Handle);
            layer.Hide();
            translation.Hide();
            checks["s283_overlay_hides"] = !IsWindowVisible(layer.Handle) && !layer.Visible;
        }

        var battle = BattleFrame();
        var plain = Flat(120);
        checks["s283_precheck_battle"] = Stage283Precheck.Screen(new TranslationFrame([], battle)) == "battle";
        checks["s283_precheck_plain_is_off"] = Stage283Precheck.Screen(new TranslationFrame([], plain)) is null;
        var boxes = Stage283Watch.ReadHighlights(JsonNode.Parse(
            "{\"advice\":{\"highlight\":[[100,500,120,160],[1200,700,200,200],[1,2,3],\"x\",[-50,-50,10,10]]}}")!.AsObject());
        // Markers: the card's x (inset), capped width, a fixed height under the hand whatever the card's y; clipped.
        const int top = Stage283Watch.MarkerTop, tall = Stage283Watch.MarkerHeight, inset = Stage283Watch.MarkerInset;
        checks["s283_highlights_clipped_and_checked"] = boxes.Length == 2
            && boxes[0] == new Rectangle(100 + inset, top, Math.Min(Stage283Watch.MarkerMaxWidth, 120 - inset * 2), tall)
            && boxes[1] == new Rectangle(1200 + inset, top, 1280 - 1200 - inset, tall);
        PrefsChecks(checks);
        CaptureChecks(checks);
        SamplerChecks(checks);
        WatchChecks(host, canvas, checks, battle, plain);
    }

    /// <summary>A page that never answers a capture: no frame after the limit, no second capture meanwhile, then normal again.</summary>
    private static void CaptureChecks(Dictionary<string, bool> checks)
    {
        var started = 0;
        var open = new TaskCompletionSource();
        var answers = false;
        var capture = new BoundedCapture(stream => { started++; stream.WriteByte(7); return answers ? Task.CompletedTask : open.Task; }, 200);
        var first = capture.Take();
        Pump(() => first.IsCompleted, 3000);
        var second = capture.Take();
        checks["capture_without_answer_gives_up"] = first.IsCompletedSuccessfully && first.Result is null
            && second.IsCompletedSuccessfully && second.Result is null && started == 1;
        open.SetResult();
        answers = true;
        var third = capture.Take();
        Pump(() => third.IsCompleted, 3000);
        checks["capture_works_again_after_late_answer"] = third.IsCompletedSuccessfully && third.Result is [7] && started == 2;
    }

    private static void SamplerChecks(Dictionary<string, bool> checks)
    {
        using var entered = new ManualResetEventSlim();
        using var release = new ManualResetEventSlim();
        using var sampler = new TranslationSampler((_, _, _) => { entered.Set(); release.Wait(); return false; });
        var sample = Task.Run(() => sampler.Sample(IntPtr.Zero, HostGuard.Canvas, new Rectangle(Point.Empty, HostGuard.Canvas)));
        Task? disposal = null;
        try
        {
            var printing = entered.Wait(3000);
            disposal = Task.Run(sampler.Dispose);
            checks["translation_sampler_dispose_does_not_wait_for_print"] = printing && disposal.Wait(200);
        }
        finally { release.Set(); }
        checks["translation_sampler_finishes_after_dispose_and_stays_closed"] = disposal?.Wait(3000) == true && sample.Wait(3000) && sample.Result is null
            && sampler.Sample(IntPtr.Zero, HostGuard.Canvas, new Rectangle(Point.Empty, HostGuard.Canvas)) is null;
    }

    /// <summary>The 高亮框 switch: default on, saved and restored (stage283_highlight); an invalid value is the default.</summary>
    private static void PrefsChecks(Dictionary<string, bool> checks)
    {
        var folder = Path.Combine(SelectionLoopBudget.Root(), "dev_assets", "private", "ui-selftest");
        Directory.CreateDirectory(folder);
        var path = Path.Combine(folder, "stage283.host-window.json");
        File.Delete(path);
        checks["s283_overlay_pref_default_on"] = Ui.UiHostPrefs.Default.Stage283Overlay && Ui.UiHostPrefs.Load(path).Stage283Overlay;
        var off = Ui.UiHostPrefs.Default with { Stage283Overlay = false };
        checks["s283_overlay_pref_saved_off"] = off.Save(path) && !Ui.UiHostPrefs.Load(path).Stage283Overlay
            && File.ReadAllText(path).Contains("\"stage283_highlight\":false", StringComparison.Ordinal);
        // the old default-off key no longer turns the boxes off
        File.WriteAllText(path, "{\"width\": 1700, \"height\": 800, \"stage283_overlay\": false, \"stage283_highlight\": \"yes\"}");
        checks["s283_overlay_pref_invalid_default"] = Ui.UiHostPrefs.Load(path).Stage283Overlay;
        File.Delete(path);
    }

    private static void WatchChecks(Form host, Rectangle canvas, Dictionary<string, bool> checks, byte[] battle, byte[] plain)
    {
        var root = Path.Combine(SelectionLoopBudget.Root(), "dev_assets", "private", "ui-selftest", "stage283-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        // The real command line: fixed arguments, the repository's .venv Python; refused when it is missing.
        var noPython = new Stage283Watch(host.Handle, () => canvas, () => Task.FromResult<TranslationFrame?>(new TranslationFrame([], battle)),
            () => Task.FromResult<byte[]?>([1]), () => false, root: root, timings: Fast());
        noPython.SetWatching(true);
        Pump(() => noPython.WorkerState == Stage283Watch.Failed, 2000);
        checks["s283_missing_python_refused"] = noPython.WorkerState == Stage283Watch.Failed && noPython.Error == "python_env_missing"
            && noPython.Starts == 0;
        noPython.Dispose();
        var fakePython = Path.Combine(root, ".venv", "Scripts", "python.exe");
        Directory.CreateDirectory(Path.GetDirectoryName(fakePython)!);
        File.WriteAllText(fakePython, "never executed");
        using (var fixedCommand = new Stage283Watch(host.Handle, () => canvas, () => Task.FromResult<TranslationFrame?>(null),
            () => Task.FromResult<byte[]?>(null), () => false, root: root))
        {
            var info = fixedCommand.DefaultCommand();
            checks["s283_fixed_worker_command"] = info.FileName == fakePython && info.WorkingDirectory == root && info.CreateNoWindow
                && !info.UseShellExecute && info.RedirectStandardInput && info.RedirectStandardOutput && info.RedirectStandardError
                && info.ArgumentList.SequenceEqual(new[] { "-X", "utf8", "tools/stage283_watch_worker.py", "--stdio" });
        }

        var hit = new Point(canvas.Left + canvas.Width / 2, canvas.Top + canvas.Height / 2);
        var previous = WindowFromPoint(hit);
        var inside = State(true, "battle_lesson", highlight: true);
        var outside = State(false, "unknown", highlight: false);
        var current = plain;
        var seq = 0;
        var samples = 0;
        var still = false;
        var runActive = false;
        var viewportOn = true;
        Task<TranslationFrame?> Sample()
        {
            samples++;
            var pixels = (byte[])current.Clone();
            pixels[0] = still ? (byte)0 : (byte)(1 + ++seq % 250);   // a new screen per sample unless still
            return Task.FromResult<TranslationFrame?>(new TranslationFrame([], pixels));
        }
        Rectangle? View() => viewportOn ? canvas : null;
        var log = Path.Combine(root, "worker.log");
        var script = Array.Empty<string>();
        Stage283Watch Make(string name, string[] fixedScript, Stage283Watch.Timings? timings = null, Func<string, bool>? route = null) =>
            new(host.Handle, View, Sample, () => Task.FromResult<byte[]?>([137, 80, 78, 71]), () => runActive,
                () => StandIn(root, name, fixedScript.Length != 0 ? fixedScript : script, log), root, timings ?? Fast(), route);
        // Waits until nothing is pending (the timer stops), then a little longer.
        void Settle(Stage283Watch w, int timeoutMs = 20000) { Pump(() => !w.TimerRunning, timeoutMs); Pump(() => false, 150); }

        string[] stay = [Ready(), inside];   // in 283 Stage on every frame
        string[] leave = [Ready(), inside, inside, outside];   // two 283 frames, then outside on every frame
        script = stay;
        using (var watch = Make("normal", []))
        {
            // A listener that always fails (the panel status) never stops the watch: every check below runs with it.
            watch.Changed += () => throw new System.Runtime.InteropServices.COMException("listener", unchecked((int)0x8001010E));
            // Idle: no trigger, no timer, no capture.
            Pump(() => false, 400);
            checks["s283_idle_no_capture"] = samples == 0 && !watch.TimerRunning && watch.Starts == 0 && (string?)watch.Status()["worker"] == "off";
            // Clicks on a non-283 screen: one debounced precheck, no Python, back to sleep.
            watch.Click();
            watch.Click();
            Settle(watch);
            checks["s283_click_one_precheck_miss"] = watch.Prechecks == 1 && samples == 1 && watch.Starts == 0 && !watch.TimerRunning;
            // A click on the battle screen: the precheck hits, the worker starts and the window's frames are answered.
            current = battle;
            watch.Click();
            Pump(() => watch.WorkerState == Stage283Watch.Running && watch.LastState is not null, 20000);
            var status = watch.Status();
            checks["s283_click_hit_starts_worker"] = watch.Prechecks == 2 && watch.Starts == 1 && (string?)status["worker"] == "running"
                && (string?)status["screen"] == "battle_lesson" && (bool?)status["in_stage283"] == true
                && (int?)status["battle"]?["turn"] == 2 && (string?)status["advice"]?["role"] == "full_house"
                && (int?)status["override_rev"] == 0 && (bool?)status["overlay"] == false && status["ball"] is null;
            checks["s283_overlay_off_by_default"] = !watch.OverlayShown;
            // The window ends: no more samples or frames on a quiet screen.
            Settle(watch);
            var sent = watch.FramesSent;
            var sampled = samples;
            Pump(() => false, 400);
            checks["s283_window_ends_no_frames"] = watch.FramesSent == sent && samples == sampled && !watch.TimerRunning
                && sent is >= 1 and <= 3 && watch.WorkerState == Stage283Watch.Running;
            // A still screen: one window reads the new still page once, the next window sends nothing.
            still = true;
            watch.Click();
            Settle(watch);
            var afterFirst = watch.FramesSent;
            sampled = samples;
            watch.Click();
            Settle(watch);
            checks["s283_still_screen_sends_nothing"] = afterFirst == sent + 1 && watch.FramesSent == afterFirst && samples > sampled;
            // A correction: the same still screen is read once more so the worker echoes the new rev.
            watch.Reread();
            Settle(watch);
            checks["s283_override_rereads_screen"] = watch.FramesSent == afterFirst + 1;
            watch.SetOverlay(true);
            Pump(() => watch.OverlayShown, 3000);
            checks["s283_overlay_follows_advice"] = watch.OverlayShown && watch.Highlights.Count == 2 && watch.Overlay is { Visible: true };
            checks["s283_watch_overlay_passes_hit_to_host"] = previous == host.Handle && WindowFromPoint(hit) == host.Handle;
            still = false;
            // A Maa run starts (the host's run edge): the idle worker exits at once; clicks and routes capture nothing.
            runActive = true;
            sent = watch.FramesSent;
            sampled = samples;
            watch.RunStarted();
            var stoppedAtOnce = watch.WorkerState == Stage283Watch.Off && watch.LastState is null;
            watch.Click();
            watch.RouteChanged("https://example.invalid/run");
            Pump(() => false, 400);
            checks["s283_run_stops_worker_and_frames"] = stoppedAtOnce && watch.WorkerState == Stage283Watch.Off && watch.FramesSent == sent
                && samples == sampled && !watch.OverlayShown && !watch.TimerRunning;
            runActive = false;
            viewportOn = false;
            watch.Click();
            Settle(watch);
            checks["s283_hidden_game_starts_nothing"] = watch.Starts == 1 && samples == sampled;
            viewportOn = true;
            // Back in 283 Stage, then outside: windows whose answers all say outside end the worker.
            script = leave;
            watch.Click();
            Pump(() => watch.Starts == 2 && watch.WorkerState == Stage283Watch.Running, 20000);
            for (var i = 0; i < 8 && watch.WorkerState != Stage283Watch.Off; i++)
            {
                Settle(watch);
                if (watch.WorkerState == Stage283Watch.Off) { break; }
                watch.Click();
            }
            checks["s283_outside_windows_stop_worker"] = watch.Starts == 2 && watch.WorkerState == Stage283Watch.Off
                && watch.LastState is null && !watch.OverlayShown && !watch.TimerRunning;
            Pump(() => File.Exists(log) && File.ReadAllText(log).Split("bye").Length > 2, 3000);
            checks["s283_worker_asked_to_exit"] = File.ReadAllText(log).Split("bye").Length > 2;
            // Right after that the click probe waits: no capture, no restart.
            var prechecks = watch.Prechecks;
            watch.Click();
            Settle(watch);
            checks["s283_no_restart_loop"] = watch.Starts == 2 && watch.Prechecks == prechecks;
            // Opening the view is the explicit trigger: the worker starts without a precheck.
            script = stay;
            watch.SetWatching(true);
            Pump(() => watch.Starts == 3 && watch.WorkerState == Stage283Watch.Running, 20000);
            checks["s283_view_request_starts_worker"] = watch.Starts == 3 && watch.Prechecks == prechecks && (bool?)watch.Status()["watching"] == true;
            Settle(watch);
            watch.SetWatching(false);
            checks["s283_leaving_view_keeps_worker"] = watch.WorkerState == Stage283Watch.Running && (bool?)watch.Status()["watching"] == false;
            // 紧急停止: clicks do nothing until the panel asks again.
            checks["s283_emergency_stop_accepted"] = watch.Stop() && watch.WorkerState == Stage283Watch.Off;
            sampled = samples;
            watch.Click();
            Pump(() => false, 400);
            checks["s283_emergency_stop_holds"] = watch.Starts == 3 && samples == sampled && (bool?)watch.Status()["suspended"] == true;
            watch.SetWatching(true);
            Pump(() => watch.Starts == 4 && watch.WorkerState == Stage283Watch.Running, 20000);
            checks["s283_resume_after_request"] = watch.Starts == 4 && (bool?)watch.Status()["suspended"] == false;
            Settle(watch);
        }

        // A false hit: the worker never sees 283 Stage, one outside window ends it.
        current = battle;
        using (var watch = Make("false-hit", [Ready(), outside]))
        {
            watch.Click();
            Pump(() => watch.Starts == 1, 20000);
            Pump(() => watch.Starts == 1 && watch.WorkerState == Stage283Watch.Off && !watch.TimerRunning, 20000);
            checks["s283_false_hit_sleeps_after_one_window"] = watch.Starts == 1 && watch.WorkerState == Stage283Watch.Off && watch.Windows == 1;
        }

        // Route changes: without a matcher an idle watcher captures nothing; with one, the route starts and ends it.
        using (var watch = Make("route-none", []))
        {
            samples = 0;
            watch.RouteChanged("https://example.invalid/stage283");
            Pump(() => false, 300);
            checks["s283_route_without_matcher_idle"] = samples == 0 && watch.Starts == 0 && !watch.TimerRunning;
        }
        using (var watch = Make("route", [], route: uri => uri.Contains("/stage283", StringComparison.Ordinal)))
        {
            watch.RouteChanged("https://example.invalid/stage283/battle");
            Pump(() => watch.WorkerState == Stage283Watch.Running && watch.LastState is not null, 20000);
            checks["s283_route_match_starts_worker"] = watch.Starts == 1 && watch.Prechecks == 0;
            Settle(watch);
            watch.RouteChanged("https://example.invalid/home");
            checks["s283_route_leave_stops_worker"] = watch.WorkerState == Stage283Watch.Off && watch.LastState is null;
        }

        using (var watch = Make("fatal", [new JsonObject { ["type"] = "fatal", ["reason"] = "models missing" }.ToJsonString()]))
        {
            watch.SetWatching(true);
            Pump(() => watch.WorkerState == Stage283Watch.Failed, 20000);
            watch.Click();
            Pump(() => false, 300);
            checks["s283_fatal_reported_and_waits"] = watch.WorkerState == Stage283Watch.Failed && watch.Error == "fatal"
                && (string?)watch.Status()["fatal_reason"] == "models missing" && watch.Starts == 1;
        }

        var junk = string.Join("\\n", Enumerable.Repeat("junk", Stage283Watch.MaxSkippedLines + 1));
        using (var watch = Make("malformed", [Ready(), "garbage\\n" + inside, junk]))
        {
            watch.SetWatching(true);
            Pump(() => watch.WorkerState == Stage283Watch.Failed, 20000);
            var accepted = watch.SkippedLines >= Stage283Watch.MaxSkippedLines + 2 && watch.FramesSent == 2;
            Pump(() => false, 300);
            checks["s283_stray_line_skipped_then_malformed_fails"] = accepted && watch.Error == "malformed" && watch.Starts == 1;
        }

        using (var watch = Make("silent", [Ready(), "!silent"], Fast() with { FrameTimeoutMs = 1500 }))
        {
            watch.SetWatching(true);
            Pump(() => watch.WorkerState == Stage283Watch.Failed, 20000);
            checks["s283_frame_timeout_fails"] = watch.Error == "frame_timeout" && watch.Starts == 1;
        }
        using (var watch = Make("no-ready", ["!silent"], Fast() with { ReadyMs = 1500 }))
        {
            watch.SetWatching(true);
            Pump(() => watch.WorkerState == Stage283Watch.Failed, 20000);
            checks["s283_ready_timeout_fails"] = watch.Error == "ready_timeout";
        }
        using (var watch = Make("exit", [Ready(), "!exit"]))
        {
            watch.SetWatching(true);
            Pump(() => watch.WorkerState == Stage283Watch.Failed, 20000);
            Pump(() => false, 300);
            checks["s283_crash_fails_without_restart"] = watch.Error == "exited" && watch.Starts == 1;
        }
        using (var watch = Make("old-protocol", [new JsonObject { ["type"] = "ready", ["protocol"] = 2 }.ToJsonString()]))
        {
            watch.SetWatching(true);
            Pump(() => watch.WorkerState == Stage283Watch.Failed, 20000);
            checks["s283_other_protocol_refused"] = watch.Error == "protocol";
        }
        // Delayed answers cannot restore the prior page, hand or correction after a newer observation trigger.
        foreach (var trigger in new[] { "navigation", "click", "reread" })
        {
            var delayedLog = Path.Combine(root, "delayed-" + trigger + ".log");
            using var watch = new Stage283Watch(host.Handle, View, Sample, () => Task.FromResult<byte[]?>([1]), () => false,
                () => StandIn(root, "delayed-" + trigger, [Ready(), inside, "!delay:" + State(true, "stale", true), outside], delayedLog), root, Fast());
            watch.SetWatching(true);
            Pump(() => watch.LastState is not null, 20000);
            Settle(watch);
            watch.Reread();
            Pump(() => File.Exists(delayedLog) && File.ReadAllText(delayedLog).Contains("delay"), 10000);
            var stale = false;
            watch.Changed += () => stale |= (string?)watch.LastState?["screen"] == "stale";
            if (trigger == "navigation") { watch.RouteChanged("https://example.invalid/new"); }
            else if (trigger == "click") { watch.Click(); }
            else { watch.Reread(); }
            var cleared = trigger == "click" || watch.LastState is null;
            Settle(watch);
            checks["s283_stale_reply_dropped_after_" + trigger] = cleared && !stale && watch.FramesSent >= 3;
        }

        // Sampling and PNG capture can also await across a newer trigger, before the worker receives anything.
        foreach (var boundary in new[] { "sample", "png" })
        foreach (var trigger in new[] { "navigation", "click", "reread", "stop" })
        {
            var sampleGate = new TaskCompletionSource<TranslationFrame?>(TaskCreationOptions.RunContinuationsAsynchronously);
            var pngGate = new TaskCompletionSource<byte[]?>(TaskCreationOptions.RunContinuationsAsynchronously);
            var armed = false;
            var held = false;
            var freshSamples = 0;
            var prematureCapture = false;
            Task<TranslationFrame?> DelayedSample()
            {
                if (armed && !held && boundary == "sample") { held = true; return sampleGate.Task; }
                if (held) { freshSamples++; }
                return Sample();
            }
            Task<byte[]?> DelayedPng()
            {
                if (armed && !held && boundary == "png") { held = true; return pngGate.Task; }
                if (held && boundary == "sample" && freshSamples < 2) { prematureCapture = true; }
                return Task.FromResult<byte[]?>([1]);
            }
            using var watch = new Stage283Watch(host.Handle, View, DelayedSample, DelayedPng, () => false,
                () => StandIn(root, boundary + "-" + trigger, [Ready(), inside], log), root, Fast());
            watch.SetWatching(true);
            Settle(watch);
            var sentBefore = watch.FramesSent;
            armed = true;
            watch.Reread();
            Pump(() => held, 10000);
            if (trigger == "navigation") { watch.RouteChanged("https://example.invalid/new"); }
            else if (trigger == "click") { watch.Click(); }
            else if (trigger == "reread") { watch.Reread(); }
            else { watch.Stop(); }
            Pump(() => false, 450); // the newer 300 ms frame window has expired while the old capture waits
            sampleGate.TrySetResult(new TranslationFrame([], plain));
            pngGate.TrySetResult([1]);
            Settle(watch);
            checks["s283_pending_" + boundary + "_after_" + trigger] = held && !prematureCapture && (trigger == "stop"
                ? watch.FramesSent == sentBefore && watch.WorkerState == Stage283Watch.Off && watch.LastState is null
                : watch.FramesSent > sentBefore && watch.LastState is not null);
        }

        // One window: a card the player lifts is read at once, not when the window ends.
        still = true;
        current = battle;
        using (var lift = Make("lift", [Ready(), inside], Fast() with { WindowMs = 4000, LongestMs = 8000 }))
        {
            lift.SetWatching(true);
            Pump(() => lift.FramesSent == 1 && lift.LastState is not null, 20000);
            Pump(() => false, 250);
            var once = lift.FramesSent == 1;
            var raised = (byte[])battle.Clone();
            for (var y = 388; y < 566; y++) { for (var x = 300; x < 376; x++) { raised[(y * 1280 + x) * 4 + 1] ^= 0x80; } }
            current = raised;
            Pump(() => lift.FramesSent == 2, 1500);
            checks["s283_lifted_card_read_in_window"] = once && lift.FramesSent == 2 && lift.TimerRunning;
        }

        // The week board was read before its season and week were written: the same window reads again, also when that
        // answer came as the window closed; a complete board is read once, an unreadable one only until LongestMs.
        string Board(params string[] missing)
        {
            var state = JsonNode.Parse(State(true, "week_board", false))!.AsObject();
            state["battle"] = null;
            state["missing"] = new JsonArray(missing.Select(name => (JsonNode)name).ToArray());
            return state.ToJsonString();
        }
        current = plain;
        foreach (var (name, windowMs, frameMs) in new[] { ("window", 2000, 40), ("closing", 100, 200) })
        {
            using var half = Make("half-board-" + name, [Ready(), Board("season", "week"), Board()],
                Fast() with { WindowMs = windowMs, FrameMs = frameMs, LongestMs = 5000, RereadMs = 10 });
            half.SetWatching(true);
            Pump(() => half.FramesSent == 2 && half.LastState?["missing"] is JsonArray { Count: 0 }, 20000);
            Settle(half);
            checks["s283_half_board_read_again_" + name] = half.FramesSent == 2 && half.LastState?["missing"] is JsonArray { Count: 0 };
        }
        using (var never = Make("half-board-never", [Ready(), Board("week")], Fast() with { RereadMs = 200 }))
        {
            never.SetWatching(true);
            Pump(() => never.LastState is not null, 20000);
            Settle(never);
            checks["s283_unreadable_board_stops_at_the_limit"] = never.FramesSent is >= 2 and <= 6 && !never.TimerRunning
                && never.WorkerState == Stage283Watch.Running;
        }
        still = false;

        // A worker that never reads stdin fills the pipe during a large frame; Stop and Dispose must still finish.
        foreach (var dispose in new[] { false, true })
        {
            var blockedLog = Path.Combine(root, "blocked-" + dispose + ".log");
            var captured = false;
            var watch = new Stage283Watch(host.Handle, View, Sample,
                () => { captured = true; return Task.FromResult<byte[]?>(new byte[2_000_000]); }, () => false,
                () => StandIn(root, "blocked-" + dispose, [Ready(), "!blocked-input"], blockedLog), root,
                Fast() with { ExitGraceMs = 200, FrameTimeoutMs = 10_000 });
            watch.SetWatching(true);
            Pump(() => captured, 20000);
            var pidLine = File.ReadAllLines(blockedLog).First(line => line.StartsWith("pid ", StringComparison.Ordinal));
            using var child = Process.GetProcessById(int.Parse(pidLine[4..]));
            Pump(() => false, 150);
            var started = Stopwatch.GetTimestamp();
            if (dispose) { watch.Dispose(); } else { watch.Stop(); }
            var returned = Stopwatch.GetElapsedTime(started).TotalMilliseconds < 1000;
            Pump(() => child.HasExited, 3000);
            checks["s283_blocked_input_" + (dispose ? "dispose" : "stop") + "_bounded"] = captured && returned && child.HasExited;
            watch.Dispose();
        }
        OverrideChecks(root, checks);
        StrategyChecks(root, checks);
        Pump(() => false, 1800);   // graceful exits finish before the folder goes
        try { Directory.Delete(root, recursive: true); }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
    }

    private static Stage283Watch.Timings Fast() => new(TickMs: 20, DebounceMs: 150, WindowMs: 300, FrameMs: 40, LongestMs: 900, ReadyMs: 20_000,
        FrameTimeoutMs: 5_000, RestartMinMs: 60_000, RestartMaxMs: 120_000, RetryMinMs: 60_000, RetryMaxMs: 120_000, ExitGraceMs: 1_500);

    /// <summary>overrides.json in the worker's schema (protocol 「overrides.json」): only this class writes it, atomically,
    /// with a rev that only grows; insight edits start from the observed list; card marks carry position + rank.</summary>
    private static void OverrideChecks(string root, Dictionary<string, bool> checks)
    {
        IReadOnlyList<string>? observed = ["センスの芽生え", "日課のトレーニング"];
        var store = new Stage283Overrides(root, () => observed);
        JsonObject File() => JsonNode.Parse(System.IO.File.ReadAllText(store.FilePath))!.AsObject();
        JsonElement P(string json) => JsonDocument.Parse(json).RootElement.Clone();
        string Names(JsonNode? node) => string.Join("|", (node as JsonArray ?? []).Select(n => (string?)n));
        var ok = store.Rev == 0 && !System.IO.File.Exists(store.FilePath)
            && store.Apply("stage283.override.insight", P("{\"action\":\"add\",\"name\":\"アピールテクニック\"}")) is null;
        var seeded = Names(File()["insights"]) == "センスの芽生え|日課のトレーニング|アピールテクニック";
        observed = ["something else"];   // later edits work on the corrected list, not the newer reading
        ok &= store.Apply("stage283.override.insight", P("{\"action\":\"remove\",\"name\":\"センスの芽生え\"}")) is null
            && store.Apply("stage283.override.insight_order", P("{\"names\":[\"アピールテクニック\",\"日課のトレーニング\"]}")) is null
            && store.Apply("stage283.override.stage_rules", P("{\"confirm_max\":4}")) is null
            && store.Apply("stage283.override.card_mark", P("{\"index\":3,\"position\":\"S\",\"rank\":7,\"marks\":[\"+t20\",\"r\",\"d13\"]}")) is null;
        var saved = File();
        checks["s283_overrides_worker_schema"] = ok && seeded && store.Rev == 5 && (int?)saved["version"] == 1 && (int?)saved["rev"] == 5
            && Names(saved["insights"]) == "アピールテクニック|日課のトレーニング"
            && saved["stage_rules"] is JsonObject { Count: 1 } rules && (int?)rules["confirm_max"] == 4
            && saved["cards"] is JsonArray { Count: 1 } cards && (int?)cards[0]?["index"] == 3 && (string?)cards[0]?["position"] == "S"
            && (int?)cards[0]?["rank"] == 7 && Names(cards[0]?["marks"]) == "+t20|r|d13"
            && !System.IO.File.Exists(store.FilePath + ".tmp");
        var refused = store.Apply("stage283.override.stage_rules", P("{\"confirm_max\":4,\"confirm_exact\":5}")) is not null
            && store.Apply("stage283.override.card_mark", P("{\"index\":0,\"position\":\"S\",\"rank\":1,\"marks\":[\"+t1\",\"+t2\"]}")) is not null
            && store.Apply("stage283.override.card_mark", P("{\"index\":0,\"position\":\"S\",\"rank\":1,\"marks\":[\"q\"]}")) is not null
            && store.Apply("stage283.override.insight", P("{\"action\":\"add\",\"name\":\"  \"}")) is not null;
        checks["s283_overrides_refusal_keeps_state"] = refused && store.Rev == 5 && (int?)File()["rev"] == 5;
        var none = store.Apply("stage283.override.stage_rules", P("{\"confirm_max\":null,\"confirm_exact\":null}")) is null
            && File()["stage_rules"] is JsonObject { Count: 2 } both && both["confirm_max"] is null && both.ContainsKey("confirm_exact");
        var observedAgain = store.Apply("stage283.override.stage_rules", P("{}")) is null && File()["stage_rules"] is JsonObject { Count: 0 };
        var cardGone = store.Apply("stage283.override.card_mark", P("{\"index\":3,\"position\":\"S\",\"rank\":7,\"marks\":null}")) is null
            && File()["cards"] is JsonArray { Count: 0 };
        var full = store.Apply("stage283.override.insight_order", P("{\"names\":[\"1\",\"2\",\"3\",\"4\",\"5\",\"6\",\"7\",\"8\"]}")) is null
            && store.Apply("stage283.override.insight", P("{\"action\":\"add\",\"name\":\"9\"}")) is not null;
        checks["s283_overrides_rules_cards_and_limits"] = none && observedAgain && cardGone && full && store.Rev == 9;
        var cleared = store.Apply("stage283.override.clear", P("{}")) is null;
        var reloaded = new Stage283Overrides(root);
        var file = File();
        checks["s283_overrides_clear_and_reload_keep_rev"] = cleared && store.Rev == 10 && reloaded.Rev == 10 && file["insights"] is null
            && file["cards"] is JsonArray { Count: 0 } && reloaded.Snapshot()["stage_rules"] is JsonObject { Count: 0 };
        // A file of another version keeps only its rev, so the next write still counts up.
        System.IO.File.WriteAllText(store.FilePath, "{\"version\":9,\"rev\":40,\"insights\":[\"x\"]}");
        var other = new Stage283Overrides(root);
        checks["s283_overrides_other_version_keeps_rev"] = other.Rev == 40 && other.Snapshot()["insights"] is null
            && other.Clear() is null && other.Rev == 41;
    }

    private static void StrategyChecks(string root, Dictionary<string, bool> checks)
    {
        var prefsPath = Path.Combine(root, "legacy-host-window.json");
        File.WriteAllText(prefsPath, "{\"width\":1680,\"height\":788,\"stage283_goal\":\"success\",\"stage283_style\":\"bold\"}");
        var legacy = Ui.UiHostPrefs.Load(prefsPath);
        checks["s283_prefs_legacy_defaults_flush"] = legacy.Stage283Goal == "success" && legacy.Stage283Style == "bold"
            && legacy.Stage283RoleTarget == "flush" && Ui.UiHostPrefs.Default.Stage283RoleTarget == "auto";
        var modern = legacy with { Stage283RoleTarget = "full_house" };
        modern.Save(prefsPath);
        checks["s283_prefs_saves_role_target"] = Ui.UiHostPrefs.Load(prefsPath).Stage283RoleTarget == "full_house";
        using var host = new Form();
        using var watch = new Stage283Watch(host.Handle, () => null, () => Task.FromResult<TranslationFrame?>(null),
            () => Task.FromResult<byte[]?>(null), () => false, root: root);
        var set1 = watch.SetStrategy("great", "balanced", "straight");
        var set2 = watch.SetStrategy("success", "safe", null); // null keeps previous role_target
        var refused = watch.SetStrategy("great", "balanced", "bogus");
        var strategyJson = JsonNode.Parse(File.ReadAllText(Path.Combine(root, "dev_assets", "private", "stage283", "strategy.json")))!.AsObject();
        checks["s283_strategy_role_target_roundtrip"] = (string?)set1?["role_target"] == "straight"
            && (string?)set2?["role_target"] == "straight" && refused is null
            && (string?)strategyJson["role_target"] == "straight"
            && (string?)strategyJson["goal"] == "success" && (string?)strategyJson["style"] == "safe";
    }

    private static string Ready() => new JsonObject { ["type"] = "ready", ["protocol"] = 1 }.ToJsonString();

    /// <summary>A protocol v1 state line like the worker's (the protocol document's example).</summary>
    private static string State(bool inside, string screen, bool highlight) => new JsonObject
    {
        ["type"] = "state", ["protocol"] = 1, ["screen"] = screen, ["confidence"] = 0.93, ["in_stage283"] = inside,
        ["battle"] = inside ? new JsonObject
        {
            ["turn"] = 2, ["turn_max"] = 5, ["confirm_left"] = 4, ["change_left"] = 2,
            ["target"] = new JsonObject { ["success"] = 600, ["great"] = 1000, ["current"] = 132, ["tier"] = "success" },
            ["multiplier"] = new JsonObject { ["attr"] = "Vo", ["value"] = 2 }, ["mental"] = 500, ["zone"] = "available",
            ["hand"] = new JsonArray(new JsonObject { ["index"] = 0, ["position"] = "S", ["rank"] = 10, ["selectable"] = true,
                ["marks"] = new JsonArray(), ["box"] = new JsonArray(100, 500, 120, 160) }),
        } : null,
        ["session"] = null,
        ["advice"] = highlight ? new JsonObject
        {
            ["kind"] = "play", ["cards"] = new JsonArray(0, 2), ["role"] = "full_house", ["expected"] = 528,
            ["after"] = new JsonObject { ["tier"] = "success", ["gap"] = 0 }, ["zone"] = false, ["keep_changes"] = true,
            ["alternatives"] = new JsonArray(), ["highlight"] = new JsonArray(new JsonArray(100, 500, 120, 160), new JsonArray(240, 500, 120, 160)),
        } : null,
        ["override_rev"] = 0, ["missing"] = new JsonArray(), ["elapsed_ms"] = 12,
    }.ToJsonString();

    /// <summary>
    /// Stand-in worker: Windows PowerShell reading the protocol's frames from stdin. Line 1 of the script is printed at
    /// start (ready / fatal); then one entry per frame (the last repeats): a literal \n splits it into several lines,
    /// !silent never answers, !exit ends the process. A zero length logs 「bye」 and exits.
    /// </summary>
    private static System.Diagnostics.ProcessStartInfo StandIn(string root, string name, string[] script, string log)
    {
        var scenario = Path.Combine(root, name + ".txt");
        File.WriteAllLines(scenario, script, new UTF8Encoding(false));
        string Quote(string value) => "'" + value.Replace("'", "''") + "'";
        var code = $$"""
            $lines = [IO.File]::ReadAllLines({{Quote(scenario)}})
            $log = {{Quote(log)}}
            $in = [Console]::OpenStandardInput()
            $out = [Console]::OpenStandardOutput()
            $enc = New-Object Text.UTF8Encoding($false)
            function Say([string]$s) { $b = $enc.GetBytes($s + [char]10); $out.Write($b, 0, $b.Length); $out.Flush() }
            function Take([int]$n) { $buf = New-Object byte[] $n; $o = 0; while ($o -lt $n) { $r = $in.Read($buf, $o, $n - $o); if ($r -le 0) { return $null }; $o += $r }; return ,$buf }
            [IO.File]::AppendAllText($log, 'start ' + [char]10)
            [IO.File]::AppendAllText($log, 'pid ' + $PID + [char]10)
            if ($lines[0] -eq '!silent') { Start-Sleep -Seconds 600; exit 0 }
            Say $lines[0]
            if ($lines[0].Contains('fatal')) { exit 2 }
            if ($lines.Length -gt 1 -and $lines[1] -eq '!blocked-input') { Start-Sleep -Seconds 600; exit 0 }
            $i = 1
            while ($true) {
              $h = Take 4
              if ($null -eq $h) { exit 0 }
              $n = [BitConverter]::ToInt32($h, 0)
              if ($n -eq 0) { [IO.File]::AppendAllText($log, 'bye' + [char]10); exit 0 }
              $frame = Take $n
              if ($null -eq $frame) { exit 0 }
              if ($i -lt $lines.Length) { $entry = $lines[$i] } else { $entry = $lines[$lines.Length - 1] }
              $i++
              if ($entry -eq '!silent') { Start-Sleep -Seconds 600; exit 0 }
              if ($entry -eq '!exit') { exit 3 }
              if ($entry.StartsWith('!delay:')) { [IO.File]::AppendAllText($log, 'delay' + [char]10); Start-Sleep -Milliseconds 600; $entry = $entry.Substring(7) }
              foreach ($part in $entry.Split([string[]]@('\n'), [StringSplitOptions]::None)) { Say $part }
            }
            """;
        var info = Ui.UiEngineSupervisor.NewStartInfo(root, "powershell.exe");
        foreach (var argument in new[] { "-NoProfile", "-NonInteractive", "-EncodedCommand", Convert.ToBase64String(Encoding.Unicode.GetBytes(code)) })
        { info.ArgumentList.Add(argument); }
        return info;
    }

    private static byte[] Flat(byte value)
    {
        var pixels = new byte[1280 * 720 * 4];
        for (var i = 0; i < pixels.Length; i += 4) { pixels[i] = pixels[i + 1] = pixels[i + 2] = value; pixels[i + 3] = 255; }
        return pixels;
    }

    /// <summary>The battle screen's two buttons: pink 確定する and blue 変更する (BGRA).</summary>
    private static byte[] BattleFrame()
    {
        var pixels = Flat(120);
        void Fill(Rectangle box, byte b, byte g, byte r)
        {
            for (var y = box.Top; y < box.Bottom; y++)
            for (var x = box.Left; x < box.Right; x++)
            {
                var i = (y * 1280 + x) * 4;
                pixels[i] = b; pixels[i + 1] = g; pixels[i + 2] = r;
            }
        }
        Fill(Rectangle.FromLTRB(460, 625, 660, 690), 170, 80, 230);
        Fill(Rectangle.FromLTRB(705, 630, 905, 690), 220, 100, 40);
        return pixels;
    }

    private static void Pump(Func<bool> done, int timeoutMs)
    {
        var until = Environment.TickCount64 + timeoutMs;
        while (!done() && Environment.TickCount64 < until)
        {
            Application.DoEvents();
            Thread.Sleep(5);
        }
    }
}
