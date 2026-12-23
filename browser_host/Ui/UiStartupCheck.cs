using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>Reads the installed resources and public card index once per game window and leaves the list of cards to update
/// in the library index. The ordinary updater handles installation.</summary>
internal sealed class UiStartupCheck(string root, UiSupport support, UiCardLibrary library) : IDisposable
{
    private static readonly TimeSpan CardTimeout = TimeSpan.FromSeconds(90);
    private readonly string _id = Guid.NewGuid().ToString("N");
    private readonly CancellationTokenSource _closed = new();
    private Task<string>? _cards;
    private bool _appCheckAccepted;
    private bool _recognitionReady;

    internal void Start(string channel, bool templatesReady)
    {
        if (_cards is not null) { return; }
        _appCheckAccepted = support.StartUpdateCheck(channel).Item2 is null;
        _recognitionReady = templatesReady && OcrPresent(root);
        // A real update reads the same index. Yield the read-only probe instead of polling twice.
        library.Changed += OnLibraryChanged;
        var cancellation = _closed.Token;
        _cards = Task.Run(() => CheckCards(cancellation));
    }

    private void OnLibraryChanged()
    {
        if (library.Running && !_closed.IsCancellationRequested) { _closed.Cancel(); }
    }

    internal JsonObject Snapshot()
    {
        var cards = _cards switch
        {
            { IsCompletedSuccessfully: true } => _cards.Result,
            { IsCompleted: true } => "unavailable",
            _ => "checking",
        };
        var libraryStatus = library.Status();
        var state = (string?)libraryStatus["state"];
        if (state is "done" or "partial" && (bool?)libraryStatus["last"]?["cards_complete"] == true
            && (string?)libraryStatus["error"] is null && !library.AssetsMissing) { cards = "current"; }
        return new JsonObject
        {
            ["id"] = _id,
            ["app_check_accepted"] = _appCheckAccepted,
            ["recognition"] = _cards is null ? null : _recognitionReady ? "ready" : "missing",
            ["cards"] = cards,
        };
    }

    internal static bool OcrPresent(string root)
    {
        var files = new[] { "det.onnx", "rec.onnx", "keys.txt" };
        return new[] { Path.Combine(root, "assets", "resource", "base", "model", "ocr"),
            Path.Combine(root, "dev_assets", "private", "models", "ppocr_v6_small") }
            .Any(folder => files.All(file => File.Exists(Path.Combine(folder, file))));
    }

    private async Task<string> CheckCards(CancellationToken closing)
    {
        if (library.Running) { return "unavailable"; }
        if (library.AssetsMissing) { return "missing"; }
        if (library.DetailsPending) { return "update_available"; }
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(closing);
        timeout.CancelAfter(CardTimeout);
        var python = Path.Combine(root, ".venv", "Scripts", "python.exe");
        var info = UiEngineSupervisor.NewStartInfo(root, python);
        info.RedirectStandardInput = false;
        foreach (var argument in new[] { "-B", "-X", "utf8", "tools/update_card_library.py", "--check-index" })
        { info.ArgumentList.Add(argument); }
        using var process = new Process { StartInfo = info };
        try
        {
            timeout.Token.ThrowIfCancellationRequested();
            if (!process.Start()) { return "unavailable"; }
            var output = process.StandardOutput.ReadToEndAsync(timeout.Token);
            var errors = process.StandardError.ReadToEndAsync(timeout.Token);
            await Task.WhenAll(output, errors, process.WaitForExitAsync(timeout.Token)).ConfigureAwait(false);
            if (process.ExitCode != 0) { return "unavailable"; }
            var state = (string?)JsonNode.Parse(output.Result)?["state"];
            library.ReloadTodo();
            return state is "current" or "missing" or "update_available" ? state : "unavailable";
        }
        catch (Exception error) when (error is IOException or InvalidOperationException or UnauthorizedAccessException
            or System.ComponentModel.Win32Exception or OperationCanceledException or JsonException)
        {
            try { if (!process.HasExited) { process.Kill(entireProcessTree: true); } }
            catch (Exception killError) when (killError is InvalidOperationException or System.ComponentModel.Win32Exception) { }
            return "unavailable";
        }
    }

    public void Dispose()
    {
        library.Changed -= OnLibraryChanged;
        _closed.Cancel();
        _closed.Dispose();
    }
}
