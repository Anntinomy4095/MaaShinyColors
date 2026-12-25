using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Text.Json;

namespace MaaShinyColors.BrowserHost;

/// <summary>
/// --self-test-translation: the 翻译球 (click, drag, staying on the game), its pinned translation that ends on a broad
/// change, background reading, the layer while 译 is held, and the tap, with canned frames and a canned reading instead
/// of CapturePreview and the OCR worker; then the 283 Stage highlight layer and watch worker (Stage283SelfTest, stand-in
/// worker). Opens only its own test windows; never the game.
/// </summary>
internal static class TranslationSelfTest
{
    [DllImport("user32.dll")] private static extern IntPtr WindowFromPoint(Point point);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] private static extern IntPtr SendMessage(IntPtr window, int message, IntPtr wParam, IntPtr lParam);

    private static readonly Rectangle Label = new(40, 30, 40, 20);

    internal static void Run()
    {
        var checks = new Dictionary<string, bool>();
        var options = BrowserHostOptions.Parse(["--composition-game"]);
        checks["defaults_to_original"] = !options.TranslateGame;
        checks["can_start_enabled"] = BrowserHostOptions.Parse(["--composition-game", "--immersive-translation"]).TranslateGame;
        BallPrefsChecks(options, checks);

        using var ink = new Bitmap(Label.Width, Label.Height);
        using (var graphics = Graphics.FromImage(ink)) { graphics.Clear(Color.DarkOrchid); }
        using var inkStream = new MemoryStream();
        ink.Save(inkStream, ImageFormat.Png);
        var patchPng = inkStream.ToArray();

        // Label pixel checks on raw frames.
        var stripes = Stripes(120, 200);
        var glyphs = new TranslationFrame([], stripes);
        TranslationPatch Bound(string text)
        {
            var patch = new TranslationPatch(Label, patchPng, text);
            patch.Bind(glyphs);
            return patch;
        }
        using var word = Bound("返回");
        using var count = Bound("剩3次");
        var unrelated = (byte[])stripes.Clone();
        Array.Fill<byte>(unrelated, 255, (29 * 1280 + 40) * 4, 40 * 4);
        checks["motion_outside_keeps_label"] = new TranslationFrame([], unrelated).Matches(word);
        var glint = (byte[])stripes.Clone();
        Array.Fill<byte>(glint, 255, (31 * 1280 + 42) * 4, 6 * 4);
        checks["small_glint_keeps_label"] = new TranslationFrame([], glint).Matches(word);
        var rewritten = (byte[])stripes.Clone();
        for (int y = 33; y < 48; y++) { Array.Fill<byte>(rewritten, 0, (y * 1280 + 42) * 4, 12 * 4); }
        checks["changed_text_drops_label"] = !new TranslationFrame([], rewritten).Matches(word);
        checks["changed_number_drops_label"] = !new TranslationFrame([], rewritten).Matches(count);
        var dimmed = stripes.Select(c => (byte)Math.Max(0, c - 45)).ToArray();
        checks["dimmed_page_drops_label"] = !new TranslationFrame([], dimmed).Matches(word);

        // Away from the real cursor: resting on the test window it sends real mouse moves into the simulated presses.
        var work = Screen.PrimaryScreen!.WorkingArea;
        using var host = new Form
        {
            StartPosition = FormStartPosition.Manual, ClientSize = new Size(480, 270), TopMost = true,
            Location = new Point(Cursor.Position.X < work.X + work.Width / 2 ? work.Right - 560 : work.X + 60, work.Y + 60)
        };
        host.Show();
        Application.DoEvents();
        var canvas = host.RectangleToScreen(host.ClientRectangle);
        var hit = new Point(canvas.Left + canvas.Width / 2, canvas.Top + canvas.Height / 2);
        var previous = WindowFromPoint(hit);
        // Distinguish an occluded test window (e.g. a locked desktop) from a blocked hit.
        checks["host_receives_hit_before_layer"] = previous == host.Handle;
        using (var layer = new TranslationOverlayWindow(host.Handle))
        using (var patch = new TranslationPatch(new Rectangle(560, 300, 160, 120), patchPng))
        {
            layer.Show(canvas, [patch]);
            Application.DoEvents();
            checks["layer_visible"] = IsWindowVisible(layer.Handle);
            checks["layer_passes_hit_to_host"] = previous == host.Handle && WindowFromPoint(hit) == previous;
            layer.Show(new Rectangle(canvas.Location, HostGuard.Canvas), [patch]);
            checks["layer_redraws_at_new_size"] = IsWindowVisible(layer.Handle);
            layer.Hide();
            checks["layer_hides"] = !IsWindowVisible(layer.Handle);
        }

        // 翻译球: game on the left two thirds of the test window, a docked "panel" on the right.
        var area = canvas;
        var game = new Rectangle(canvas.X, canvas.Y, canvas.Width * 2 / 3, canvas.Height);
        int clicks = 0, starts = 0, ends = 0, locks = 0;
        using (var ball = new TranslationBallWindow(host.Handle, () => area, () => game, () => 96, Ui.UiShellForm.ShellPalette.For(dark: true)))
        {
            ball.Clicked += () => clicks++;
            ball.PressStarted += () => starts++;
            ball.PressEnded += () => ends++;
            ball.Locked += () => locks++;
            ball.Show();
            Application.DoEvents();
            checks["ball_starts_on_game"] = IsWindowVisible(ball.Handle) && game.Contains(ball.BallBounds);
            const int Mid = 35;
            // Idle: press peeks, release ends it; a quick tap pins nothing and is no click.
            Mouse(ball.Handle, 0x0201, Mid, Mid);
            checks["ball_press_starts_peek"] = starts == 1 && ends == 0;
            Mouse(ball.Handle, 0x0202, Mid, Mid);
            checks["ball_release_ends_peek"] = starts == 1 && ends == 1 && locks == 0 && clicks == 0 && ball.State == TranslationBallWindow.BallState.Idle;
            // Hold: the 下滑锁定 hint fades in under the ball (pixels below the disc and its shadow), and a release hides it again.
            Mouse(ball.Handle, 0x0201, Mid, Mid);
            checks["ball_hint_hidden_at_first"] = HintPixels(ball) == 0;
            Pump(() => false, TranslationBallWindow.HintDelayMs + 350);
            checks["ball_hint_drawn_while_held"] = HintPixels(ball) > 100;
            // Partial swipe (past the decision distance, short of the lock distance) then release: peek ends, nothing locks.
            Mouse(ball.Handle, 0x0200, Mid, Mid + TranslationBallWindow.LockDistance - 8);
            Pump(() => false, 120);
            Mouse(ball.Handle, 0x0202, Mid, Mid + TranslationBallWindow.LockDistance - 8);
            checks["ball_partial_swipe_does_not_lock"] = locks == 0 && ends == 2 && clicks == 0 && starts == 2;
            Pump(() => false, 300);
            checks["ball_hint_gone_after_release"] = HintPixels(ball) == 0;
            // A swipe slightly off vertical but inside the angle still locks; it locks once, survives the release.
            var home = ball.BallBounds;
            Mouse(ball.Handle, 0x0201, Mid, Mid);
            Mouse(ball.Handle, 0x0200, Mid + 6, Mid + 14);
            Mouse(ball.Handle, 0x0200, Mid + 8, Mid + TranslationBallWindow.LockDistance + 4);
            Mouse(ball.Handle, 0x0200, Mid + 8, Mid + TranslationBallWindow.LockDistance + 20);
            checks["ball_swipe_down_locks"] = locks == 1 && ends == 2 && ball.BallBounds == home;
            ball.SetState(TranslationBallWindow.BallState.Persistent);
            Pump(() => false, 450);
            using (var lockedFrame = ball.Snapshot()) { checks["ball_persistent_draws"] = lockedFrame is not null; }
            Mouse(ball.Handle, 0x0202, Mid, Mid + 40);
            checks["ball_release_after_lock_keeps"] = ends == 3 && clicks == 0 && locks == 1 && ball.State == TranslationBallWindow.BallState.Persistent;
            // Persistent: a short press cancels (Clicked) and does not peek.
            var startsBefore = starts;
            Mouse(ball.Handle, 0x0201, Mid, Mid);
            Mouse(ball.Handle, 0x0202, Mid, Mid);
            checks["ball_click_cancels_persistent"] = clicks == 1 && starts == startsBefore;
            ball.SetState(TranslationBallWindow.BallState.Idle);
            // Sideways drag: ends the peek at once, moves the ball and never locks, however far or long.
            int drawEnds = ends;
            Mouse(ball.Handle, 0x0201, Mid, Mid);
            Mouse(ball.Handle, 0x0200, Mid + 40, Mid);
            checks["ball_drag_cancels_peek"] = ends == drawEnds + 1;
            Mouse(ball.Handle, 0x0200, 2000, Mid + 200);
            Pump(() => false, TranslationBallWindow.HintDelayMs + 300);
            checks["ball_drag_hides_hint"] = HintPixels(ball) == 0;
            Mouse(ball.Handle, 0x0202, 2000, Mid + 200);
            checks["ball_drag_is_not_click"] = clicks == 1 && locks == 1 && ends == drawEnds + 1;
            // A drag that starts down but outside the angle (mostly sideways) is a drag as well.
            var beforeDiagonal = ball.BallBounds;
            Mouse(ball.Handle, 0x0201, Mid, Mid);
            Mouse(ball.Handle, 0x0200, Mid - 30, Mid + 12);
            Mouse(ball.Handle, 0x0200, Mid - 30, Mid + 80);
            Mouse(ball.Handle, 0x0202, Mid - 30, Mid + 80);
            checks["ball_diagonal_drag_never_locks"] = locks == 1 && ball.BallBounds != beforeDiagonal;
            Mouse(ball.Handle, 0x0201, Mid, Mid);
            Mouse(ball.Handle, 0x0200, 2000, Mid);
            Mouse(ball.Handle, 0x0202, 2000, Mid);
            checks["ball_drags_onto_panel_inside_window"] = area.Contains(ball.BallBounds) && ball.BallBounds.Right == area.Right;
            var panelSpot = ball.Bounds.Location;
            ball.Relayout();
            checks["ball_keeps_panel_spot"] = ball.Bounds.Location == panelSpot;
            // Detach: the window shrinks to the game, so the ball comes back onto it.
            area = game;
            ball.Relayout();
            checks["ball_detached_panel_moves_onto_game"] = game.Contains(ball.BallBounds);
            area = canvas;
            Mouse(ball.Handle, 0x0201, Mid, Mid);
            Mouse(ball.Handle, 0x0200, Mid - 120, Mid + 20);
            Mouse(ball.Handle, 0x0202, Mid - 120, Mid + 20);
            var onGame = ball.BallBounds;
            // Panel side switch: the game moves right; the ball moves with it.
            game = new Rectangle(canvas.X + canvas.Width / 3, canvas.Y, canvas.Width * 2 / 3, canvas.Height);
            ball.Relayout();
            checks["ball_follows_game"] = game.Contains(ball.BallBounds) && ball.BallBounds.X - game.X == onGame.X - canvas.X;
            checks["ball_animates_states"] = PreviewBall(ball) && IsWindowVisible(ball.Handle);
            ball.Hide();
            Pump(() => !IsWindowVisible(ball.Handle), 1000);
            checks["ball_hides"] = !IsWindowVisible(ball.Handle) && !ball.Visible;
        }

        // Flow: canned CapturePreview frames and a canned reading (one label at the same place on every page).
        var pageA = Stripes(120, 200);
        var pageB = Stripes(120, 40);
        var pageC = Stripes(170, 200);
        var pageD = Stripes(60, 230);
        var current = pageA;
        int reads = 0, readsDone = 0;
        var captureDelay = 0;
        var reply = JsonSerializer.Serialize(new
        {
            patches = new[] { new { x = Label.X, y = Label.Y, width = Label.Width, height = Label.Height, text = "任务", control = "",
                png = Convert.ToBase64String(patchPng) } },
        });
        async Task<TranslationFrame?> Sample()
        {
            if (captureDelay > 0) { await Task.Delay(captureDelay); }
            return new TranslationFrame([], (byte[])current.Clone());
        }
        var pngs = 0;
        using var translation = new ImmersiveTranslation(host.Handle, () => canvas, Sample,
            () => { pngs++; return Task.FromResult<byte[]?>([1]); }, _ => { },
            async (_, token) => { reads++; await Task.Delay(120, token); readsDone++; return reply; });
        translation.Start(true);
        Pump(() => reads == 1 && translation.PatchCount == 1, 2000);
        Pump(() => false, 400);
        checks["background_reads_a_still_screen_once"] = reads == 1 && translation.PatchCount == 1 && !translation.Showing;

        translation.Press();
        checks["press_shows_layer_at_once"] = translation.Showing && translation.VisiblePatchCount == 1;
        current = pageB;
        Pump(() => translation.VisiblePatchCount == 0, 1500);
        checks["changed_label_leaves_layer"] = translation.Showing && translation.VisiblePatchCount == 0;
        Pump(() => translation.VisiblePatchCount == 1, 2000);
        checks["changed_label_is_read_while_held"] = translation.VisiblePatchCount == 1 && reads == 2;
        current = pageC;
        Pump(() => translation.VisiblePatchCount == 0, 1500);
        checks["new_page_drops_old_labels"] = translation.Showing && translation.VisiblePatchCount == 0;
        Pump(() => translation.VisiblePatchCount == 1, 2000);
        checks["new_page_is_read_while_held"] = translation.VisiblePatchCount == 1 && reads == 3;
        checks["hold_does_not_toggle"] = !translation.Release(true) && translation.Enabled && !translation.Showing;

        Pump(() => false, 600);
        checks["unchanged_screen_is_not_read_again"] = reads == 3;
        // A game click: the next press waits for a frame captured after it.
        captureDelay = 60;
        translation.InputSeen();
        current = pageB;
        translation.Press();
        checks["press_after_game_click_waits_for_fresh_frame"] = !translation.Showing;
        Pump(() => translation.Showing, 1000);
        checks["fresh_frame_has_no_stale_label"] = translation.Showing && translation.VisiblePatchCount == 0;
        Pump(() => translation.VisiblePatchCount == 1, 2000);
        checks["fresh_frame_is_read"] = translation.VisiblePatchCount == 1 && reads == 4;
        translation.Release(false);
        captureDelay = 0;

        // 翻译球 click: translation stays until the page changes broadly (page D vs C), not on a label change.
        var pageE = Stripes(170, 60);
        current = pageC;
        Pump(() => readsDone == 5, 3000);
        Pump(() => false, 50);
        translation.Pin();
        checks["ball_click_shows_at_once"] = translation.Pinned && translation.PinShown && translation.VisiblePatchCount == 1;
        current = pageE;
        Pump(() => translation.VisiblePatchCount == 0, 1500);
        checks["label_change_keeps_ball_translation"] = translation.Pinned && translation.Showing;
        Pump(() => translation.VisiblePatchCount == 1, 2000);
        checks["label_change_is_read_again"] = translation.Pinned && translation.VisiblePatchCount == 1 && reads == 6;
        translation.Press();
        translation.Release(false);
        checks["hold_release_keeps_ball_translation"] = translation.Pinned && translation.VisiblePatchCount == 1;
        current = pageD;
        Pump(() => !translation.Pinned, 1500);
        checks["broad_change_ends_ball_translation"] = !translation.Pinned && !translation.Showing;
        Pump(() => readsDone == 7, 2000);
        Pump(() => false, 50);
        translation.Pin();
        translation.Pin();
        checks["second_ball_click_closes"] = !translation.Pinned && !translation.Showing;

        // 常驻翻译: survives a broad page change and keeps reading the new page; Cancel ends it.
        translation.Press();
        translation.Persist();
        translation.Release(false);
        checks["persist_survives_release"] = translation.Persistent && translation.Pinned;
        Pump(() => translation.VisiblePatchCount == 1, 2000);
        var readsBefore = reads;
        current = pageB;
        Pump(() => reads > readsBefore, 3000);
        Pump(() => translation.VisiblePatchCount == 1, 2000);
        checks["persist_survives_page_change"] = translation.Persistent && translation.Pinned && translation.VisiblePatchCount == 1;
        checks["persist_reads_new_page"] = reads > readsBefore;
        translation.Cancel();
        checks["cancel_ends_persistent"] = !translation.Persistent && !translation.Pinned && !translation.Showing;

        var drift = reads - 7; // the persistent block above read one more page
        void Tap()
        {
            translation.Press();
            if (translation.Release(true)) { translation.SetEnabled(!translation.Enabled); }
        }
        Tap();
        checks["tap_toggles_reading_off"] = !translation.Enabled && !translation.Showing;
        current = pageA;
        Pump(() => false, 600);
        checks["disabled_does_not_read"] = reads == 7 + drift;
        captureDelay = 60;
        translation.Press();
        checks["disabled_press_ignores_old_frame"] = !translation.Showing;
        Pump(() => translation.VisiblePatchCount == 1, 3000);
        checks["hold_reads_when_disabled"] = translation.VisiblePatchCount == 1 && reads == 8 + drift;
        translation.Release(false);
        checks["release_outside_hides_layer"] = !translation.Showing && !translation.Enabled;
        Tap();
        checks["tap_toggles_reading_on"] = translation.Enabled;
        translation.Pin();
        Pump(() => translation.PinShown, 1500);
        // An idol moving beside the labels (well over 24 grid points, far from a page change): the ball stops
        // spinning and the page is read at most once more, not nonstop.
        var still = current;
        var spinning = false;
        var before = reads;
        for (var frame = 0; frame < 8; frame++)
        {
            var moved = (byte[])still.Clone();
            for (var y = 300; y < 520; y++) { Array.Fill(moved, (byte)(frame % 2 == 0 ? 20 : 240), (y * 1280 + 600) * 4, 220 * 4); }
            current = moved;
            Pump(() => false, 150);
            spinning |= !translation.PinShown;
        }
        checks["animation_keeps_ball_translation"] = translation.Pinned && !spinning && translation.VisiblePatchCount == 1;
        checks["animation_is_not_read_nonstop"] = reads - before <= 1;
        translation.Invalidate();
        checks["reads_use_full_pngs"] = pngs == reads;
        checks["navigation_forgets_labels"] = !translation.Showing && translation.PatchCount == 0 && !translation.Pinned;
        // v0.2 283 Stage 半自动: highlight layer, precheck, box switch and the watch worker (stand-in) on the same test window.
        Stage283SelfTest.Run(host, canvas, checks, patchPng);

        Console.WriteLine(JsonSerializer.Serialize(checks));
        Environment.ExitCode = checks.Values.All(pass => pass) ? 0 : 1;
    }

    /// <summary>A flat page with text-like stripes in <see cref="Label"/>.</summary>
    private static byte[] Stripes(byte background, byte ink)
    {
        var pixels = new byte[1280 * 720 * 4];
        for (int i = 0; i < pixels.Length; i += 4) { pixels[i] = pixels[i + 1] = pixels[i + 2] = background; pixels[i + 3] = 255; }
        for (int y = Label.Top; y < Label.Bottom; y++)
        for (int x = Label.Left; x < Label.Right; x += 4)
        for (int c = 0; c < 2 * 4; c += 4)
        {
            int i = (y * 1280 + x) * 4 + c;
            pixels[i] = pixels[i + 1] = pixels[i + 2] = ink;
        }
        return pixels;
    }

    /// <summary>Draws each ball state on a dark and a light theme into dev_assets/private/ui-selftest/translation-ball.png.</summary>
    private static bool PreviewBall(TranslationBallWindow ball)
    {
        var states = new[] { TranslationBallWindow.BallState.Idle, TranslationBallWindow.BallState.Idle,
            TranslationBallWindow.BallState.Reading, TranslationBallWindow.BallState.Shown, TranslationBallWindow.BallState.Unavailable,
            TranslationBallWindow.BallState.Persistent };
        using var strip = new Bitmap(80 * states.Length * 2, 120 + 140);
        using var g = Graphics.FromImage(strip);
        var drawn = 0;
        foreach (var dark in new[] { true, false })
        {
            var palette = Ui.UiShellForm.ShellPalette.For(dark);
            ball.SetPalette(palette);
            for (var i = 0; i < states.Length; i++)
            {
                var x = (dark ? 0 : states.Length) * 80 + i * 80;
                using (var back = new SolidBrush(dark ? Color.FromArgb(46, 52, 70) : Color.FromArgb(236, 226, 214)))
                { g.FillRectangle(back, x, 0, 80, 120); }
                ball.SetState(states[i]);
                // The second idle frame is hovered.
                Mouse(ball.Handle, 0x0200, 35, 35);
                if (i != 1) { SendMessage(ball.Handle, 0x02A3, IntPtr.Zero, IntPtr.Zero); }
                Pump(() => false, i == 3 ? 700 : 400);
                using var frame = ball.Snapshot();
                if (frame is null) { continue; }
                g.DrawImage(frame, x + (80 - frame.Width) / 2, 16);
                drawn++;
            }
        }
        ball.SetState(TranslationBallWindow.BallState.Idle);
        // Second row: the 下滑锁定 hint at rest (held), mid-swipe, at the lock and persistent, dark then light.
        const int Mid = 35;
        foreach (var dark in new[] { true, false })
        {
            ball.SetPalette(Ui.UiShellForm.ShellPalette.For(dark));
            var frames = new List<Bitmap?>();
            Mouse(ball.Handle, 0x0201, Mid, Mid);
            Pump(() => false, TranslationBallWindow.HintDelayMs + 400);
            frames.Add(ball.Snapshot());
            Mouse(ball.Handle, 0x0200, Mid, Mid + TranslationBallWindow.LockDistance / 2);
            Pump(() => false, 350);
            frames.Add(ball.Snapshot());
            Mouse(ball.Handle, 0x0200, Mid, Mid + TranslationBallWindow.LockDistance + 2);
            Pump(() => false, 70);
            frames.Add(ball.Snapshot());
            Mouse(ball.Handle, 0x0202, Mid, Mid + TranslationBallWindow.LockDistance + 2);
            ball.SetState(TranslationBallWindow.BallState.Persistent);
            Pump(() => false, 600);
            frames.Add(ball.Snapshot());
            ball.SetState(TranslationBallWindow.BallState.Idle);
            Pump(() => false, 300);
            for (var i = 0; i < frames.Count; i++)
            {
                var x = (dark ? 0 : 4) * 80 + i * 80;
                using (var back = new SolidBrush(dark ? Color.FromArgb(46, 52, 70) : Color.FromArgb(236, 226, 214)))
                { g.FillRectangle(back, x, 120, 80, 140); }
                if (frames[i] is { } frame) { g.DrawImage(frame, x + (80 - frame.Width) / 2, 126); drawn++; frame.Dispose(); }
            }
        }
        var folder = Path.Combine(SelectionLoopBudget.Root(), "dev_assets", "private", "ui-selftest");
        Directory.CreateDirectory(folder);
        strip.Save(Path.Combine(folder, "translation-ball.png"), ImageFormat.Png);
        // A 4x crop of the hint row for inspection.
        using (var zoom = new Bitmap(80 * 8 * 3, 140 * 3))
        using (var zg = Graphics.FromImage(zoom))
        {
            zg.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.NearestNeighbor;
            zg.PixelOffsetMode = System.Drawing.Drawing2D.PixelOffsetMode.Half;
            zg.DrawImage(strip, new Rectangle(0, 0, zoom.Width, zoom.Height), new Rectangle(0, 120, 80 * 8, 140), GraphicsUnit.Pixel);
            zoom.Save(Path.Combine(folder, "translation-ball-hint.png"), ImageFormat.Png);
        }
        return drawn == states.Length * 2 + 8;
    }

    /// <summary>v0.2: 翻译球 on/off is kept in the host prefs (translation_ball) and restored on start; default off; the
    /// command-line switch still forces it on. Pure file I/O under the self-test folder.</summary>
    private static void BallPrefsChecks(BrowserHostOptions options, Dictionary<string, bool> checks)
    {
        var folder = Path.Combine(SelectionLoopBudget.Root(), "dev_assets", "private", "ui-selftest");
        Directory.CreateDirectory(folder);
        var path = Path.Combine(folder, "translation-ball.host-window.json");
        File.Delete(path);
        var forced = BrowserHostOptions.Parse(["--composition-game", "--immersive-translation"]);
        checks["ball_prefs_default_off"] = !Ui.UiHostPrefs.Default.TranslationBall
            && !CompositionDemoForm.TranslationBallAtStart(options, Ui.UiHostPrefs.Load(path));
        var on = Ui.UiHostPrefs.Default with { TranslationBall = true };
        checks["ball_prefs_saved_on_restored"] = on.Save(path) && Ui.UiHostPrefs.Load(path).TranslationBall
            && File.ReadAllText(path).Contains("\"translation_ball\":true", StringComparison.Ordinal)
            && CompositionDemoForm.TranslationBallAtStart(options, Ui.UiHostPrefs.Load(path));
        var off = Ui.UiHostPrefs.Load(path) with { TranslationBall = false };
        checks["ball_prefs_saved_off_restored"] = off.Save(path) && !CompositionDemoForm.TranslationBallAtStart(options, Ui.UiHostPrefs.Load(path));
        checks["ball_prefs_switch_forces_on"] = CompositionDemoForm.TranslationBallAtStart(forced, Ui.UiHostPrefs.Load(path));
        File.WriteAllText(path, "{\"width\": 1700, \"height\": 800, \"translation_ball\": \"yes\"}");
        checks["ball_prefs_invalid_is_off"] = !Ui.UiHostPrefs.Load(path).TranslationBall;
        File.Delete(path);
    }

    /// <summary>Opaque-ish pixels in the hint area of the ball's last frame (below the disc and its shadow).</summary>
    private static int HintPixels(TranslationBallWindow ball)
    {
        using var frame = ball.Snapshot();
        if (frame is null) { return -1; }
        var count = 0;
        for (var y = frame.Height * 80 / 124; y < frame.Height; y++)
        {
            for (var x = 0; x < frame.Width; x++) { if (frame.GetPixel(x, y).A > 60) { count++; } }
        }
        return count;
    }

    private static void Mouse(IntPtr window, int message, int x, int y) =>
        SendMessage(window, message, message == 0x0202 ? IntPtr.Zero : (IntPtr)1, (IntPtr)((y << 16) | (x & 0xFFFF)));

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
