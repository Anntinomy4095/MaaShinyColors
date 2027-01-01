using System.Diagnostics;
using System.Text;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>
/// Phase C of --self-test-ui: the 「扫描持有卡」 host path without a game. A fake scan object checks the
/// router/protocol side (whitelist, confirmed:true, refusals, status, mutual exclusion); the real supervisor runs a trivial
/// PowerShell child in a throw-away repo folder to check the generated config, the fixed argument list (never spend / replay
/// flags), progress from the events file, outcomes read from the summary, stop, kill and the import-file copy. Zero game input.
/// </summary>
internal static partial class UiSelfTest
{
    private sealed class FakeCardScan : IUiCardScan
    {
        internal readonly List<string> Calls = new();
        internal CardScanRequest? LastRequest;
        internal string? Refusal;
        public bool Active { get; set; }
        public event Action<string, JsonObject>? Output;
        public JsonObject Status() => new() { ["state"] = Active ? "running" : "idle", ["blocker"] = null, ["finished_seq"] = 0 };
        public string? Start(CardScanRequest? request = null) { Calls.Add("start"); LastRequest = request; if (Refusal is null) { Active = true; } return Refusal; }
        public bool RequestStop() { Calls.Add("stop"); var was = Active; Active = false; return was; }
        public void Tick() { Calls.Add("tick"); _ = Output; }
    }

    private static void ScanEventChecks(Checks checks, string output)
    {
        var path = Path.Combine(output, "scan-progress.jsonl");
        var launch = new CardScanLaunch("id", output, "", path, "", "", "");
        var card = new UiCardScanSupervisor.Run(launch, 0, DateTime.UtcNow);
        var book = new UiKnowhowScanSupervisor.Run(launch, "scan", 0, DateTime.UtcNow);
        var limits = new CardScanLimits(MaxLineBytes: 128);
        void Poll()
        {
            card.Events.Read(path, limits, line => UiCardScanSupervisor.ApplyEvent(card, line));
            book.Events.Read(path, limits, line => UiKnowhowScanSupervisor.ApplyEvent(book, line));
        }
        const string cardLine = "{\"event\":\"node\",\"status\":\"succeeded\",\"node\":\"SC.CardScan.List.ScrollDown\"}\n";
        const string bookLine = "{\"event\":\"node\",\"status\":\"succeeded\",\"node\":\"SC.KnowhowScan.Grid.ScrollUp\"}\n";
        File.WriteAllText(path, cardLine[..21]);
        Poll();
        File.AppendAllText(path, cardLine[21..] + bookLine[..12]);
        Poll();
        checks.Add("C", "scan_pending_line", card.Scrolls == 1 && book.Scrolls == 0);
        File.AppendAllText(path, bookLine[12..]);
        Poll();
        Poll();
        checks.Add("C", "scan_split_line_once", card.Scrolls == 1 && book.Scrolls == 1);
        File.AppendAllText(path, "{\"event\":123}\n{\"event\":\"node\",\"status\":false}\n"
            + "{\"event\":\"node\",\"status\":\"succeeded\",\"node\":[]}\n" + cardLine + bookLine);
        Poll();
        checks.Add("C", "scan_bad_fields_do_not_hide_progress", card.Scrolls == 2 && book.Scrolls == 2);
        File.AppendAllText(path, new string(' ', limits.MaxLineBytes + 1));
        Poll();
        File.AppendAllText(path, cardLine + bookLine);
        Poll();
        checks.Add("C", "scan_oversized_line_skipped_through_newline", card.Scrolls == 2 && book.Scrolls == 3);
    }

