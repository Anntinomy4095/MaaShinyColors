using Microsoft.Web.WebView2.Core;

namespace MaaShinyColors.BrowserHost;

/// <summary>Offline state/failure checks; never creates a browser or uses desktop input.</summary>
internal static class NavigationSelfTest
{
    internal static async Task Run()
    {
        var root = System.IO.Path.Combine(Directory.GetCurrentDirectory(), "dev_assets", "private", "navigation_selftests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        var count = 0;
        void Check(bool condition) { if (!condition) { throw new InvalidOperationException("宿主离线自检失败。"); } count++; }
        Check(BrowserNavigationPolicy.CanBrowse("https://enza.fun/login"));
        Check(BrowserNavigationPolicy.CanBrowse("https://account.example.test/authorize"));
        Check(BrowserNavigationPolicy.CanBrowse("about:blank"));
        Check(!BrowserNavigationPolicy.CanBrowse("file:///C:/Windows/test.html"));
        Check(!BrowserNavigationPolicy.CanBrowse("javascript:alert(1)"));
        Check(!BrowserNavigationPolicy.IsGameUri("https://enza.fun/login"));
        Check(BrowserNavigationPolicy.IsGameUri("https://shinycolors.enza.fun/"));
        foreach (var foreign in new[] { "http://shinycolors.enza.fun/", "https://shinycolors.enza.fun:8443/", "https://user@shinycolors.enza.fun/", "https://shinycolors.enza.fun.example.test/" })
        { Check(!BrowserNavigationPolicy.IsGameUri(foreign)); }
        var events = new List<CoreWebView2MouseEventKind>();
        await NativeGesture.Send((kind, _) => events.Add(kind));
        Check(events.SequenceEqual(new[] { CoreWebView2MouseEventKind.Move, CoreWebView2MouseEventKind.Move, CoreWebView2MouseEventKind.LeftButtonDown, CoreWebView2MouseEventKind.LeftButtonUp }));
        events.Clear();
        var downFailed = false;
        try
        {
            await NativeGesture.Send((kind, _) => { events.Add(kind); if (kind == CoreWebView2MouseEventKind.LeftButtonDown) { throw new InvalidOperationException("down-failure"); } });
        }
        catch (InvalidOperationException exception) { downFailed = exception.Message == "down-failure"; }
        Check(downFailed && events.Last() == CoreWebView2MouseEventKind.LeftButtonUp && events.Count == 4);
        events.Clear();
        var bothPreserved = false;
        try
        {
            await NativeGesture.Send((kind, _) => { events.Add(kind); if (kind != CoreWebView2MouseEventKind.Move) { throw new InvalidOperationException(kind.ToString()); } });
        }
        catch (AggregateException exception) { bothPreserved = exception.InnerExceptions.Count == 2; }
        Check(bothPreserved && events.Count == 4);
        HostGuard.SelfCheck(Check);
        GameDisplay.SelfCheck(Check);
        Check(BrowserHostOptions.Parse(new[] { "--composition-demo", "--background-keepalive" }).BackgroundKeepalive);
        Check(!BrowserHostOptions.Parse(new[] { "--composition-demo" }).BackgroundKeepalive);
        foreach (var args in new[] { Array.Empty<string>(), new[] { "--composition-game", "--composition-demo" }, new[] { "--composition-game", "--ui-panel" },
            new[] { "--composition-demo", "--immersive-translation" }, new[] { "--composition-game", "--unknown" } })
        {
            var rejected = false;
            try { _ = BrowserHostOptions.Parse(args); } catch (ArgumentException) { rejected = true; }
            Check(rejected);
        }
        NativeScrollChecks(Check);
        // Default-off supervised exploration grid: option truth table, grid contract and gate.
        await ProduceExploreSelfTest.Run(root, Check);
        Console.WriteLine(System.Text.Json.JsonSerializer.Serialize(new { passed = true, checks = count, real_input_attempts = 0, evidence_directory = root }));
    }

    /// <summary>Fixed wheel deltas: event order, scaling to the Windows wheel setting, page-scroll refusal, failures.</summary>
    private static void NativeScrollChecks(Action<bool> check)
    {
        var events = new List<(CoreWebView2MouseEventKind Kind, CoreWebView2MouseEventVirtualKeys Keys, uint Data, Point Point)>();
        var point = new Point(1000, 430);
        NativeScroll.SendDelta(-240, point, (kind, keys, data, target) => events.Add((kind, keys, data, target)), NativeScroll.CalibratedLines);
        check(events.SequenceEqual(new[] {
            (CoreWebView2MouseEventKind.Move, CoreWebView2MouseEventVirtualKeys.None, 0u, point),
            (CoreWebView2MouseEventKind.Wheel, CoreWebView2MouseEventVirtualKeys.None, unchecked((uint)-240), point) }));
        check(NativeScroll.Normalize(-240, 3) == -240 && NativeScroll.Normalize(-240, 6) == -120 && NativeScroll.Normalize(120, 9) == 40);
        check(NativeScroll.Normalize(60, 1) == 180 && NativeScroll.Normalize(60, 500) == 1 && NativeScroll.Normalize(-60, 500) == -1);
        check(NativeScroll.Normalize(120, 0) is null && NativeScroll.Normalize(120, uint.MaxValue) is null);
        // CardScan wheel deltas (-60, -110): across Windows 1..100 lines per notch, calibrated delta stays bounded
        for (var lines = 1u; lines <= 100u; lines++)
        {
            foreach (var delta in new[] { -60, -110 })
            {
                var norm = NativeScroll.Normalize(delta, lines);
                check(norm is < 0);
                var calibratedDelta = Math.Abs(norm!.Value) * (double)lines / NativeScroll.CalibratedLines;
                check(calibratedDelta is >= 40.0 and <= 126.0);
            }
        }
        var scaled = new List<uint>();
        NativeScroll.SendDelta(-240, new(1000, 430), (kind, _, data, _) => { if (kind == CoreWebView2MouseEventKind.Wheel) { scaled.Add(data); } }, 12);
        check(scaled.SequenceEqual(new[] { unchecked((uint)-60) }));
        var pageRefused = new List<CoreWebView2MouseEventKind>();
        try { NativeScroll.SendDelta(-240, new(1000, 430), (kind, _, _, _) => pageRefused.Add(kind), uint.MaxValue); check(false); }
        catch (InvalidOperationException) { check(pageRefused.Count == 0); }
        foreach (var failing in new[] { CoreWebView2MouseEventKind.Move, CoreWebView2MouseEventKind.Wheel })
        {
            var seen = new List<CoreWebView2MouseEventKind>();
            var failed = false;
            try { NativeScroll.SendDelta(-240, point, (kind, _, _, _) => { seen.Add(kind); if (kind == failing) { throw new InvalidOperationException("send-failed"); } }, NativeScroll.CalibratedLines); }
            catch (InvalidOperationException) { failed = true; }
            check(failed && seen.Count == (failing == CoreWebView2MouseEventKind.Move ? 1 : 2));
        }
    }
}
