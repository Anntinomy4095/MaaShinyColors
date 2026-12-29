using System.Diagnostics;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>Offline updater fixtures only; never invokes the real card updater or a game session.</summary>
internal static class UiCardLibrarySelfTest
{
    internal static string Run(string output)
    {
        var checks = new JsonArray();
        void Check(string name, bool pass, string? detail = null)
        {
            checks.Add(new JsonObject { ["check"] = name, ["pass"] = pass });
            if (!pass) { throw new InvalidOperationException("card-library self-test failed: " + name + " " + detail); }
        }
        var root = Path.Combine(output, "card-library-" + Guid.NewGuid().ToString("N"));
        var assets = Path.Combine(root, "ui", "game-assets");
        var destination = Path.Combine(root, "host", "ui", "game-assets");
        Directory.CreateDirectory(assets);
        Directory.CreateDirectory(destination);
        var reportPath = Path.Combine(root, "fixture-report.json");
        var releasePath = Path.Combine(root, "release.fixture");
        var childPidPath = Path.Combine(root, "child.pid");
        var historicalPath = Path.Combine(root, "dev_assets", "private", "shinycolorsdb", "last-update.json");
        var stopPath = Path.Combine(root, "dev_assets", "private", "shinycolorsdb", UiCardLibrary.StopFileName);
        foreach (var name in new[] { "manifest.json", "manifest.js", "cards/a.json", "items/a.json", "icons/a.webp" })
        {
            var path = Path.Combine(assets, name.Replace('/', Path.DirectorySeparatorChar));
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllText(path, "public-" + name);
        }
        foreach (var name in new[] { "owned-levels.js", "book-library.js", "team-proposal.js", "inventory-scan.js" })
        {
            File.WriteAllText(Path.Combine(assets, name), "should-not-publish");
            File.WriteAllText(Path.Combine(destination, name), "personal-kept");
        }
        string scenario = "success";
        ProcessStartInfo Child()
        {
            var events = new JsonArray();
            if (scenario == "batches")
            {
                var catalog = new JsonObject { ["event"] = "card_library_progress", ["phase"] = "catalog",
                    ["catalog_done"] = 33, ["catalog_total"] = 33, ["step"] = "verify", ["verify_done"] = 800, ["verify_total"] = 1548 };
                events.Add(catalog);
                var iconProgress = new JsonObject { ["event"] = "card_library_progress", ["phase"] = "icons", ["updated_icons"] = 25, ["total_icons"] = 50 };
                events.Add(iconProgress);
                var owned = new JsonObject { ["event"] = "card_library_progress", ["phase"] = "owned", ["icons_ready"] = true,
                    ["owned_known"] = true, ["owned_done"] = 5, ["owned_total"] = 10, ["rest_done"] = 0, ["rest_total"] = 230, ["eta_s"] = 240 };
                events.Add(owned);
                foreach (var count in new[] { 100, 200, 240 })
                {
                    var progress = new JsonObject { ["event"] = "card_library_progress", ["phase"] = "cards", ["updated_cards"] = count, ["total_cards"] = 240,
                        ["step"] = "details", ["attempt"] = 2, ["attempts"] = 4, ["retry_kind"] = "network" };
                    events.Add(progress);
                }
            }
            if (scenario == "connect")
            {
                var connect = new JsonObject { ["event"] = "card_library_progress", ["phase"] = "catalog", ["step"] = "connect" };
                events.Add(connect);
            }
            if (scenario == "items")
            {
                var items = new JsonObject { ["event"] = "card_library_progress", ["phase"] = "items",
                    ["items_done"] = 7, ["items_total"] = 11, ["icons_ready"] = true };
                events.Add(items);
            }
            var info = UiSelfTest.FakeWorker(root, scenario, stopPath, releasePath, childPidPath, reportPath,
                                             events.ToJsonString());
            info.RedirectStandardInput = false;
            return info;
        }
        JsonObject Report(string status = "updated", bool complete = true, int updated = 4) => new()
        {
            ["status"] = status, ["checked_at"] = "2026-10-18T00:00:00Z", ["complete"] = complete,
            ["cards_complete"] = complete, ["previous_cards"] = 1467, ["local_cards"] = 1471,
            ["catalog_cards"] = 1471, ["updated_cards"] = updated, ["remaining_cards"] = complete ? 0 : 20,
            ["added"] = new JsonArray("a", "b", "c"), ["changed"] = new JsonArray("d"),
            ["icons"] = new JsonObject { ["failed"] = new JsonArray(), ["stopped"] = false },
        };
        void WriteReport(JsonObject report) => File.WriteAllText(reportPath, report.ToJsonString());
        bool Until(Func<bool> predicate, int timeout = 15_000)
        {
            var watch = Stopwatch.StartNew();
            while (watch.ElapsedMilliseconds < timeout)
            {
                if (predicate()) { return true; }
                Thread.Sleep(20);
            }
            return predicate();
        }
        JsonObject Wait(UiCardLibrary service)
        {
            Check("fixture_completes_" + scenario, Until(() => (string?)service.Status()["state"] != "running"), service.Status().ToJsonString());
            return service.Status();
        }
        bool Alive(int pid)
        {
            try { using var process = Process.GetProcessById(pid); return !process.HasExited; }
            catch (ArgumentException) { return false; }
        }
        int? ChildPid()   // the fixture child may still hold the file open while writing it
        {
            try { return int.TryParse(File.ReadAllText(childPidPath), out var pid) ? pid : null; }
            catch (IOException) { return null; }
        }

        using (var service = new UiCardLibrary(root, Child, destination))
        {
            var changedCount = 0;
            service.Changed += () => Interlocked.Increment(ref changedCount);
            Check("missing_report_idle_supported", (bool?)service.Status()["supported"] == true
                && (string?)service.Status()["state"] == "idle" && service.Status()["last"] is null);
            WriteReport(Report());
            Check("start_without_game_connection", service.Start() is null);
            var status = Wait(service);
            Check("success_summary", (string?)status["state"] == "done" && (int?)status["finished_seq"] == 1
                && (int?)status["last"]?["local_cards"] == 1471 && (int?)status["last"]?["added_cards"] == 3
                && (int?)status["last"]?["changed_cards"] == 1);
            Check("public_manifest_and_folders_synced", File.ReadAllText(Path.Combine(destination, "manifest.js")) == "public-manifest.js"
                && File.ReadAllText(Path.Combine(destination, "cards", "a.json")) == "public-cards/a.json"
                && File.Exists(Path.Combine(destination, "items", "a.json")) && File.Exists(Path.Combine(destination, "icons", "a.webp")));
            Check("personal_modules_preserved", new[] { "owned-levels.js", "book-library.js", "team-proposal.js", "inventory-scan.js" }
                .All(name => File.ReadAllText(Path.Combine(destination, name)) == "personal-kept"));

            var unchanged = Report("unchanged", updated: 0);
            unchanged["catalog_check"] = "recent";
            unchanged["icons"]!["reused"] = true;
            WriteReport(unchanged);
            File.Delete(Path.Combine(destination, "icons", "a.webp"));
            using (File.OpenRead(Path.Combine(destination, "cards", "a.json")))
            {
                service.Start(); status = Wait(service);
            }
            Check("recent_check_keeps_open_thumbnail_and_repairs_missing_copy",
                (bool?)status["last"]?["images_reused"] == true && (string?)status["last"]?["catalog_check"] == "recent"
                && File.Exists(Path.Combine(destination, "icons", "a.webp")) && (string?)status["state"] == "done");
            Check("unchanged_is_done_and_sequence_advances", (string?)status["state"] == "done" && (int?)status["finished_seq"] == 2
                && (string?)status["last"]?["status"] == "unchanged");

            // 2026-12-24: publishing runs outside the lock and is a visible step; Status() stays available meanwhile
            var sawPublish = false;
            void Watch() { if ((string?)service.Status()["step"] == "publish") { sawPublish = true; } }
            service.Changed += Watch;
            service.Start(); status = Wait(service);
            service.Changed -= Watch;
            Check("publish_is_a_visible_step", sawPublish && status["step"] is null && (string?)status["state"] == "done");
            var iconsFailed = Report("stopped");
            iconsFailed["complete"] = false;
            iconsFailed["icons"]!["failed"] = new JsonArray("missing-icon");
            WriteReport(iconsFailed); scenario = "partial-exit";
            service.Start(); status = Wait(service);
            Check("icon_failure_nonzero_with_complete_cards_is_partial", (string?)status["state"] == "partial"
                && (bool?)status["last"]?["cards_complete"] == true && (int?)status["last"]?["icons_failed"] == 1);
            iconsFailed["icons"]!["failed"] = new JsonArray();
            iconsFailed["icons"]!["stopped"] = true;
            WriteReport(iconsFailed);
            service.Start(); status = Wait(service);
            Check("icon_stop_with_complete_cards_is_partial", (string?)status["state"] == "partial" && (bool?)status["last"]?["icons_stopped"] == true);
            iconsFailed["icons"]!["stopped"] = "download_budget_exhausted";
            WriteReport(iconsFailed);
            service.Start(); status = Wait(service);
            Check("icon_string_budget_stop_is_partial", (string?)status["state"] == "partial" && (bool?)status["last"]?["icons_stopped"] == true
                && (bool?)status["last"]?["cards_complete"] == true);

            WriteReport(Report("stopped", complete: false, updated: 100));
            service.Start(); status = Wait(service);
            Check("enabled_card_batches_retained_as_partial", (string?)status["state"] == "partial"
                && (int?)status["last"]?["updated_cards"] == 100 && (int?)status["last"]?["remaining_cards"] == 20);

            var lastBeforeProgress = service.Status()["last"]?.ToJsonString();
            scenario = "batches"; WriteReport(Report(updated: 240));
            service.Start();
            Check("first_install_progress_before_final_report", Until(() => (int?)service.Status()["updated_cards"] == 100)
                && (string?)service.Status()["phase"] == "cards" && (int?)service.Status()["total_cards"] == 240
                && (int?)service.Status()["catalog_done"] == 33 && (int?)service.Status()["catalog_total"] == 33
                && (int?)service.Status()["updated_icons"] == 25 && (int?)service.Status()["total_icons"] == 50
                && service.Status()["last"]?.ToJsonString() == lastBeforeProgress);
            // 2026-12-15: per-step progress (owned first) and icons-ready reach the panel while details download
            Check("owned_step_progress_and_icons_ready", (int?)service.Status()["owned_done"] == 5
                && (int?)service.Status()["owned_total"] == 10 && (bool?)service.Status()["owned_known"] == true
                && (int?)service.Status()["rest_total"] == 230 && (int?)service.Status()["eta_s"] == 240
                && (bool?)service.Status()["icons_ready"] == true && service.IconsReady);
            Check("step_progress_reaches_the_panel", (string?)service.Status()["step"] == "details"
                && (int?)service.Status()["verify_done"] == 800 && (int?)service.Status()["verify_total"] == 1548
                && (int?)service.Status()["attempt"] == 2 && (int?)service.Status()["attempts"] == 4
                && (string?)service.Status()["retry_kind"] == "network");
            Check("duplicate_start_rejected", service.Start() == "already_running");
            File.WriteAllText(releasePath, "go"); status = Wait(service); File.Delete(releasePath);
            Check("first_install_multiple_batches_complete", (string?)status["state"] == "done" && (int?)status["last"]?["updated_cards"] == 240);

            scenario = "items";
            var missingItems = Report();
            missingItems["icons"]!["items_failed"] = 2;
            WriteReport(missingItems);
            service.Start();
            Check("item_progress_does_not_block_scan", Until(() => (string?)service.Status()["phase"] == "items")
                && (int?)service.Status()["items_done"] == 7 && (int?)service.Status()["items_total"] == 11
                && (int?)service.Status()["catalog_done"] == 0 && service.IconsReady);
            File.WriteAllText(releasePath, "go"); status = Wait(service); File.Delete(releasePath);
            Check("item_failures_counted_separately", (int?)status["last"]?["items_failed"] == 2
                && (int?)status["last"]?["icons_failed"] == 0);

            scenario = "verbose";
            var verbose = Report(); verbose["fixture_padding"] = new string('x', 100_000); WriteReport(verbose);
            service.Start(); status = Wait(service);
            Check("stdout_and_stderr_drained_without_blocking", (string?)status["state"] == "done");

            var lastBeforeFailure = service.Status()["last"]?.ToJsonString();
            var changedBefore = Volatile.Read(ref changedCount);
            scenario = "nonzero"; WriteReport(Report()); service.Start(); status = Wait(service);
            Check("nonzero_does_not_claim_success_and_preserves_local_summary", (string?)status["state"] == "failed"
                && (string?)status["error"] == "exit_3" && status["last"]?.ToJsonString() == lastBeforeFailure
                && Volatile.Read(ref changedCount) > changedBefore);
            var detailedFailure = Report("stopped", complete: false, updated: 0); detailedFailure["error"] = "catalog_http_503";
            WriteReport(detailedFailure); service.Start(); status = Wait(service);
            Check("error_detail_surfaced_on_failure", (string?)status["state"] == "failed"
                && (string?)status["error"] == "exit_3" && (string?)status["error_detail"] == "catalog_http_503");
            scenario = "bad"; service.Start(); status = Wait(service);
            Check("invalid_json_preserves_old_summary_without_claiming_success", (string?)status["state"] == "failed"
                && (string?)status["error"] == "invalid_report" && status["last"]?.ToJsonString() == lastBeforeFailure);
            scenario = "wait"; service.Start();
            Check("stop_accepted_once", service.RequestStop() && !service.RequestStop()); status = Wait(service);
            Check("stop_finishes_without_retries", (string?)status["state"] == "stopped" && status["last"]?.ToJsonString() == lastBeforeFailure);

            // 2026-12-15 (user): pause stops after the current request, keeps the cache, and 继续 is a normal start
            var paused = Report("paused", complete: false, updated: 30); paused["resumable"] = true;
            scenario = "pause"; WriteReport(paused); service.Start();
            Check("pause_writes_stop_file_once", service.RequestPause() && !service.RequestPause() && File.Exists(stopPath)
                && (bool?)service.Status()["pausing"] == true);
            status = Wait(service);
            Check("pause_finishes_as_resumable_with_summary", (string?)status["state"] == "paused" && (bool?)status["resumable"] == true
                && (int?)status["last"]?["updated_cards"] == 30);
            WriteReport(Report()); scenario = "success";
            Check("resume_clears_stop_file_and_continues", service.Start() is null && !File.Exists(stopPath));
            status = Wait(service);
            Check("resumed_run_completes", (string?)status["state"] == "done");
            var network = Report("stopped", complete: false, updated: 0);
            network["error_kind"] = "network"; network["error"] = "urlopen error"; network["resumable"] = true;
            scenario = "network"; WriteReport(network); service.Start(); status = Wait(service);
            Check("network_stop_is_resumable_failure", (string?)status["state"] == "failed" && (string?)status["error"] == "network"
                && (bool?)status["resumable"] == true && (bool?)status["last"]?["resumable"] == true);

            // 2026-10-31: reading the library refreshes it when the last check is older than AutoInterval.
            var now = DateTimeOffset.UtcNow;
            // 2026-11-22 (new install): without local card icons a recent check is never "fresh"
            var icons = Path.Combine(root, "ui", "game-assets", "manifest.json");
            var iconsBefore = File.Exists(icons) ? File.ReadAllText(icons) : "{}";
            File.Delete(icons);
            Check("missing_icons_are_never_fresh", service.AssetsMissing && service.StartIfStale(now) is null);
            File.WriteAllText(releasePath, "go"); Wait(service); File.Delete(releasePath);
            Directory.CreateDirectory(Path.GetDirectoryName(icons)!); File.WriteAllText(icons, iconsBefore);
            Check("auto_refresh_skips_a_fresh_check", !service.AssetsMissing && service.StartIfStale(now) == "fresh");
            var later = now + UiCardLibrary.AutoInterval + TimeSpan.FromMinutes(1);
            scenario = "wait";
            Check("auto_refresh_starts_when_stale", service.StartIfStale(later) is null && (bool?)service.Status()["auto"] == true
                && service.StartIfStale(later) == "already_running");
            Check("run_stops_only_the_auto_refresh", service.StopAuto()); status = Wait(service);
            Check("stopped_auto_refresh_retries_on_next_read", (string?)status["state"] == "stopped" && service.StartIfStale(later) is null);
            File.WriteAllText(releasePath, "go"); status = Wait(service); File.Delete(releasePath);
            Check("tried_auto_refresh_waits_an_interval", service.StartIfStale(later + TimeSpan.FromMinutes(1)) == "fresh");
            service.Start();
            Check("manual_update_is_not_auto_and_not_stopped", (bool?)service.Status()["auto"] == false && !service.StopAuto());
            File.WriteAllText(releasePath, "go"); Wait(service); File.Delete(releasePath);
        }

        scenario = "tree"; WriteReport(Report());
        var disposed = new UiCardLibrary(root, Child, destination);
        try
        {
            disposed.Start();
            Check("disposal_fixture_child_started", Until(() => ChildPid() is not null));
            var childPid = ChildPid() ?? -1;
            disposed.Dispose();
            var exited = Until(() => !Alive(childPid));
            var finalState = (string?)disposed.Status()["state"];
            var refused = disposed.Start();
            Check("dispose_kills_descendant_and_prevents_restart", exited && finalState == "stopped" && refused == "disposed",
                  $"exited={exited}, state={finalState}, start={refused}");
        }
        finally { disposed.Dispose(); }

        Directory.CreateDirectory(Path.GetDirectoryName(historicalPath)!);
        var historical = Report("updated", updated: 4); historical.Remove("cards_complete"); historical.Remove("local_cards");
        historical["added"] = new JsonArray("a", "b", "c", "d"); historical["changed"] = new JsonArray("existing-card");
        historical["pending"] = new JsonArray("a", "b", "c", "d"); // Original plan retained by the old successful updater.
        File.WriteAllText(historicalPath, historical.ToJsonString());
        using (var service = new UiCardLibrary(root, Child, destination))
        {
            Check("legacy_report_summary_loaded_with_new_cards_only", (bool?)service.Status()["last"]?["cards_complete"] == true
                && (int?)service.Status()["last"]?["local_cards"] == 1471 && (int?)service.Status()["finished_seq"] == 0);
            scenario = "bad"; var previous = service.Status()["last"]?.ToJsonString(); service.Start(); var status = Wait(service);
            Check("failed_update_preserves_historical_local_library_summary", (string?)status["state"] == "failed"
                && status["last"]?.ToJsonString() == previous);
        }
        historical["status"] = "stopped"; historical["complete"] = false; historical["cards_complete"] = false;
        historical["remaining_cards"] = 3; historical["updated_cards"] = 2;
        historical["pending"] = new JsonArray("c", "d", "existing-card");
        File.WriteAllText(historicalPath, historical.ToJsonString());
        using (var service = new UiCardLibrary(root, Child, destination))
        {
            Check("legacy_partial_report_counts_only_enabled_added_cards", (int?)service.Status()["last"]?["local_cards"] == 1469
                && (bool?)service.Status()["last"]?["cards_complete"] == false);
        }
        var indexPath = Path.Combine(Path.GetDirectoryName(historicalPath)!, "library-index.json");
        File.WriteAllText(indexPath, "{\"version\":1,\"todo\":{\"new\":[\"2040100200\",\"2040100210\"],\"icons\":[\"1040020080\"]}}");
        using (var service = new UiCardLibrary(root, Child, destination))
        {
            Check("todo_counts_known_at_start", (int?)service.Status()["todo"]?["new"] == 2 && (int?)service.Status()["todo"]?["icons"] == 1
                && (int?)service.Status()["todo"]?["details"] == 0);
            File.WriteAllText(indexPath, "{\"version\":1,\"todo\":{\"new\":[],\"details\":[\"2040100200\"]}}");
            var raised = false; service.Changed += () => raised = true;
            service.ReloadTodo();
            Check("startup_check_result_reaches_the_panel", raised && (int?)service.Status()["todo"]?["new"] == 0
                && (int?)service.Status()["todo"]?["details"] == 1);
            File.WriteAllText(indexPath, "{\"todo\":{}}");
            scenario = "success"; WriteReport(Report()); service.Start(); var status = Wait(service);
            Check("finished_update_clears_todo", (int?)status["todo"]?["details"] == 0);
            File.WriteAllText(indexPath, "corrupt"); service.ReloadTodo();
            Check("damaged_index_is_ignored", service.Status()["todo"] is null);
        }
        File.Delete(indexPath);
        File.WriteAllText(historicalPath, "corrupt");
        using (var service = new UiCardLibrary(root, Child, destination))
        { Check("invalid_historical_report_ignored", service.Status()["last"] is null); }

        var installed = new JsonObject
        {
            ["cards"] = new JsonArray(new JsonObject { ["id"] = "2040100200" }),
            ["p_cards"] = new JsonArray(new JsonObject { ["id"] = "1040020080", ["thumb_source"] = "wiki" }),
        };
        File.WriteAllText(Path.Combine(assets, "manifest.json"), installed.ToJsonString());
        var oldReport = Report();
        oldReport["icons"]!["failed"] = new JsonArray(new JsonObject { ["card_id"] = "1040020080" });
        File.WriteAllText(historicalPath, oldReport.ToJsonString());
        File.WriteAllText(Path.Combine(assets, "cards", "2040100200.png"), "support");
        using (var missing = new UiCardLibrary(root, Child, destination))
        {
            Check("missing_image_still_reported", !missing.HasScanImages() && (int?)missing.Status()["last"]?["icons_failed"] == 1);
            Check("installed_manifest_replaces_previous_version", File.ReadAllText(Path.Combine(destination, "manifest.json")) == installed.ToJsonString());
        }
        File.WriteAllText(Path.Combine(assets, "cards", "1040020080.png"), "wiki");
        using (var local = new UiCardLibrary(root, Child, destination))
        {
            Check("installed_wiki_image_resolves_old_failure", local.HasScanImages() && (int?)local.Status()["last"]?["icons_failed"] == 0);
        }

        var fakePython = Path.Combine(root, ".venv", "Scripts", "python.exe");
        Directory.CreateDirectory(Path.GetDirectoryName(fakePython)!); File.WriteAllText(fakePython, "never executed");
        using (var service = new UiCardLibrary(root, outputGameAssets: destination))
        {
            var command = service.DefaultCommand();
            Check("fixed_background_command", command.FileName == fakePython && command.WorkingDirectory == root
                && command.CreateNoWindow && !command.UseShellExecute && command.RedirectStandardOutput && command.RedirectStandardError
                && command.ArgumentList.SequenceEqual(new[] { "-X", "utf8", "tools/update_card_library.py", "--fetch", "--all", "--with-icons", "--progress-json" }));
            Check("stall_watchdog_replaces_fixed_timeout", UiCardLibrary.DefaultStallTimeout == TimeSpan.FromMinutes(5)
                && UiCardLibrary.DefaultPauseGrace == TimeSpan.FromSeconds(60)
                && service.StopFile == Path.Combine(root, "dev_assets", "private", "shinycolorsdb", "pause.request"));
        }
        // 2026-12-24: a listener that throws (a window touched from this pool thread) must not end the progress reader,
        // the run or the other listeners; the fault goes to the host error log.
        scenario = "batches"; WriteReport(Report(updated: 240)); File.WriteAllText(releasePath, "go");
        using (var service = new UiCardLibrary(root, Child, destination))
        {
            var heard = 0; var progressSeen = false;
            void Broken() => throw new InvalidOperationException("listener-fault-fixture");
            void Healthy()
            {
                Interlocked.Increment(ref heard);
                if ((int?)service.Status()["total_cards"] == 240 && (string?)service.Status()["phase"] == "cards") { progressSeen = true; }
            }
            service.Changed += Broken;
            service.Changed += Healthy;
            Check("throwing_listener_does_not_refuse_start", service.Start() is null);
            var status = Wait(service);
            Check("throwing_listener_does_not_break_the_update", (string?)status["state"] == "done"
                && (int?)status["last"]?["updated_cards"] == 240 && !service.Running, status.ToJsonString());
            Check("other_listeners_still_receive_progress", progressSeen && Until(() => Volatile.Read(ref heard) >= 3));
            // The final status notification can still be appending to the same log.
            var logs = Path.Combine(root, "dev_assets", "private", "run_logs");
            Check("listener_fault_is_logged", Until(() => Directory.Exists(logs) &&
                Directory.EnumerateFiles(logs, "host-errors-*.jsonl").Any(path =>
                {
                    using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
                    using var reader = new StreamReader(stream);
                    return reader.ReadToEnd().Contains("listener-fault-fixture");
                })));
        }
        File.Delete(releasePath);
        // 2026-12-24 reports: half an hour at 「检查更新…」. A COM fault from the status listener ended the progress reader,
        // Supervise() left without Finish() and the state stayed running / connect. Start() raises on the caller's
        // thread, so the fault is limited to the other threads, as with a real window.
        foreach (var (name, fault) in new (string, Func<Exception>)[]
        {
            ("wrong_thread", () => new System.Runtime.InteropServices.COMException("wrong-thread-fixture", unchecked((int)0x8001010E))),
            ("no_interface", () => new InvalidCastException("no-interface-fixture", unchecked((int)0x80004002))),
            ("disconnected", () => new System.Runtime.InteropServices.COMException("disconnected-fixture", unchecked((int)0x80010108))),
        })
        {
            scenario = "connect"; WriteReport(Report());
            using var service = new UiCardLibrary(root, Child, destination);
            var caller = Environment.CurrentManagedThreadId; var thrown = 0;
            service.Changed += () =>
            {
                if (Environment.CurrentManagedThreadId == caller) { return; }
                Interlocked.Increment(ref thrown);
                throw fault();
            };
            service.Start(); var status = Wait(service);
            Check("com_fault_" + name + "_does_not_leave_running_connect", thrown > 0 && (string?)status["state"] == "done"
                && status["step"] is null && !service.Running, status.ToJsonString());
            Check("com_fault_" + name + "_allows_another_update", service.Start() is null && (string?)Wait(service)["state"] == "done");
            Check("com_fault_" + name + "_does_not_reach_the_startup_check", Task.Run(() =>
            {
                try { service.ReloadTodo(); return true; } catch (Exception) { return false; }
            }).GetAwaiter().GetResult());
        }
        // An exception that the supervisor does not expect (a repeated JSON key throws on first use) still ends the run.
        scenario = "success"; File.WriteAllText(reportPath, "{\"status\":\"updated\",\"status\":\"updated\"}");
        using (var service = new UiCardLibrary(root, Child, destination))
        {
            service.Start(); var status = Wait(service);
            Check("unexpected_fault_clears_the_running_state", (string?)status["state"] == "failed"
                && (string?)status["error"] == "process_failed" && !service.Running, status.ToJsonString());
            WriteReport(Report());
            Check("update_can_start_again_after_a_fault", service.Start() is null && (string?)Wait(service)["state"] == "done");
        }
        // no output for the stall window: stopped as resumable, not after a fixed run time
        scenario = "stall"; WriteReport(Report());
        using (var service = new UiCardLibrary(root, Child, destination, stallTimeout: TimeSpan.FromMilliseconds(800)))
        {
            service.Start(); var status = Wait(service);
            Check("silent_updater_is_stopped_as_stalled", (string?)status["state"] == "failed" && (string?)status["error"] == "stalled"
                && (bool?)status["resumable"] == true);
        }
        // an updater that ignores the stop file is ended after the pause grace and still counts as paused
        scenario = "pause-ignored";
        using (var service = new UiCardLibrary(root, Child, destination, pauseGrace: TimeSpan.FromMilliseconds(300)))
        {
            service.Start(); service.RequestPause(); var status = Wait(service);
            Check("pause_grace_ends_unresponsive_updater", (string?)status["state"] == "paused");
        }
        scenario = "success"; WriteReport(Report());
        var blockedTarget = Path.Combine(root, "blocked-assets"); File.WriteAllText(blockedTarget, "file");
        using (var service = new UiCardLibrary(root, Child, blockedTarget))
        {
            service.Start(); var status = Wait(service);
            Check("publish_failure_reports_partial_actual_data", (string?)status["state"] == "partial"
                && (string?)status["error"] == "publish_failed" && (int?)status["last"]?["local_cards"] == 1471);
        }
        // 2026-11-23: icons already in the install folder (private resource pack) reach the served copy at start
        var served = Path.Combine(root, "served-at-start");
        using (var service = new UiCardLibrary(root, Child, served))
        {
            Check("start_publishes_existing_icons_once", File.Exists(Path.Combine(served, "manifest.json"))
                && File.Exists(Path.Combine(served, "cards", "a.json")) && !File.Exists(Path.Combine(served, "owned-levels.js")));
        }
        return new JsonObject { ["passed"] = true, ["real_game_contact"] = false, ["network_contact"] = false, ["checks"] = checks }.ToJsonString();
    }
}