    private static void CardScanPhase(Checks checks, string output)
    {
        const string P = "C";
        ScanEventChecks(checks, output);
        var protocol = UiProtocol.LoadEmbedded();
        var schema = UiTaskSchema.LoadFromUiFolder(UiPaths.OutputUiFolder());
        long now = 0;
        var seq = 0;
        const string Home = "https://maa-ui.test/index.html";
        string Req(string cmd, string paramsJson) => $"{{\"v\":1,\"id\":\"c-{++seq}\",\"cmd\":\"{cmd}\",\"params\":{paramsJson}}}";
        bool Ok(string? reply) => reply is not null && (bool)JsonNode.Parse(reply)!["ok"]! == true;
        bool Refused(string? reply) => reply is not null && (bool)JsonNode.Parse(reply)!["ok"]! == false;
        string ErrorOf(string? reply) => reply is null ? "" : (string?)JsonNode.Parse(reply)!["error"] ?? "";

        // ---- protocol whitelist -------------------------------------------------------------------------------
        checks.Add(P, "scan_commands_whitelisted", new[] { "cards.scan.start", "cards.scan.stop", "cards.scan.status" }.All(protocol.Commands.Contains));

        // ---- router with a fake scan -------------------------------------------------------------------------
        var store = new UiProfileStore(Path.Combine(output, "profile-cardscan.json"), schema);
        var fake = new FakeCardScan();
        var router = new UiMessageRouter(protocol, schema, store, () => now, hostStatus: () => new JsonObject { ["connected"] = true }, cardScan: fake);
        var events = new List<string>();
        router.EventReady += events.Add;
        void Tick() => now += 1000;
        foreach (var (name, json) in new (string, string)[]
        {
            ("scan_start_needs_confirmed", Req("cards.scan.start", "{}")),
            ("scan_start_confirmed_false", Req("cards.scan.start", "{\"confirmed\":false}")),
            ("scan_start_confirmed_string", Req("cards.scan.start", "{\"confirmed\":\"true\"}")),
            ("scan_start_rejects_path", Req("cards.scan.start", "{\"confirmed\":true,\"config\":\"C:/x.json\"}")),
            ("scan_start_rejects_budget", Req("cards.scan.start", "{\"confirmed\":true,\"max_scrolls_per_tab\":500}")),
            ("scan_start_rejects_bad_tab", Req("cards.scan.start", "{\"confirmed\":true,\"tabs\":[\"other\"]}")),
            ("scan_start_rejects_bad_category", Req("cards.scan.start", "{\"confirmed\":true,\"categories\":[\"unknown\"]}")),
            ("scan_start_rejects_mixed_true_end", Req("cards.scan.start", "{\"confirmed\":true,\"tabs\":[\"produce\"],\"categories\":[\"te_open\",\"limited\"]}")),
            ("scan_start_rejects_support_true_end", Req("cards.scan.start", "{\"confirmed\":true,\"tabs\":[\"support\"],\"categories\":[\"te_open\"]}")),
            ("scan_stop_rejects_fields", Req("cards.scan.stop", "{\"force\":true}")),
        })
        {
            Tick();
            checks.Add(P, name + "_refused", Refused(router.Handle(Home, json)));
        }
        checks.Add(P, "scan_invalid_params_never_reach_scan", fake.Calls.Count == 0);
        Tick();
        checks.Add(P, "scan_start_accepted", Ok(router.Handle(Home, Req("cards.scan.start", "{\"confirmed\":true}"))) && fake.Calls.SequenceEqual(new[] { "start" }));
        fake.RequestStop();
        Tick();
        checks.Add(P, "scan_start_true_end_forwarded",
            Ok(router.Handle(Home, Req("cards.scan.start", "{\"confirmed\":true,\"tabs\":[\"produce\"],\"categories\":[\"te_open\"],\"stop_below_ssr\":false,\"resume\":false}")))
            && (fake.LastRequest?.Categories?.SequenceEqual(new[] { "te_open" }) ?? false));
        fake.RequestStop();
        Tick();
        checks.Add(P, "scan_start_custom_options_forwarded",
            Ok(router.Handle(Home, Req("cards.scan.start", "{\"confirmed\":true,\"tabs\":[\"produce\"],\"categories\":[\"limited\",\"twilight\"],\"stop_below_ssr\":true,\"resume\":false}")))
            && fake.LastRequest is { StopBelowSsr: true, Resume: false } reqOpt
            && (reqOpt.Tabs?.SequenceEqual(new[] { "produce" }) ?? false)
            && (reqOpt.Categories?.SequenceEqual(new[] { "limited", "twilight" }) ?? false));
        Tick();
        var second = router.Handle(Home, Req("run.start", "{\"mode\":\"read_only\",\"config\":{\"tasks\":[{\"name\":\"Training\",\"enabled\":false}]},\"spend_flags\":[]}"));
        checks.Add(P, "scan_blocks_run_start", Refused(second));
        Tick();
        checks.Add(P, "scan_status_readonly", Ok(router.Handle(Home, Req("cards.scan.status", "{}"))));
        Tick();
        checks.Add(P, "scan_stop_accepted", Ok(router.Handle(Home, Req("cards.scan.stop", "{}"))) && fake.Calls.Last() == "stop");
        fake.Refusal = "engine_active";
        Tick();
        var refused = router.Handle(Home, Req("cards.scan.start", "{\"confirmed\":true}"));
        checks.Add(P, "scan_refusal_plain_text", Refused(refused) && ErrorOf(refused).Contains("任务正在运行", StringComparison.Ordinal));
        Tick();
        var gameRouter = new UiMessageRouter(protocol, schema, store, () => now, hostStatus: () => new JsonObject { ["connected"] = true, ["pipeline_input_enabled"] = true }, cardScan: fake);
        var gameEvents = new List<string>();
        gameRouter.EventReady += gameEvents.Add;
        Tick();
        gameRouter.Handle(Home, Req("status.subscribe", "{\"enabled\":true}"));
        checks.Add(P, "scan_status_update_carries_card_scan", gameEvents.Any(e => e.Contains("\"card_scan\"", StringComparison.Ordinal) && !e.Contains("\"click_cap\"", StringComparison.Ordinal)));
        Tick();
        var noScan = new UiMessageRouter(protocol, schema, store, () => now, hostStatus: () => new JsonObject { ["connected"] = true });
        var none = noScan.Handle(Home, Req("cards.scan.start", "{\"confirmed\":true}"));
        checks.Add(P, "scan_refused_without_host_scan", Refused(none) && ErrorOf(none).Contains("扫描持有卡", StringComparison.Ordinal));
        Tick();
        var preview = new UiMessageRouter(protocol, schema, store, () => now);
        checks.Add(P, "scan_refused_in_preview", Refused(preview.Handle(Home, Req("cards.scan.start", "{\"confirmed\":true}"))));

        // ---- generated config / fixed command line ---------------------------------------------------------------
        var config = UiCardScanSupervisor.BuildConfig();
        var task = config["tasks"]![0]!;
        var option = task["option"]!;
        checks.Add(P, "scan_config_both_tabs_full_budget",
            (string?)task["name"] == "CardScan" && config["tasks"]!.AsArray().Count == 1 && config["preset"] is null
            && option["tabs"]!.AsArray().Select(n => (string?)n).SequenceEqual(new[] { "support", "produce" })
            && (int)option["max_scrolls_per_tab"]! == 120 && (int)option["max_frames"]! == 600 && (int)option["max_holds"]! == 20);
        checks.Add(P, "scan_config_no_caps_and_no_spend",
            config["max_clicks"] is null && config["task_max_clicks"] is null
            && (int)config["session_max_minutes"]! == 50 && config["allow_spend"]!.AsArray().Count == 0);
        var customCfg = UiCardScanSupervisor.BuildConfig(
            new CardScanRequest(new[] { "support" }, new[] { "limited", "twilight" }, StopBelowSsr: true, Resume: false),
            scanId: "abc123", resumeRecord: "none");
        var customOpt = customCfg["tasks"]![0]!["option"]!;
        checks.Add(P, "scan_config_custom_options",
            customOpt["tabs"]!.AsArray().Select(n => (string?)n).SequenceEqual(new[] { "support" })
            && customOpt["categories"]!.AsArray().Select(n => (string?)n).SequenceEqual(new[] { "twilight", "limited" })
            && customOpt["stop_below_ssr"]!.GetValue<bool>() && customOpt["fast_scroll"]!.GetValue<bool>()
            && (string?)customOpt["resume_record"] == "none" && (string?)customOpt["scan_id"] == "abc123");
        var launch = new CardScanLaunch("id", "F", "F\\config.json", "F\\events.jsonl", "F\\stop.flag", "F\\summary.json", "S\\session.json");
        var args = UiCardScanSupervisor.RunArguments("R", launch);
        checks.Add(P, "scan_command_is_supervised_live_task_only",
            args.Contains("--live") && args.Contains("--supervised-task") && args.Contains("--config") && args.Contains("--stop-file")
            && args.Contains("--summary") && args.Contains("--events") && args.Contains("--session")
            && !args.Any(a => a.StartsWith("--allow", StringComparison.Ordinal) || a == "--simulate-input" || a == "--offline-frames" || a == "--supervised-startup"
                || a == "--preset" || a == "--tasks"));

        // ---- readiness gate ------------------------------------------------------------------------------------------
        JsonObject Host(bool pipeline = true, bool connected = true, string? guard = null, int used = 0, int cap = 600) => new()
        { ["pipeline_input_enabled"] = pipeline, ["connected"] = connected, ["host_guard_reason"] = guard, ["clicks_this_run"] = used, ["click_cap"] = cap };
        JsonObject Policy(bool ready, string reason = "ready") => new() { ["card_scan_ready"] = ready, ["card_scan_reason"] = reason };
        checks.Add(P, "gate_ready", UiCardScanGate.Blocker(Host(), Policy(true), false, false) is null);
        checks.Add(P, "gate_needs_pipeline_input", UiCardScanGate.Blocker(Host(pipeline: false), Policy(true), false, false) == "pipeline_input_disabled");
        checks.Add(P, "gate_needs_ready_signal", UiCardScanGate.Blocker(Host(), Policy(false, "card_scan_actions_disabled:a,b"), false, false) == "card_scan_actions_disabled:a,b");
        checks.Add(P, "gate_hostile_reason_sanitised", UiCardScanGate.Blocker(Host(), Policy(false, "<img src=x>"), false, false) == "card_scan_not_ready");
        checks.Add(P, "gate_missing_policy", UiCardScanGate.Blocker(Host(), new JsonObject(), false, false) == "card_scan_not_ready");
        checks.Add(P, "gate_not_connected", UiCardScanGate.Blocker(Host(connected: false), Policy(true), false, false) == "host_not_connected");
        checks.Add(P, "gate_host_guard", UiCardScanGate.Blocker(Host(guard: "desktop_locked"), Policy(true), false, false) == "host_guard_active");
        checks.Add(P, "gate_engine_active", UiCardScanGate.Blocker(Host(), Policy(true), true, false) == "engine_active");
        // 2026-10-28: the clicks already used in the host's window never block a start (no input-budget check).
        var busy = Host(used: 500); busy["run_begin_ready"] = false;
        checks.Add(P, "gate_no_input_budget_check", UiCardScanGate.Blocker(Host(used: 500), Policy(true), false, false) is null
            && UiCardScanGate.Blocker(busy, Policy(true), false, false) is null);
        checks.Add(P, "gate_external_input", UiCardScanGate.Blocker(Host(), Policy(true), false, true) == "other_input_activity");

        // ---- real supervisor with a trivial child (zero game input) ----------------------------------------------------
        var fakeRepo = Path.Combine(output, "cardscan-repo");
        var runs = Path.Combine(fakeRepo, "dev_assets", "private", "card-scan-ui");
        var framesRoot = Path.Combine(fakeRepo, "dev_assets", "private", "card-scan");
        var sourceAssets = Path.Combine(fakeRepo, "ui", "game-assets");
        var outAssets = Path.Combine(output, "cardscan-output-assets");
        Directory.CreateDirectory(sourceAssets);
        Directory.CreateDirectory(framesRoot);
        var session = Path.Combine(output, "cardscan-session.json");
        File.WriteAllText(session, "{}");
        string? blocker = null;
        string? sessionPath = session;
        var scenario = "scanned";
        CardScanLaunch? seen = null;
        var logs = new List<string>();

        ProcessStartInfo Child(CardScanLaunch launch)
        {
            seen = launch;
            string scenarioName = "success";
            switch (scenario)
            {
                case "scanned":
                    File.WriteAllText(Path.Combine(sourceAssets, "owned-levels.js"), "export default {};\n");
                    File.WriteAllText(Path.Combine(sourceAssets, "inventory-scan.js"), "export default {};\n");
                    File.WriteAllText(launch.SummaryPath, Summary("scanned", written: true, cards: 233));
                    break;
                case "scanned_no_files":
                    File.WriteAllText(launch.SummaryPath, Summary("scanned", written: false, cards: 233));
                    break;
                case "partial":
                    File.WriteAllText(launch.SummaryPath, Summary("partial:scroll_budget_exhausted", written: false, cards: 212));
                    break;
                case "failed":
                    scenarioName = "nonzero";
                    break;
                case "events":
                    File.WriteAllLines(launch.EventsPath, new[]
                    {
                        "{\"event\":\"node\",\"status\":\"succeeded\",\"node\":\"SC.CardScan.List.TapSupport\"}",
                        "{\"event\":\"node\",\"status\":\"succeeded\",\"node\":\"SC.CardScan.Filter.Open\"}",
                        "{\"event\":\"node\",\"status\":\"succeeded\",\"node\":\"SC.CardScan.List.ScrollDownFast\"}",
                        "{\"event\":\"node\",\"status\":\"starting\",\"node\":\"SC.CardScan.List.ScrollDown\"}",
                        "{\"event\":\"node\",\"status\":\"succeeded\",\"node\":\"SC.CardScan.List.ScrollDown\"}",
                        "{\"event\":\"node\",\"status\":\"succeeded\",\"node\":\"SC.CardScan.List.TapProduce\"}",
                        "not json",
                    });
                    var frames = Path.Combine(framesRoot, "card-scan-20261009T000000Z");
                    Directory.CreateDirectory(frames);
                    foreach (var n in new[] { "001", "002", "003" }) { File.WriteAllBytes(Path.Combine(frames, $"frame-{n}.png"), new byte[] { 1 }); }
                    scenarioName = "pause";
                    break;
                case "stop":
                    scenarioName = "pause";
                    break;
                case "ignore_stop":
                    scenarioName = "stall-scan";
                    break;
            }
            return UiSelfTest.FakeWorker(fakeRepo, scenarioName, launch.StopPath);
        }

        string Summary(string outcome, bool written, int cards, int unconfirmed = 0) => new JsonObject
        {
            ["tasks"] = new JsonArray(new JsonObject
            {
                ["name"] = "CardScan",
                ["reports"] = new JsonArray(new JsonObject
                {
                    ["kind"] = "card_scan", ["outcome"] = outcome, ["cards"] = cards, ["unconfirmed"] = unconfirmed,
                    ["written"] = written ? new JsonArray("ui/game-assets/owned-levels.js", "ui/game-assets/inventory-scan.js") : new JsonArray(),
                    ["tabs"] = new JsonArray(
                        new JsonObject { ["tab"] = "support", ["complete"] = outcome == "scanned", ["scrolls"] = 30, ["slots_accepted"] = 100, ["end_reason"] = null },
                        new JsonObject { ["tab"] = "produce", ["complete"] = outcome == "scanned", ["scrolls"] = 0, ["slots_accepted"] = 0, ["end_reason"] = null }),
                }),
            }),
        }.ToJsonString();

        UiCardScanSupervisor NewSupervisor(CardScanLimits? limits = null)
        {
            var supervisor = new UiCardScanSupervisor(fakeRepo, () => blocker, () => sessionPath, Child, limits: limits,
                runsRoot: runs, framesRoot: framesRoot, outputGameAssets: outAssets);
            supervisor.Output += (_, data) => logs.Add((string)data["text"]!);
            return supervisor;
        }

        bool Pump(UiCardScanSupervisor supervisor, Func<bool> done, int timeoutMs = 20_000)
        {
            var watch = Stopwatch.StartNew();
            while (watch.ElapsedMilliseconds < timeoutMs)
            {
                supervisor.Tick();
                if (done()) { return true; }
                Thread.Sleep(50);
            }
            return false;
        }

        bool RunToEnd(UiCardScanSupervisor supervisor) => Pump(supervisor, () => !supervisor.Active);

        {
            var supervisor = NewSupervisor();
            blocker = "engine_active";
            checks.Add(P, "scan_start_refused_on_blocker", supervisor.Start() == "engine_active" && !supervisor.Active && seen is null);
            blocker = null;
            sessionPath = null;
            checks.Add(P, "scan_start_refused_without_session", supervisor.Start() == "session_unavailable" && !supervisor.Active);
            sessionPath = session;

            scenario = "scanned";
            var started = supervisor.Start();
            checks.Add(P, "scan_start_launches_once", started is null && supervisor.Active && supervisor.Start() == "already_running");
            var writtenCfg = JsonNode.Parse(File.ReadAllText(seen!.ConfigPath))!;
            var writtenScanId = (string?)writtenCfg["tasks"]![0]!["option"]!["scan_id"];
            checks.Add(P, "scan_run_folder_private_and_config_written", seen is not null
                && !string.IsNullOrEmpty(writtenScanId)
                && Path.GetFullPath(seen.Folder).StartsWith(Path.GetFullPath(runs), StringComparison.OrdinalIgnoreCase)
                && JsonNode.DeepEquals(writtenCfg, JsonNode.Parse(UiCardScanSupervisor.BuildConfig(scanId: writtenScanId).ToJsonString())));
            var finished = RunToEnd(supervisor);
            var status = supervisor.Status();
            checks.Add(P, "scan_complete_imported", finished && (string?)status["state"] == "finished" && (string?)status["outcome"] == "scanned"
                && status["imported"]!.GetValue<bool>() && (int)status["cards"]! == 233 && (int)status["unconfirmed"]! == 0 && (int)status["finished_seq"]! == 1
                && File.Exists(Path.Combine(outAssets, "owned-levels.js")) && File.Exists(Path.Combine(outAssets, "inventory-scan.js")), status);
            checks.Add(P, "scan_status_has_no_paths", !status.ToJsonString().Contains(":\\", StringComparison.Ordinal) && !status.ToJsonString().Contains("/dev_assets", StringComparison.Ordinal));
            checks.Add(P, "scan_logs_plain_chinese", logs.Count >= 2 && logs.Any(l => l.Contains("开始扫描", StringComparison.Ordinal)));

            scenario = "scanned_no_files";
            Directory.Delete(outAssets, true);
            supervisor.Start();
            RunToEnd(supervisor);
            status = supervisor.Status();
            checks.Add(P, "scan_complete_without_files_not_imported", (string?)status["outcome"] == "scanned" && !status["imported"]!.GetValue<bool>()
                && (string?)status["reason"] == "import_files_missing" && !File.Exists(Path.Combine(outAssets, "owned-levels.js")), status);

            scenario = "partial";
            supervisor.Start();
            RunToEnd(supervisor);
            status = supervisor.Status();
            checks.Add(P, "scan_partial_reason_and_no_import", (string?)status["outcome"] == "partial" && (string?)status["reason"] == "scroll_budget_exhausted"
                && !status["imported"]!.GetValue<bool>() && status["tabs"]!.AsArray().Count == 2 && (int)status["finished_seq"]! == 3, status);

            scenario = "failed";
            supervisor.Start();
            RunToEnd(supervisor);
            status = supervisor.Status();
            checks.Add(P, "scan_exit_without_summary_is_failed", (string?)status["outcome"] == "failed" && (string?)status["reason"] == "engine_exit_3" && !status["imported"]!.GetValue<bool>(), status);

            scenario = "events";
            supervisor.Start();
            var progressed = Pump(supervisor, () => (int)supervisor.Status()["frames"]! == 3 && (string?)supervisor.Status()["tab"] == "produce");
            status = supervisor.Status();
            checks.Add(P, "scan_progress_from_events_and_frames", progressed && (int)status["scrolls"]! == 2
                && (string?)status["phase"] == "scan" && (string?)status["state"] == "running", status);
            var dummyRun = new UiCardScanSupervisor.Run(seen!, 0, DateTime.UtcNow);
            UiCardScanSupervisor.ApplyEvent(dummyRun, "{\"event\":\"node\",\"status\":\"succeeded\",\"node\":\"SC.CardScan.Filter.Open\"}");
            checks.Add(P, "scan_phase_tracks_filter", dummyRun.Phase == "filter");
            UiCardScanSupervisor.ApplyEvent(dummyRun, "{\"event\":\"node\",\"status\":\"succeeded\",\"node\":\"SC.CardScan.Detail.Read\"}");
            checks.Add(P, "scan_phase_tracks_detail", dummyRun.Phase == "detail");
            checks.Add(P, "scan_stop_accepted_once_running", supervisor.RequestStop() && File.Exists(seen!.StopPath));
            var stopping = (string?)supervisor.Status()["state"];
            RunToEnd(supervisor);
            status = supervisor.Status();
            checks.Add(P, "scan_stop_ends_as_stopped", stopping == "stopping" && (string?)status["outcome"] == "stopped" && (string?)status["reason"] == "user_stop"
                && !status["imported"]!.GetValue<bool>(), status);
            checks.Add(P, "scan_stop_without_run_not_accepted", !supervisor.RequestStop());

            File.WriteAllText(Path.Combine(framesRoot, "card-scan-20261208T010000Z-partial.json"),
                """{"complete":false,"scan_id":"s1","scope":{"tabs":["support"],"categories":["limited"],"stop_below_ssr":true},"tab_checkpoints":{"support":{"complete":false,"max_row":4}},"cards":{"c1":{},"c2":{}},"candidates":{"c3":{}}}""");
            var pr = supervisor.Status()["pending_resume"];
            checks.Add(P, "scan_pending_resume_read", pr is not null && (int)pr["cards_read"]! == 3 && (int)pr["skipped_rows"]! == 5
                && pr["stop_below_ssr"]!.GetValue<bool>() && pr["tabs"]!.AsArray().Select(x => (string?)x).SequenceEqual(new[] { "support" }), pr);
            // A newer True End read leaves the offer alone, and an unfinished one is never offered.
            File.WriteAllText(Path.Combine(framesRoot, "card-scan-20261208T011000Z.json"),
                """{"complete":true,"scope":{"tabs":["produce"],"categories":["te_open"],"stop_below_ssr":false}}""");
            File.WriteAllText(Path.Combine(framesRoot, "card-scan-20261208T012000Z-partial.json"),
                """{"complete":false,"scan_id":"s2","scope":{"tabs":["produce"],"categories":["te_open"],"stop_below_ssr":false},"tab_checkpoints":{"produce":{"complete":false,"max_row":1}},"cards":{"c9":{}}}""");
            pr = supervisor.Status()["pending_resume"];
            checks.Add(P, "scan_pending_resume_ignores_true_end", pr is not null && (int)pr["cards_read"]! == 3, pr);
            // Any newer complete scan (even with a different/filtered scope) clears older partial resume offers.
            File.WriteAllText(Path.Combine(framesRoot, "card-scan-20261208T020000Z.json"),
                """{"complete":true,"scope":{"tabs":["produce"],"categories":["twilight"],"stop_below_ssr":false}}""");
            checks.Add(P, "scan_pending_resume_cleared_on_complete", supervisor.Status()["pending_resume"] is null);
            supervisor.Dispose();
        }
        {
            // A child that ignores 停止 is killed after the grace and shown as uncertain; Dispose never leaves it running.
            var supervisor = NewSupervisor(new CardScanLimits(CooperativeGraceMs: 500, EmergencyWaitMs: 2_000));
            scenario = "ignore_stop";
            var ok = supervisor.Start() is null;
            Thread.Sleep(300);
            supervisor.RequestStop();
            var ended = RunToEnd(supervisor);
            var status = supervisor.Status();
            checks.Add(P, "scan_kill_after_grace_is_uncertain", ok && ended && (string?)status["outcome"] == "uncertain" && (string?)status["reason"] == "killed_after_stop"
                && !status["imported"]!.GetValue<bool>(), status);
            supervisor.Dispose();
        }
        {
            var supervisor = NewSupervisor(new CardScanLimits(EmergencyWaitMs: 2_000));
            scenario = "ignore_stop";
            supervisor.Start();
            var process = seen;
            supervisor.Dispose();
            checks.Add(P, "scan_dispose_ends_child", !supervisor.Active && process is not null);
        }
    }
}
