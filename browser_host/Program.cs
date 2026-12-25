using System.Globalization;

namespace MaaShinyColors.BrowserHost;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        InstallCrashLog();
        if (args.SequenceEqual(new[] { "--self-test-appeal-timing" }))
        {
            AppealTimingSelfTest.RunStandalone().GetAwaiter().GetResult();
            return;
        }
        if (args.SequenceEqual(new[] { "--self-test-selection-loop" }))
        {
            SelectionLoopSelfTest.Run();
            return;
        }
        if (args.SequenceEqual(new[] { "--self-test-repeatable-navigation" }))
        {
            RepeatableNavigationSelfTest.RunStandalone();
            return;
        }
        if (args.SequenceEqual(new[] { "--self-test-pipeline-input" }))
        {
            PipelineInputSelfTest.RunStandalone().GetAwaiter().GetResult();
            return;
        }
        if (args.SequenceEqual(new[] { "--self-test-produce-explore" }))
        {
            ProduceExploreSelfTest.RunStandalone().GetAwaiter().GetResult();
            return;
        }
        if (args.SequenceEqual(new[] { "--self-test-daily-settings" }))
        {
            DailySettingsSelfTest.Run();
            return;
        }
        if (args.SequenceEqual(new[] { "--self-test-navigation" }))
        {
            NavigationSelfTest.Run().GetAwaiter().GetResult();
            return;
        }
        Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        if (args.SequenceEqual(new[] { "--self-test-translation" }))
        {
            TranslationSelfTest.Run();
            return;
        }
        if (args.Length == 2 && args[0] == "--self-test-stage283-worker")
        {
            // Offline: the real 283 Stage worker with recorded frames from a private folder; no game, no input.
            Environment.ExitCode = Stage283WorkerSelfTest.Run(args[1]);
            return;
        }
        if (args.SequenceEqual(new[] { "--self-test-ui" }))
        {
            // Offline UI panel self-test: local maa-ui.test page only, never the game.
            Ui.UiSelfTest.Run();
            return;
        }
        if (args.SequenceEqual(new[] { "--self-test-ui-dock" }))
        {
            // U4: own Composition demo page (never the game) with the new UI panel docked.
            UiDockSelfTest.Run();
            return;
        }
        if (args.Length > 0 && args[0] == Ui.UiShellOptions.PreviewSwitch)
        {
            // Offline UI preview: no game WebView, no remote URL, no input. Only --ui-devtools may follow;
            // in particular it can never be combined with --composition-game.
            try { Application.Run(new Ui.UiShellForm(Ui.UiShellOptions.ForPreview(args.Skip(1).ToArray()))); }
            catch (Exception exception)
            {
                MessageBox.Show(exception.Message, "MaaShinyColors 界面预览", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            return;
        }
        if (args.Length > 0 && args[0] == "--self-test-background")
        {
            // Opens its own window on the local heartbeat page; never loads the game.
            BackgroundSelfTest.Run(args.Skip(1).ToArray());
            return;
        }

        try
        {
            var options = BrowserHostOptions.Parse(args);
            Form form = options.CompositionDemo || options.CompositionGame
                ? new CompositionDemoForm(options)
                : options.OfflineDemo
                ? new OfflineHarnessForm(options)
                : new BrowserHostForm(options);
            Application.Run(form);
        }
        catch (Exception exception)
        {
            WriteCrash("startup", exception);
            MessageBox.Show(
                string.Format(
                    CultureInfo.CurrentCulture,
                    "MaaShinyColors 启动失败：{0}",
                    exception.Message),
                BrowserHostOptions.DefaultWindowTitle,
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
        }
    }

    /// <summary>2026-12-03 report (host flashes and vanishes, no log): record every unhandled exception — UI thread,
    /// background threads, unobserved tasks — in dev_assets/private/run_logs/host-crash.log before the process dies.
    /// The launcher shows the tail of this file when the host exits right after starting.</summary>
    private static void InstallCrashLog()
    {
        try
        {
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
            Application.ThreadException += (_, e) =>
            {
                WriteCrash("ui-thread", e.Exception);
                MessageBox.Show($"MaaShinyColors 出错：{e.Exception.Message}", BrowserHostOptions.DefaultWindowTitle,
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
            };
            AppDomain.CurrentDomain.UnhandledException += (_, e) => WriteCrash("unhandled", e.ExceptionObject as Exception);
            TaskScheduler.UnobservedTaskException += (_, e) => { WriteCrash("task", e.Exception); e.SetObserved(); };
        }
        catch (Exception) { }  // never let the crash log itself stop the start
    }

    private static void WriteCrash(string kind, Exception? exception)
    {
        try
        {
            var dir = Path.Combine(AppContext.BaseDirectory, "..", "dev_assets", "private", "run_logs");
            if (!Directory.Exists(Path.Combine(AppContext.BaseDirectory, "..", "dev_assets")))
            {
                dir = Path.Combine(Environment.CurrentDirectory, "dev_assets", "private", "run_logs");
            }
            Directory.CreateDirectory(dir);
            var arch = Environment.Is64BitProcess ? "x64" : "x86";
            File.AppendAllText(Path.Combine(dir, "host-crash.log"),
                $"{DateTimeOffset.Now:O} [{kind}] {Environment.OSVersion} {arch}{Environment.NewLine}{exception}{Environment.NewLine}{Environment.NewLine}");
        }
        catch (Exception) { }
    }
}
