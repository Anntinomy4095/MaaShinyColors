using System.Text.Json;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost;

/// <summary>
/// --self-test-stage283-worker &lt;frames dir&gt;: the host side against the REAL worker (tools/stage283_watch_worker.py,
/// the repository's .venv and OCR model) with recorded 1280x720 frames from a private capture folder. Offline: no game,
/// no WebView, no input. Each frame is "clicked" into a frame window like a user click; the report checks that the
/// worker's states and advice reach status.stage283, that a correction written to overrides.json comes back as
/// override_rev with the corrected values, and that advice.highlight becomes drawn overlay boxes at the scaled place.
/// The worker's session.json and the host's overrides.json are saved first and put back afterwards.
/// </summary>
internal static class Stage283WorkerSelfTest
{
    // Frames of captures-20261202-105152Z labelled in tests/fixtures/stage283/labels.json.
    private static readonly (int Frame, string Screen)[] Frames =
        [(144, "week_board"), (357, "battle_lesson"), (708, "battle_lesson"), (498, "battle_stage")];

    internal static int Run(string folder)
    {
        var checks = new Dictionary<string, bool>();
        var notes = new JsonObject();
        var root = SelectionLoopBudget.Root();
        var stageDir = Path.Combine(root, "dev_assets", "private", "stage283");
        Directory.CreateDirectory(stageDir);
        var keep = new[] { "session.json", "overrides.json" }.ToDictionary(n => n, n =>
        {
            var path = Path.Combine(stageDir, n);
            return File.Exists(path) ? File.ReadAllBytes(path) : null;
        });
        foreach (var name in keep.Keys) { File.Delete(Path.Combine(stageDir, name)); }
        using var host = new Form { ShowInTaskbar = false, FormBorderStyle = FormBorderStyle.None, Size = new Size(1, 1),
            StartPosition = FormStartPosition.Manual, Location = new Point(-2000, -2000) };
        host.Show();
        // A scaled display (half size) so the box mapping is not the identity.
        var viewport = new Rectangle(40, 40, 640, 360);
        byte[] png = [];
        TranslationFrame? frame = null;
        Stage283Watch? watch = null;
        try
        {
            watch = new Stage283Watch(host.Handle, () => viewport, () => Task.FromResult(frame), () => Task.FromResult<byte[]?>(png),
                () => false, root: root, timings: new Stage283Watch.Timings(TickMs: 20, DebounceMs: 100, WindowMs: 600, FrameMs: 80,
                    ReadyMs: 120_000, FrameTimeoutMs: 60_000));
            watch.SetOverlay(true);
            var overrides = new Stage283Overrides(root, watch.SessionInsights);
            void Feed(byte[] bytes)
            {
                png = bytes;
                frame = TranslationFrame.Read(bytes);
                var sent = watch.FramesSent;
                if (watch.WorkerState == Stage283Watch.Off) { watch.SetWatching(true); } else { watch.Click(); }
                Pump(() => watch.WorkerState == Stage283Watch.Failed || (watch.FramesSent > sent && !watch.TimerRunning), 180_000);
            }
            JsonObject? battle = null;
            byte[]? battlePng = null;
            foreach (var (number, screen) in Frames)
            {
                var path = Path.Combine(folder, $"frame-{number:000000}.png");
                if (!File.Exists(path)) { checks[$"frame_{number}_present"] = false; continue; }
                var bytes = File.ReadAllBytes(path);
                Feed(bytes);
                var status = watch.Status();
                var advice = status["advice"] as JsonObject;
                notes[$"frame_{number}"] = new JsonObject
                {
                    ["worker"] = (string?)status["worker"], ["error"] = (string?)status["error"], ["fatal_reason"] = (string?)status["fatal_reason"],
                    ["screen"] = (string?)status["screen"], ["in_stage283"] = status["in_stage283"]?.DeepClone(),
                    ["turn"] = status["battle"]?["turn"]?.DeepClone(), ["kind"] = (string?)advice?["kind"],
                    ["role"] = (string?)advice?["role"],
                    ["cards"] = advice?["cards"]?.DeepClone(), ["expected"] = advice?["expected"]?.DeepClone(),
                    ["highlights"] = watch.Highlights.Count, ["elapsed_ms"] = status["elapsed_ms"]?.DeepClone(),
                };
                checks[$"frame_{number}_{screen}_reaches_status"] = (string?)status["worker"] == "running" && (string?)status["screen"] == screen
                    && (bool?)status["in_stage283"] == true && (int?)status["override_rev"] == 0;
                if (!screen.StartsWith("battle", StringComparison.Ordinal)) { continue; }
                // For a change (e.g. frame 708) the scored role belongs to the direct play in alternatives[0].
                var validRole = (string?)advice?["kind"] switch
                {
                    "play" => Stage283Roles.Contains((string?)advice!["role"]),
                    "change" => advice!["role"] is null && advice["expected"] is null && (bool?)advice["zone"] == false
                        && advice["alternatives"] is JsonArray { Count: > 0 } alternatives
                        && Stage283Roles.Contains((string?)alternatives[0]?["role"]),
                    _ => false,
                };
                checks[$"frame_{number}_advice_and_role_key"] = validRole && advice?["cards"] is JsonArray { Count: > 0 and <= 5 } cards
                    && advice["highlight"] is JsonArray boxes && boxes.Count == cards.Count;
                // advice.highlight → overlay boxes: same rectangles, drawn at the scaled place, nothing elsewhere.
                var expected = Stage283Watch.ReadHighlights(status);
                var drawn = watch.Overlay is { Visible: true } overlay && watch.OverlayShown && expected.Length > 0
                    && watch.Highlights.SequenceEqual(expected)
                    && expected.All(box => overlay.AlphaAt(new Point((box.X + box.Width / 2) / 2, (box.Y + box.Height / 2) / 2)) > 0)
                    && overlay.AlphaAt(new Point(4, 4)) == 0;
                checks[$"frame_{number}_highlights_drawn_scaled"] = drawn;
                // Stage rules apply on the stage battle only (agent/core/stage283_policy._rules): correct that one.
                if (screen == "battle_stage" && advice is not null) { battle = status; battlePng = bytes; }
            }
            if (battle is not null && battlePng is not null)
            {
                // A correction: rule (at most 3 cards), insight list and one card's marks; the worker echoes the rev and
                // scores with the corrected values (the 5-card straight of this frame is no longer allowed).
                if (!ReferenceEquals(png, battlePng)) { Feed(battlePng); }   // the frame on screen again (unless it still is)
                var card = battle["battle"]!["hand"]!.AsArray().OfType<JsonObject>().First();
                JsonElement P(string json) => JsonDocument.Parse(json).RootElement.Clone();
                var saved = overrides.Apply("stage283.override.stage_rules", P("{\"confirm_max\":3}")) is null
                    && overrides.Apply("stage283.override.insight", P("{\"action\":\"add\",\"name\":\"アピールテクニック\"}")) is null
                    && overrides.Apply("stage283.override.card_mark", P(new JsonObject
                    {
                        ["index"] = (int)card["index"]!, ["position"] = (string)card["position"]!, ["rank"] = (int)card["rank"]!,
                        ["marks"] = new JsonArray("+t20", "r"),
                    }.ToJsonString())) is null;
                var sent = watch.FramesSent;
                watch.Reread();
                Pump(() => watch.FramesSent > sent && !watch.TimerRunning, 120_000);
                var status = watch.Status();
                var hand0 = status["battle"]?["hand"]?.AsArray().OfType<JsonObject>().FirstOrDefault(c => (int?)c["index"] == (int)card["index"]!);
                notes["override"] = new JsonObject
                {
                    ["rev"] = overrides.Rev, ["override_rev"] = status["override_rev"]?.DeepClone(),
                    ["insights"] = status["session"]?["insights"]?.DeepClone(), ["stage_rules"] = status["session"]?["stage_rules"]?.DeepClone(),
                    ["card_marks"] = hand0?["marks"]?.DeepClone(), ["cards_played"] = status["advice"]?["cards"]?.DeepClone(),
                };
                checks["override_round_trip_rev_echoed"] = saved && overrides.Rev == 3 && (int?)status["override_rev"] == 3;
                checks["override_values_applied"] = (int?)status["session"]?["stage_rules"]?["confirm_max"] == 3
                    && status["session"]?["insights"] is JsonArray names && names.Any(n => (string?)n == "アピールテクニック")
                    && hand0?["marks"] is JsonArray marks && string.Join(",", marks.Select(m => (string?)m)) == "+t20,r"
                    && (status["advice"]?["cards"] as JsonArray)?.Count is null or <= 3;
                overrides.Clear();
                sent = watch.FramesSent;
                watch.Reread();
                Pump(() => watch.FramesSent > sent && !watch.TimerRunning, 120_000);
                checks["override_clear_echoed"] = (int?)watch.Status()["override_rev"] == 4;
            }
            else { checks["battle_advice_seen"] = false; }
            watch.Stop();
            checks["worker_stops"] = watch.WorkerState == Stage283Watch.Off;
        }
        finally
        {
            watch?.Dispose();
            Pump(() => false, 2000);
            foreach (var (name, bytes) in keep)
            {
                var path = Path.Combine(stageDir, name);
                try { if (bytes is null) { File.Delete(path); } else { File.WriteAllBytes(path, bytes); } }
                catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
            }
        }
        var report = new JsonObject
        {
            ["passed"] = checks.Values.All(v => v) && checks.Count > 0,
            ["checks"] = new JsonObject(checks.Select(c => KeyValuePair.Create(c.Key, (JsonNode?)c.Value))),
            ["notes"] = notes,
        };
        var text = report.ToJsonString(new JsonSerializerOptions { WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping });
        var output = Path.Combine(root, "dev_assets", "private", "ui-selftest", "stage283-worker.json");
        Directory.CreateDirectory(Path.GetDirectoryName(output)!);
        File.WriteAllText(output, text);
        Console.WriteLine(text);
        return (bool)report["passed"]! ? 0 : 1;
    }

    private static readonly HashSet<string> Roles = ["high_card", "pair", "two_pair", "three_kind", "straight", "flush", "full_house",
        "four_kind", "straight_flush", "six_straight", "five_kind", "flush_house", "flush_five"];

    private static class Stage283Roles
    {
        internal static bool Contains(string? role) => role is not null && Roles.Contains(role);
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
