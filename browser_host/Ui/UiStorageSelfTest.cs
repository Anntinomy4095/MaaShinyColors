using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json.Nodes;
using Microsoft.Win32.SafeHandles;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>
/// Phase S of --self-test-ui: 设置 → 存储 (UiStorage) in a throw-away private folder under the self-test output. Checks the
/// category mapping, that protected files (settings, WebView2 profiles, scan records, ledgers, memory, readings, live status)
/// are never deleted, that a junction (reparse point) is neither followed nor deleted, the active recording is skipped, recent run logs
/// are kept, prune-by-age, refusal while busy, the router / protocol side and the host prefs. Zero game input.
/// </summary>
internal static partial class UiSelfTest
{
    private static void StoragePhase(Checks checks, string output)
    {
        const string P = "ST";
        var protocol = UiProtocol.LoadEmbedded();
        checks.Add(P, "storage_commands_whitelisted", new[] { "storage.status", "storage.clean", "storage.auto", "knowhow.scan.reset" }.All(protocol.Commands.Contains));

        // ---- classification table (relative paths; no files needed)
        var expected = new (string Path, string? Category)[]
        {
            ("videos/maa-20261012T175932Z-panel.mp4", UiStorage.Videos),
            ("recordings/wing-demo-20261005-01/frame-000001.png", UiStorage.Videos),
            ("run_logs/samples/business-top-20261003T055049Z/frame-001.png", UiStorage.Samples),
            ("run_logs/diagnostics/20261002T060501589272Z.png", UiStorage.Samples),
            ("card-scan/card-scan-20261008T130307Z/frame-001.png", UiStorage.Samples),
            ("knowhow-scan/scan-20261012T125516Z/frame-0001.png", UiStorage.Samples),
            ("captures-20261011-164549Z/frame-000001.png", UiStorage.Samples),
            ("run_logs/2026-10-02.jsonl", UiStorage.Logs),
            ("run_logs/tasks-20261013T010101Z.json", UiStorage.Logs),
            ("ui/runs/ui-20261006-010444-cc27c2/events.jsonl", UiStorage.Logs),
            ("ui/runs/ui-20261006-010444-cc27c2/profile.json", UiStorage.Logs),
            ("card-scan-ui/20261010T031847Z/summary.json", UiStorage.Logs),
            ("knowhow-scan-ui/20261012T191034Z/events.jsonl", UiStorage.Logs),
            ("wing-ui/decision-log/20261013T025236.jsonl", UiStorage.Logs),
            ("wing-cache/hand-cards.json", UiStorage.Cache),
            ("wing_unknown/20261202/20261202T010101-ab.png", UiStorage.Samples), ("wing_timing_burst/20261130T131436491Z/00.png", UiStorage.Samples),
            ("ocr-eval/20261202/x.png", UiStorage.Samples), ("wing_timing/20261202/x.png", UiStorage.Samples),
            ("run_logs/diagnostics/failures/20261202T010101Z.png", UiStorage.Samples), ("wing_samples/2026-11-18/x.png", UiStorage.Samples),
            ("decision-live.jsonl", null),
            // protected / 其他: never categorised
            ("ui/profile.json", null), ("ui/host-window.json", null), ("ui/replay/x/frame.png", null),
            ("ui-webview2-profile/EBWebView/Default/Cookies", null), ("webview2-profile/x", null), ("browser-demo-profile/x.png", null),
            ("card-scan/card-scan-20261008T222234Z.json", null), ("knowhow-scan/knowhow-scan-20261013T150342Z-partial.json", null),
            ("wing-spend-ledger.json", null), ("wing-ui/memory.json", null), ("wing-ui/produce-settings.json", null),
            ("readings/readings.json", null), ("live-status/current.json", null), ("mission-claim/daily-login.sqlite3", null),
            ("daily_shop/2026-10-13.json", null), ("run_logs/host-spend-2026-10-02.jsonl", null),
            ("run_logs/samples", null), ("videos", null), ("ui-selftest/x/selftest-ui.json", null), ("present/ledger.json", null),
        };
        var wrong = expected.Where(item => UiStorage.Classify(item.Path)?.Category != item.Category)
            .Select(item => $"{item.Path} -> {UiStorage.Classify(item.Path)?.Category ?? "null"}").ToList();
        checks.Add(P, "category_mapping", wrong.Count == 0, wrong);

        // ---- a throw-away private root
        var root = Path.Combine(output, "storage", "dev_assets", "private");
        var outside = Path.Combine(output, "storage", "outside");
        if (Directory.Exists(Path.Combine(output, "storage"))) { Directory.Delete(Path.Combine(output, "storage"), recursive: true); }
        var old = DateTime.UtcNow - TimeSpan.FromDays(30);
        string Make(string relative, int bytes, DateTime? write = null, string? baseDir = null)
        {
            var full = Path.Combine(baseDir ?? root, relative.Replace('/', Path.DirectorySeparatorChar));
            Directory.CreateDirectory(Path.GetDirectoryName(full)!);
            File.WriteAllBytes(full, new byte[bytes]);
            File.SetLastWriteTimeUtc(full, write ?? old);
            return full;
        }
        var protectedFiles = new[]
        {
            Make("ui/profile.json", 10), Make("ui/host-window.json", 10), Make("ui-webview2-profile/EBWebView/Cookies", 10),
            Make("webview2-profile/Default/Cache/data_0", 10), Make("card-scan/card-scan-20261008T222234Z.json", 10),
            Make("knowhow-scan/knowhow-scan-20261013T150342Z-partial.json", 10), Make("wing-spend-ledger.json", 10),
            Make("wing-ui/memory.json", 10), Make("wing-ui/produce-settings.json", 10), Make("readings/readings.json", 10),
            Make("live-status/current.json", 10), Make("run_logs/host-spend-2026-10-02.jsonl", 10), Make("daily_shop/2026-10-13.json", 10),
            Make("dev-only/notes.bin", 1000),
        };
        var oldVideo = Make("videos/maa-20261001T000000Z.mp4", 5000);
        var activeVideo = Make("videos/maa-20261014T000000Z-panel.mp4", 700);
        var oldFrame = Make("run_logs/samples/match-20261001T000000Z/frame-001.png", 300);
        var scanFrame = Make("card-scan/card-scan-20261008T222234Z/frame-001.png", 200);
        var oldLog = Make("run_logs/2026-10-01.jsonl", 50);
        var recentLog = Make("run_logs/2026-10-14.jsonl", 60, DateTime.UtcNow);
        var runFile = Make("ui/runs/ui-20261001-000000-aaaaaa/summary.json", 40);
        var outsideFile = Make("keep.mp4", 900, baseDir: outside);
        var junction = Path.Combine(root, "videos", "linked");
        var junctionMade = false;
        try { junctionMade = MakeJunction(junction, outside); }
        catch (Exception exception) when (exception is IOException or UnauthorizedAccessException) { }

        string? busy = null;
        bool auto = false;
        int days = UiStorage.DefaultDays;
        var storage = new UiStorage(root, () => busy, () => (auto, days), (a, d) => { auto = a; days = d; return true; })
            { ActiveFile = () => activeVideo };
        var scan = storage.ScanNow();
        long Bytes(JsonObject s, string key, string field) => s["categories"]!.AsArray().First(c => (string?)c!["key"] == key)![field]!.GetValue<long>();
        checks.Add(P, "scan_sizes_by_category", Bytes(scan, "videos", "bytes") == 5700 && Bytes(scan, "videos", "cleanable_bytes") == 5000
            && Bytes(scan, "samples", "bytes") == 500 && Bytes(scan, "logs", "bytes") == 150 && Bytes(scan, "logs", "cleanable_bytes") == 90
            && scan["other_bytes"]!.GetValue<long>() >= 1000, scan);
        checks.Add(P, "junction_not_followed", !junctionMade || Bytes(scan, "videos", "bytes") == 5700, new { junctionMade });

        busy = "engine_active";
        var refusal = storage.Clean(UiStorage.Videos);
        checks.Add(P, "clean_refused_while_running", refusal == UiStorage.BusyText("engine_active") && File.Exists(oldVideo), refusal);
        storage.HostBusy = () => "video_active";
        busy = null;
        checks.Add(P, "clean_refused_while_recording", storage.Clean(UiStorage.Logs) == UiStorage.BusyText("video_active") && File.Exists(oldLog));
        storage.HostBusy = null;
        checks.Add(P, "clean_unknown_category_refused", storage.Clean("everything") is not null);

        var videos = storage.DeleteNow(UiStorage.Videos, null);
        checks.Add(P, "clean_videos", !File.Exists(oldVideo) && File.Exists(activeVideo) && videos.FreedBytes == 5000 && videos.Files == 1,
            new { videos.FreedBytes, videos.Files, videos.Failed });
        checks.Add(P, "junction_target_kept", File.Exists(outsideFile) && (!junctionMade || Directory.Exists(junction)), new { junctionMade });
        var samples = storage.DeleteNow(UiStorage.Samples, null);
        checks.Add(P, "clean_samples_keeps_records", !File.Exists(oldFrame) && !File.Exists(scanFrame)
            && !Directory.Exists(Path.GetDirectoryName(scanFrame)) && Directory.Exists(Path.Combine(root, "card-scan"))
            && Directory.Exists(Path.Combine(root, "run_logs", "samples")) && samples.FreedBytes == 500, new { samples.FreedBytes, samples.Files });
        var logs = storage.DeleteNow(UiStorage.Logs, null);
        checks.Add(P, "clean_logs_keeps_recent", !File.Exists(oldLog) && File.Exists(recentLog) && !File.Exists(runFile)
            && Directory.Exists(Path.Combine(root, "ui", "runs")) && logs.FreedBytes == 90, new { logs.FreedBytes, logs.Files });
        var missing = protectedFiles.Where(path => !File.Exists(path)).ToList();
        checks.Add(P, "protected_never_deleted", missing.Count == 0, missing);

        // ---- 自动清理: off = nothing pruned at start; on = AutoPrune (see below)
        var tenDays = Make("videos/maa-ten-days.mp4", 11, DateTime.UtcNow - TimeSpan.FromDays(10));
        var twentyDays = Make("run_logs/samples/s-20d/frame.png", 13, DateTime.UtcNow - TimeSpan.FromDays(20));
        var oldCache = Make("wing-cache/hand-cards.json", 7, DateTime.UtcNow - TimeSpan.FromDays(40));
        // 2026-12-24: a fault that the background work does not list must not leave 计算占用 / 清理中, which refuse every later clean
        var faultRoot = Path.Combine(output, "storage-fault", "dev_assets", "private");
        Directory.CreateDirectory(faultRoot);
        var faulty = new UiStorage(faultRoot, () => null, () => (false, 14), (_, _) => true)
            { ActiveFile = () => throw new COMException("storage-fault-fixture", unchecked((int)0x8001010E)) };
        bool Idle(UiStorage target)
        {
            var watch = System.Diagnostics.Stopwatch.StartNew();
            while (watch.ElapsedMilliseconds < 5_000 && target.Working) { Thread.Sleep(20); }
            return !target.Working;
        }
        faulty.Status(refresh: true);
        checks.Add(P, "scan_fault_returns_to_idle", Idle(faulty), faulty.Snapshot()["state"]?.ToString());
        var faultyClean = faulty.Clean(UiStorage.Logs);
        checks.Add(P, "clean_fault_returns_to_idle_and_reports", faultyClean is null && Idle(faulty)
            && faulty.Snapshot()["last"]?["ok"]?.GetValue<bool>() == false, faultyClean ?? faulty.Snapshot()["state"]?.ToString());
        faulty.ActiveFile = null;
        checks.Add(P, "clean_accepted_after_a_fault", faulty.Clean(UiStorage.Logs) is null && Idle(faulty)
            && faulty.Snapshot()["last"]?["ok"]?.GetValue<bool>() == true);
        var startup = new UiStorage(root, () => null, () => (false, 14), (_, _) => true);
        startup.Tick();
        startup.Wait(TimeSpan.FromSeconds(30));
        checks.Add(P, "auto_off_keeps_files", File.Exists(tenDays) && File.Exists(twentyDays));
        var pruneBusy = "engine_active";
        var pruner = new UiStorage(root, () => pruneBusy, () => (true, 14), (_, _) => true) { ActiveFile = () => activeVideo };
        pruner.Tick();                   // host start while a run is active: waits
        checks.Add(P, "prune_waits_for_run", !pruner.Working && File.Exists(twentyDays));
        pruneBusy = null;
        pruner.Tick();                   // run ended -> prune
        pruner.Wait(TimeSpan.FromSeconds(30));
        var last = pruner.Snapshot()["last"] as JsonObject;
        checks.Add(P, "prune_keeps_hand_cache", File.Exists(oldCache));
        checks.Add(P, "prune_by_age", File.Exists(tenDays) && !File.Exists(twentyDays) && File.Exists(activeVideo)
            && (string?)last?["op"] == "prune" && last?["freed_bytes"]?.GetValue<long>() == 13, last);
        checks.Add(P, "protected_never_deleted_after_prune", protectedFiles.All(File.Exists));

        // ---- router / protocol
        var schema = UiTaskSchema.LoadFromUiFolder(UiPaths.OutputUiFolder());
        long now = 0;
        var seq = 0;
        const string Home = "https://maa-ui.test/index.html";
        string Req(string cmd, string paramsJson) => $"{{\"v\":1,\"id\":\"s-{++seq}\",\"cmd\":\"{cmd}\",\"params\":{paramsJson}}}";
        bool Ok(string? reply) => reply is not null && (bool)JsonNode.Parse(reply)!["ok"]! == true;
        var store = new UiProfileStore(Path.Combine(output, "profile-storage.json"), schema);
        var bare = new UiMessageRouter(protocol, schema, store, () => now += 1000);
        checks.Add(P, "router_without_storage_refuses", !Ok(bare.Handle(Home, Req("storage.status", "{}"))));
        var router = new UiMessageRouter(protocol, schema, store, () => now += 1000) { Storage = storage };
        var status = router.Handle(Home, Req("storage.status", "{}"));
        checks.Add(P, "router_status", Ok(status) && JsonNode.Parse(status!)!["result"]!["storage"]!["auto"]!["days"]!.GetValue<int>() == 14, status);
        storage.Wait(TimeSpan.FromSeconds(30));
        checks.Add(P, "router_clean_needs_confirmed", !Ok(router.Handle(Home, Req("storage.clean", "{\"category\":\"videos\"}")))
            && !Ok(router.Handle(Home, Req("storage.clean", "{\"category\":\"profile\",\"confirmed\":true}"))));
        checks.Add(P, "router_auto_days_enum", !Ok(router.Handle(Home, Req("storage.auto", "{\"enabled\":true,\"days\":5}")))
            && Ok(router.Handle(Home, Req("storage.auto", "{\"enabled\":true,\"days\":30}"))) && auto && days == 30);
        var cleaned = router.Handle(Home, Req("storage.clean", "{\"category\":\"videos\",\"confirmed\":true}"));
        storage.Wait(TimeSpan.FromSeconds(30));
        checks.Add(P, "router_clean_accepted", Ok(cleaned) && !File.Exists(tenDays) && File.Exists(activeVideo)
            && (string?)(storage.Snapshot()["last"] as JsonObject)?["category"] == "videos", cleaned);
        checks.Add(P, "protected_never_deleted_after_router", protectedFiles.All(File.Exists) && File.Exists(outsideFile));

        var resetRepo = Path.Combine(output, "knowhow-reset");
        var resetData = Path.Combine(resetRepo, "dev_assets", "private");
        var resetOutput = Path.Combine(resetRepo, "host", "ui");
        var inventory = Make("dev_assets/private/knowhow/inventory.json", 10, baseDir: resetRepo);
        const string inventoryContents = """{"version":1,"books":[],"pending":[{"title":"new book"}]}""";
        File.WriteAllText(inventory, inventoryContents);
        var source = Make("ui/game-assets/knowhow.js", 11, baseDir: resetRepo);
        var mirror = Make("game-assets/knowhow.js", 12, baseDir: resetOutput);
        var resume = Make("knowhow-scan/knowhow-scan-20261129T020000Z-partial.json", 0, baseDir: resetData);
        File.WriteAllText(resume, """{"partial":true,"mode":"full","scan_id":"evidence","books_complete":3}""");
        var oldInvalid = Make("knowhow-scan/knowhow-scan-20261129T030000Z-partial.json", 0, baseDir: resetData);
        File.WriteAllText(oldInvalid, """{"partial":true,"mode":null,"scan_id":"unusable","books_complete":5}""");
        var diagnostic = Make("knowhow-scan/knowhow-scan-20261129T010000Z.json", 13, baseDir: resetData);
        var profile = Make("ui/profile.json", 14, baseDir: resetData);
        var reset = new UiKnowhowReset(resetRepo, resetOutput, () => busy is not null);
        var sync = new UiGameAssetSync(resetRepo, Path.Combine(resetOutput, "game-assets"));
        using var beforeScan = new UiKnowhowScanSupervisor(resetRepo, () => null, () => null);
        checks.Add(P, "knowhow_reset_has_resume_evidence", (int?)beforeScan.Status()["pending_resume"]?["books_read"] == 3);
        router.ResetKnowhow = () =>
        {
            var result = reset.Reset();
            if (result.Error is null) { beforeScan.InvalidateResume(); sync.InvalidateKnowhow(); }
            return result;
        };
        checks.Add(P, "knowhow_reset_requires_confirmation", !Ok(router.Handle(Home, Req("knowhow.scan.reset", "{}"))) && File.Exists(inventory));
        busy = "knowhow_scan_active";
        checks.Add(P, "knowhow_reset_refuses_active_writer", !Ok(router.Handle(Home, Req("knowhow.scan.reset", """{"confirmed":true}"""))) && File.Exists(inventory));
        busy = null;
        using (File.Open(mirror, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            var refused = reset.Reset();
            checks.Add(P, "knowhow_reset_rolls_back_on_locked_mirror", refused.Error is not null
                && new[] { inventory, source, mirror, resume }.All(File.Exists));
        }
        var cleared = router.Handle(Home, Req("knowhow.scan.reset", """{"confirmed":true}"""));
        using var afterScan = new UiKnowhowScanSupervisor(resetRepo, () => null, () => null);
        checks.Add(P, "knowhow_reset_backs_up_all_scan_data", Ok(cleared) && (int?)JsonNode.Parse(cleared!)?["result"]?["backed_up"] == 4
            && new[] { inventory, source, mirror, resume }.All(path => !File.Exists(path))
            && Directory.EnumerateFiles(Path.Combine(resetData, "knowhow-reset-backups"), "*", SearchOption.AllDirectories).Count() == 4,
            cleared);
        checks.Add(P, "knowhow_reset_preserves_pending_books_in_backup",
            Directory.EnumerateFiles(Path.Combine(resetData, "knowhow-reset-backups"), "inventory.json", SearchOption.AllDirectories)
                .Any(path => File.ReadAllText(path) == inventoryContents));
        checks.Add(P, "knowhow_reset_clears_resume_and_rendered_copy", sync.SyncNow().Count == 0
            && (int?)sync.Status()["modules"]?["knowhow.js"] == 1
            && beforeScan.Status()["pending_resume"] is null && afterScan.Status()["pending_resume"] is null);
        checks.Add(P, "knowhow_reset_preserves_settings_and_diagnostics",
            File.Exists(diagnostic) && File.Exists(profile) && File.Exists(oldInvalid));

        // ---- 清空持有卡数据 (UiCardReset): backs up owned-levels / inventory-scan (repo + output) and card-scan records
        var cardResetRepo = Path.Combine(output, "card-reset-repo");
        var cardResetOutput = Path.Combine(output, "card-reset-output");
        var cardResetData = Path.Combine(cardResetRepo, "dev_assets", "private");
        if (Directory.Exists(cardResetRepo)) { Directory.Delete(cardResetRepo, recursive: true); }
        if (Directory.Exists(cardResetOutput)) { Directory.Delete(cardResetOutput, recursive: true); }
        var cardLevelsSrc = Make("ui/game-assets/owned-levels.js", 11, baseDir: cardResetRepo);
        var cardInvSrc = Make("ui/game-assets/inventory-scan.js", 12, baseDir: cardResetRepo);
        var cardLevelsMirror = Make("game-assets/owned-levels.js", 11, baseDir: cardResetOutput);
        var cardInvMirror = Make("game-assets/inventory-scan.js", 12, baseDir: cardResetOutput);
        var cardPartial = Make("card-scan/card-scan-20261208T010000Z-partial.json", 0, baseDir: cardResetData);
        File.WriteAllText(cardPartial, """{"complete":false,"scan_id":"c1","scope":{"tabs":["support"],"categories":[],"stop_below_ssr":false},"tab_checkpoints":{"support":{"complete":false,"max_row":1}},"cards":{"2040010010":{}}}""");
        var cardFrameImg = Make("card-scan/card-scan-20261208T010000Z/frame-001.png", 10, baseDir: cardResetData);
        var cardReset = new UiCardReset(cardResetRepo, cardResetOutput, () => busy is not null);
        var cardSync = new UiGameAssetSync(cardResetRepo, Path.Combine(cardResetOutput, "game-assets"));
        using var cardScanBefore = new UiCardScanSupervisor(cardResetRepo, () => null, () => null,
            framesRoot: Path.Combine(cardResetData, "card-scan"), outputGameAssets: Path.Combine(cardResetOutput, "game-assets"));
        checks.Add(P, "card_reset_has_resume_evidence", (int?)cardScanBefore.Status()["pending_resume"]?["cards_read"] == 1);
        router.ResetCards = () =>
        {
            var r = cardReset.Reset();
            if (r.Error is null) { cardScanBefore.InvalidateResume(); cardSync.InvalidateCards(); }
            return r;
        };
        var wingFolder = Directory.CreateDirectory(Path.Combine(cardResetData, "wing-ui")).FullName;
        var wingMemory = Path.Combine(wingFolder, "memory.json");
        var wingLedger = Path.Combine(cardResetData, "wing-spend-ledger.json");
        File.WriteAllText(wingMemory, "memory");
        File.WriteAllText(wingLedger, "ledger");
        router.ResetWing = () => UiGameDock.ArchiveWingMemory(cardResetRepo, busy is not null);
        checks.Add(P, "wing_reset_requires_confirmation", !Ok(router.Handle(Home, Req("wing.memory.reset", "{}"))) && File.Exists(wingMemory));
        busy = "running";
        checks.Add(P, "wing_reset_refuses_active_writer", !Ok(router.Handle(Home, Req("wing.memory.reset", """{"confirmed":true}"""))) && File.Exists(wingMemory));
        busy = null;
        checks.Add(P, "wing_reset_keeps_history_and_ledger", Ok(router.Handle(Home, Req("wing.memory.reset", """{"confirmed":true}""")))
            && !File.Exists(wingMemory) && File.ReadAllText(wingLedger) == "ledger"
            && Directory.GetFiles(wingFolder, "memory-*-manual.json").Any(path => File.ReadAllText(path) == "memory"));
        checks.Add(P, "card_reset_requires_confirmation", !Ok(router.Handle(Home, Req("cards.scan.reset", "{}"))) && File.Exists(cardLevelsSrc));
        busy = "card_scan_active";
        checks.Add(P, "card_reset_refuses_active_writer", !Ok(router.Handle(Home, Req("cards.scan.reset", """{"confirmed":true}"""))) && File.Exists(cardLevelsSrc));
        busy = null;
        using (File.Open(cardLevelsMirror, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            var refused = cardReset.Reset();
            checks.Add(P, "card_reset_rolls_back_on_locked_mirror", refused.Error is not null
                && new[] { cardLevelsSrc, cardInvSrc, cardLevelsMirror, cardInvMirror, cardPartial }.All(File.Exists));
        }
        var cardCleared = router.Handle(Home, Req("cards.scan.reset", """{"confirmed":true}"""));
        using var cardScanAfter = new UiCardScanSupervisor(cardResetRepo, () => null, () => null,
            framesRoot: Path.Combine(cardResetData, "card-scan"), outputGameAssets: Path.Combine(cardResetOutput, "game-assets"));
        checks.Add(P, "card_reset_backs_up_all_scan_data", Ok(cardCleared) && (int?)JsonNode.Parse(cardCleared!)?["result"]?["backed_up"] == 5
            && new[] { cardLevelsSrc, cardInvSrc, cardLevelsMirror, cardInvMirror, cardPartial }.All(path => !File.Exists(path))
            && Directory.EnumerateFiles(Path.Combine(cardResetData, "card-reset-backups"), "*", SearchOption.AllDirectories).Count() == 5
            && File.Exists(cardFrameImg), cardCleared);
        checks.Add(P, "card_reset_clears_resume_and_invalidates_assets", cardSync.SyncNow().Count == 0
            && (int?)cardSync.Status()["modules"]?["owned-levels.js"] == 1
            && (int?)cardSync.Status()["modules"]?["inventory-scan.js"] == 1
            && cardScanBefore.Status()["pending_resume"] is null && cardScanAfter.Status()["pending_resume"] is null);

        // ---- 自动清理 (MAA-like): only the newest 20 failure snapshots (< 7 days) stay; samples 24 h, logs 7 days; the rest is untouched
        var capRoot = Path.Combine(output, "storage-cap", "dev_assets", "private");
        if (Directory.Exists(Path.Combine(output, "storage-cap"))) { Directory.Delete(Path.Combine(output, "storage-cap"), recursive: true); }
        var capNow = DateTime.UtcNow;
        string CapMake(string relative, int bytes, TimeSpan age)
        {
            var full = Path.Combine(capRoot, relative.Replace('/', Path.DirectorySeparatorChar));
            Directory.CreateDirectory(Path.GetDirectoryName(full)!);
            File.WriteAllBytes(full, new byte[bytes]);
            File.SetLastWriteTimeUtc(full, capNow - age);
            return full;
        }
        for (var i = 0; i < 30; i++) { CapMake($"run_logs/diagnostics/failures/{i:00}.png", 10, TimeSpan.FromHours(5 + i)); }
        var freshFailure = CapMake("run_logs/diagnostics/failures/fresh.png", 10, TimeSpan.FromMinutes(5));
        var weekOldFailure = CapMake("run_logs/diagnostics/failures/week.png", 10, TimeSpan.FromDays(8));
        var oldSample = CapMake("wing_unknown/20261101/old.png", 100, TimeSpan.FromDays(3));
        var daySample = CapMake("run_logs/samples/t-1/frame.png", 100, TimeSpan.FromHours(30));
        var newSample = CapMake("wing_unknown/20261102/new.png", 100, TimeSpan.FromHours(5));
        var oldScanFrame = CapMake("knowhow-scan/scan-9/frame.png", 100, TimeSpan.FromDays(2));
        var oldManual = CapMake("wing_samples/d/x.png", 100, TimeSpan.FromDays(60));
        var oldLogFile = CapMake("run_logs/2026-11-01.jsonl", 100, TimeSpan.FromDays(9));
        var weekLog = CapMake("run_logs/2026-11-30.jsonl", 100, TimeSpan.FromDays(3));
        var capVideo = CapMake("videos/keep.mp4", 1024, TimeSpan.FromDays(90));
        var capCache = CapMake("wing-cache/hand-cards.json", 10, TimeSpan.FromDays(90));
        var capProfile = CapMake("ui/profile.json", 10, TimeSpan.FromDays(90));
        var capLedger = CapMake("wing-spend-ledger.json", 10, TimeSpan.FromDays(90));
        var capProtected = new[] { capProfile, capLedger, CapMake("card-scan/card-scan-1.json", 10, TimeSpan.FromDays(90)),
            CapMake("ui-webview2-profile/EBWebView/Cookies", 10, TimeSpan.FromDays(90)), CapMake("knowhow/inventory.json", 10, TimeSpan.FromDays(90)) };
        var capOff = new UiStorage(capRoot, () => null, () => (false, UiStorage.DefaultDays), (_, _) => true, () => capNow);
        capOff.Tick();
        capOff.Wait(TimeSpan.FromSeconds(30));
        checks.Add(P, "auto_off_deletes_nothing", File.Exists(oldSample) && File.Exists(oldLogFile) && File.Exists(weekOldFailure));
        var capStorage = new UiStorage(capRoot, () => null, () => (true, UiStorage.DefaultDays), (_, _) => true, () => capNow);
        capStorage.Tick();
        capStorage.Wait(TimeSpan.FromSeconds(30));
        var failuresLeft = Directory.GetFiles(Path.Combine(capRoot, "run_logs", "diagnostics", "failures")).Length;
        checks.Add(P, "auto_failures_newest_20_within_7_days", failuresLeft == 20 && File.Exists(freshFailure) && !File.Exists(weekOldFailure), $"left={failuresLeft}");
        checks.Add(P, "auto_samples_24h", !File.Exists(oldSample) && !File.Exists(daySample) && !File.Exists(oldScanFrame) && File.Exists(newSample));
        checks.Add(P, "auto_logs_7_days", !File.Exists(oldLogFile) && File.Exists(weekLog));
        checks.Add(P, "auto_keeps_manual_videos_cache_protected", File.Exists(oldManual) && File.Exists(capVideo) && File.Exists(capCache) && capProtected.All(File.Exists));
        checks.Add(P, "auto_default_on", UiHostPrefs.Default.StorageAuto);
        var capPrefs = Path.Combine(output, "storage-cap-prefs.json");
        File.WriteAllText(capPrefs, "{\"width\":1680,\"height\":788,\"storage_cap_mb\":500,\"storage_days\":30}");   // an old file with the retired cap
        var oldPrefs = UiHostPrefs.Load(capPrefs);
        checks.Add(P, "prefs_old_cap_key_still_loads", oldPrefs.StorageAuto && oldPrefs.Width == 1680 && oldPrefs.StorageDays == 30);
        File.WriteAllText(capPrefs, "{\"storage_auto\":false}");
        checks.Add(P, "prefs_auto_off_is_kept", !UiHostPrefs.Load(capPrefs).StorageAuto);

        // ---- 空间清理 kinds: each row deletes only its own folders; recent (< 2 h), today's logs and protected files stay
        var kindTable = new (string Path, string Kind)[]
        {
            ("run_logs/diagnostics/failures/a.png", UiStorage.Failures), ("run_logs/diagnostics/b.png", UiStorage.Diag),
            ("run_logs/samples/x/f.png", UiStorage.Diag), ("wing_unknown/d/a.png", UiStorage.Diag), ("wing_timing_burst/d/00.png", UiStorage.Diag),
            ("ocr-eval/d/a.png", UiStorage.Diag), ("wing_samples/d/a.png", UiStorage.Manual), ("captures-20261011-164549Z/f.png", UiStorage.Manual),
            ("card-scan/card-scan-1/frame-001.png", UiStorage.ScanFrames), ("knowhow-scan/scan-1/frame-1.png", UiStorage.ScanFrames),
            ("run_logs/2026-10-01.jsonl", UiStorage.Logs), ("ui/runs/r/events.jsonl", UiStorage.Logs), ("videos/a.mp4", UiStorage.Videos),
            ("wing-cache/hand-cards.json", UiStorage.Cache),
        };
        var wrongKind = kindTable.Where(item => UiStorage.Classify(item.Path) is not { } c || UiStorage.KindOf(item.Path, c.Category) != item.Kind)
            .Select(item => item.Path).ToList();
        checks.Add(P, "kind_mapping", wrongKind.Count == 0, wrongKind);
        var kindRoot = Path.Combine(output, "storage-kinds", "dev_assets", "private");
        if (Directory.Exists(Path.Combine(output, "storage-kinds"))) { Directory.Delete(Path.Combine(output, "storage-kinds"), recursive: true); }
        var kindNow = DateTime.UtcNow;
        string KindMake(string relative, TimeSpan age)
        {
            var full = Path.Combine(kindRoot, relative.Replace('/', Path.DirectorySeparatorChar));
            Directory.CreateDirectory(Path.GetDirectoryName(full)!);
            File.WriteAllBytes(full, new byte[100]);
            File.SetLastWriteTimeUtc(full, kindNow - age);
            return full;
        }
        var oldAge = TimeSpan.FromDays(10);
        var kindOld = kindTable.ToDictionary(item => item.Kind + ":" + item.Path, item => KindMake(item.Path, oldAge));
        string OldOf(string kind) => string.Join("|", kindTable.Where(item => item.Kind == kind).Select(item => item.Path));
        var freshFiles = new[]
        {
            KindMake("run_logs/diagnostics/failures/fresh.png", TimeSpan.FromMinutes(30)), KindMake("wing_samples/d/fresh.png", TimeSpan.FromMinutes(90)),
            KindMake("card-scan/card-scan-1/fresh.png", TimeSpan.FromMinutes(10)), KindMake("run_logs/2026-12-03.jsonl", TimeSpan.FromHours(3)),
            KindMake("videos/fresh.mp4", TimeSpan.FromMinutes(5)), KindMake("wing-cache/fresh.json", TimeSpan.FromMinutes(5)),
        };
        var kindProtected = new[]
        {
            KindMake("ui/profile.json", oldAge), KindMake("ui-webview2-profile/EBWebView/Cookies", oldAge), KindMake("webview2-profile/Default/Cache/data_0", oldAge),
            KindMake("card-scan/card-scan-20261008T222234Z.json", oldAge), KindMake("knowhow-scan/knowhow-scan-1-partial.json", oldAge),
            KindMake("knowhow/inventory.json", oldAge), KindMake("wing-ui/memory.json", oldAge), KindMake("wing-spend-ledger.json", oldAge),
            KindMake("readings/readings.json", oldAge), KindMake("resource_native/x.bin", oldAge), KindMake("models/m.onnx", oldAge),
            KindMake("shinycolorsdb/x.json", oldAge), KindMake("run_logs/host-spend-2026-10-02.jsonl", oldAge), KindMake("daily_shop/2026-10-13.json", oldAge),
            KindMake("translation/sc-text/story.sqlite", oldAge), KindMake("translation/.sctranslation-download.zip", oldAge),
            KindMake("stage283/session.json", oldAge),
        };
        checks.Add(P, "translation_library_protected", UiStorage.IsProtected("translation/sc-text/common.csv")
            && UiStorage.IsProtected("translation/sc-text/story.sqlite"));
        checks.Add(P, "stage283_session_protected", UiStorage.IsProtected("stage283/session.json"));
        var kindStorage = new UiStorage(kindRoot, () => null, () => (false, UiStorage.DefaultDays), (_, _) => true);
        var kindScan = kindStorage.ScanNow();
        JsonNode KindRow(JsonObject scanned, string key) => scanned["kinds"]!.AsArray().First(c => (string?)c!["key"] == key)!;
        checks.Add(P, "scan_reports_kinds", KindRow(kindScan, UiStorage.Diag)["files"]!.GetValue<long>() == 5
            && KindRow(kindScan, UiStorage.Diag)["bytes"]!.GetValue<long>() == 500 && KindRow(kindScan, UiStorage.Manual)["files"]!.GetValue<long>() == 3
            && KindRow(kindScan, UiStorage.Manual)["cleanable_files"]!.GetValue<long>() == 2   // the 90-minute-old frame is counted but not cleanable
            && KindRow(kindScan, UiStorage.Failures)["oldest"] is not null && KindRow(kindScan, UiStorage.Logs)["cleanable_files"]!.GetValue<long>() == 2, kindScan["kinds"]);
        var kindBusy = new UiStorage(kindRoot, () => "engine_active", () => (false, 14), (_, _) => true);
        checks.Add(P, "kind_clean_refused_while_running", kindBusy.Clean(UiStorage.Failures) == UiStorage.BusyText("engine_active")
            && kindOld.Values.All(File.Exists));
        int Left(string kind) => kindTable.Count(item => item.Kind == kind && File.Exists(kindOld[item.Kind + ":" + item.Path]));
        foreach (var kind in new[] { UiStorage.Failures, UiStorage.Diag, UiStorage.Manual, UiStorage.ScanFrames })
        {
            var before = kindOld.ToDictionary(pair => pair.Key, pair => File.Exists(pair.Value));
            var result = kindStorage.DeleteNow(kind, null);
            var others = kindOld.Where(pair => !pair.Key.StartsWith(kind + ":")).All(pair => File.Exists(pair.Value) == before[pair.Key]);
            checks.Add(P, "kind_clean_" + kind, Left(kind) == 0 && others && result.Files == kindTable.Count(item => item.Kind == kind), OldOf(kind));
        }
        checks.Add(P, "kind_clean_keeps_recent", freshFiles.Take(4).All(File.Exists) && File.Exists(freshFiles[4]) && File.Exists(freshFiles[5])
            && Directory.Exists(Path.Combine(kindRoot, "card-scan")));
        var kindAll = kindStorage.DeleteNow(null, null);
        var allGone = new[] { UiStorage.Logs, UiStorage.Videos, UiStorage.Cache }.All(kind => Left(kind) == 0);
        checks.Add(P, "kind_clean_all", allGone && freshFiles.All(File.Exists) && kindAll.Files == 4 && kindProtected.All(File.Exists)
            && kindStorage.Clean("failures") is null, new { kindAll.Files });
        kindStorage.Wait(TimeSpan.FromSeconds(30));
        checks.Add(P, "kind_clean_protected_never_deleted", kindProtected.All(File.Exists) && kindStorage.Clean("webview2-profile") is not null);
        // 手动采样 is never touched by 自动清理 or the cap, only by its own 清理
        var manualOld = KindMake("wing_samples/d/keep-me.png", TimeSpan.FromDays(60));
        var autoStorage = new UiStorage(kindRoot, () => null, () => (true, 7), (_, _) => true);
        autoStorage.DeleteNow(null, kindNow - TimeSpan.FromDays(7));
        autoStorage.AutoPrune();
        checks.Add(P, "manual_samples_not_auto_pruned", File.Exists(manualOld));
        checks.Add(P, "kind_clean_manual_by_hand", autoStorage.DeleteNow(UiStorage.Manual, null).Files == 1 && !File.Exists(manualOld));

        // ---- host prefs: missing key = on, retention default 14, invalid days fall back
        var prefsPath = Path.Combine(output, "storage-prefs.json");
        File.WriteAllText(prefsPath, "{\"width\":1680,\"height\":788}");
        var loaded = UiHostPrefs.Load(prefsPath);
        checks.Add(P, "prefs_storage_default_on", UiHostPrefs.Default.StorageAuto && UiHostPrefs.Default.StorageDays == 14
            && loaded.StorageAuto && loaded.StorageDays == 14);
        var on = UiHostPrefs.Default with { StorageAuto = true, StorageDays = 7 };
        checks.Add(P, "prefs_storage_round_trip", on.Save(prefsPath) && UiHostPrefs.Load(prefsPath) == on, File.ReadAllText(prefsPath));
        File.WriteAllText(prefsPath, "{\"storage_auto\":true,\"storage_days\":9}");
        checks.Add(P, "prefs_storage_invalid_days", UiHostPrefs.Load(prefsPath).StorageDays == 14 && UiHostPrefs.Load(prefsPath).StorageAuto);

        if (junctionMade) { try { Directory.Delete(junction); } catch (IOException) { } }
    }

    // ---- a real NTFS junction (mount point) without starting a process: FSCTL_SET_REPARSE_POINT on an empty folder.
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool DeviceIoControl(SafeFileHandle device, uint code, byte[] input, int inputSize, IntPtr output, int outputSize,
        out int returned, IntPtr overlapped);

    private static bool MakeJunction(string link, string target)
    {
        Directory.CreateDirectory(link);
        var substitute = Encoding.Unicode.GetBytes(@"\??\" + Path.GetFullPath(target));
        var print = Encoding.Unicode.GetBytes(Path.GetFullPath(target));
        var dataLength = 8 + substitute.Length + 2 + print.Length + 2;
        var buffer = new byte[8 + dataLength];
        BitConverter.GetBytes(0xA0000003u).CopyTo(buffer, 0);                         // IO_REPARSE_TAG_MOUNT_POINT
        BitConverter.GetBytes((ushort)dataLength).CopyTo(buffer, 4);
        BitConverter.GetBytes((ushort)0).CopyTo(buffer, 8);                            // substitute name offset
        BitConverter.GetBytes((ushort)substitute.Length).CopyTo(buffer, 10);
        BitConverter.GetBytes((ushort)(substitute.Length + 2)).CopyTo(buffer, 12);     // print name offset
        BitConverter.GetBytes((ushort)print.Length).CopyTo(buffer, 14);
        substitute.CopyTo(buffer, 16);
        print.CopyTo(buffer, 16 + substitute.Length + 2);
        using var handle = CreateFileW(link, 0x40000000, 0, IntPtr.Zero, 3, 0x02000000 | 0x00200000, IntPtr.Zero);
        if (handle.IsInvalid) { return false; }
        var ok = DeviceIoControl(handle, 0x000900A4, buffer, buffer.Length, IntPtr.Zero, 0, out _, IntPtr.Zero);
        handle.Close();
        return ok && File.GetAttributes(link).HasFlag(FileAttributes.ReparsePoint) && File.Exists(Path.Combine(link, "keep.mp4"));
    }
}
