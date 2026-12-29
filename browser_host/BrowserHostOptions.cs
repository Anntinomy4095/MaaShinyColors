namespace MaaShinyColors.BrowserHost;

internal sealed record BrowserHostOptions(
    Uri StartUri,
    string UserDataFolder,
    string? BridgeSession,
    bool CompositionDemo = false,
    bool CompositionGame = false,
    bool EnablePipelineInput = false,
    bool BackgroundKeepalive = false,
    string DemoPage = "index.html",
    bool OmitBackgroundArguments = false,
    bool EnableProduceExplore = false,
    bool UiPanel = false,
    bool TranslateGame = false)
{
    public const string DefaultWindowTitle = "MaaShinyColors BrowserHost";
    public const string BrowserDemoTitle = "MaaShinyColors BrowserDemo";
    public const string CompositionGameTitle = "MaaShinyColors";
    public const int ViewportWidth = 1280;
    public const int ViewportHeight = 720;

    private static readonly Uri DefaultStartUri =
        new("https://shinycolors.enza.fun/");

    public static BrowserHostOptions Parse(string[] args)
    {
        Uri startUri = DefaultStartUri;
        string? userDataFolder = null;
        string? bridgeSession = null;
        var compositionDemo = false;
        var compositionGame = false;
        var enablePipelineInput = false;
        var backgroundKeepalive = false;
        var enableProduceExplore = false;
        var uiPanel = false;
        var translateGame = false;

        for (var index = 0; index < args.Length; index++)
        {
            switch (args[index])
            {
                case "--url":
                    startUri = ParseHttpsUri(NextValue(args, ref index, "--url"));
                    break;
                case "--user-data-dir":
                    userDataFolder = Path.GetFullPath(
                        NextValue(args, ref index, "--user-data-dir"));
                    break;
                case "--composition-demo":
                    compositionDemo = true;
                    break;
                case "--composition-game":
                    compositionGame = true;
                    break;
                case "--immersive-translation":
                    translateGame = true;
                    break;
                case "--enable-pipeline-input":
                    enablePipelineInput = true;
                    break;
                case "--enable-produce-explore":
                    enableProduceExplore = true;
                    break;
                case "--ui-panel":
                    // Offline verification only: dock the new UI panel next to the owned Composition demo page.
                    uiPanel = true;
                    break;
                case "--background-keepalive":
                    backgroundKeepalive = true;
                    break;
                case "--bridge-session":
                    bridgeSession = Path.GetFullPath(
                        NextValue(args, ref index, "--bridge-session"));
                    break;
                default:
                    throw new ArgumentException($"未知参数：{args[index]}");
            }
        }

        userDataFolder ??= DefaultUserDataFolder();
        if (compositionGame == compositionDemo)
        { throw new ArgumentException("请从 MaaShinyColors 启动程序打开（需要 --composition-game 或 --composition-demo 其中之一）。"); }
        // Endpoint for the Maa custom controller.
        if (enablePipelineInput && (!compositionGame || !BrowserNavigationPolicy.IsGameUri(startUri.AbsoluteUri)))
        { throw new ArgumentException("Pipeline 输入必须显式绑定 Composition 游戏 HTTPS 宿主。"); }
        // Default-off supervised exploration grid: rides on the pipeline-click endpoint only.
        if (enableProduceExplore && (!enablePipelineInput || !compositionGame ||
            !BrowserNavigationPolicy.IsGameUri(startUri.AbsoluteUri)))
        { throw new ArgumentException("监督探索网格必须与 --enable-pipeline-input 一起绑定 Composition 游戏 HTTPS 宿主。"); }
        if (uiPanel && !compositionDemo)
        { throw new ArgumentException("--ui-panel 只用于自有 Composition 测试页（游戏宿主默认已使用新界面）。"); }
        if (translateGame && !compositionGame)
        { throw new ArgumentException("沉浸翻译需要游戏宿主。"); }
        return new BrowserHostOptions(
            startUri, userDataFolder, bridgeSession, compositionDemo, compositionGame, enablePipelineInput, backgroundKeepalive,
            EnableProduceExplore: enableProduceExplore, UiPanel: uiPanel, TranslateGame: translateGame);
    }

    /// <summary>U4: the game host docks the isolated UI panel; the demo page only with --ui-panel.</summary>
    public bool DockedUiPanel => CompositionGame || (CompositionDemo && UiPanel);

    public string WindowTitle => CompositionGame ? CompositionGameTitle : BrowserDemoTitle;

    private static string NextValue(
        IReadOnlyList<string> args,
        ref int index,
        string option)
    {
        index++;
        if (index >= args.Count || string.IsNullOrWhiteSpace(args[index]))
        {
            throw new ArgumentException($"{option} 缺少参数值。");
        }

        return args[index];
    }

    private static Uri ParseHttpsUri(string raw)
    {
        if (!Uri.TryCreate(raw, UriKind.Absolute, out var uri) ||
            !string.Equals(uri.Scheme, Uri.UriSchemeHttps, StringComparison.Ordinal))
        {
            throw new ArgumentException("浏览器宿主只允许 HTTPS 起始地址。");
        }

        return uri;
    }

    private static string DefaultUserDataFolder()
    {
        var current = new DirectoryInfo(Directory.GetCurrentDirectory());
        while (current is not null)
        {
            if (File.Exists(Path.Combine(current.FullName, "project_policy.json")))
            {
                return Path.Combine(
                    current.FullName,
                    "dev_assets",
                    "private",
                    "webview2-profile");
            }

            current = current.Parent;
        }

        return Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "MaaShinyColors",
            "BrowserHost");
    }
}
