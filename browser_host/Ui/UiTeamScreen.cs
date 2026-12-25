using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>ノウハウ → 带书 「读取画面」: one display-layer frame (no input frame binding) read by tools/team_screen_read.py.
/// Read-only. The frame is piped, never written to disk; nothing is sent to the game.</summary>
internal sealed class UiTeamScreen(string repoRoot, Func<Task<byte[]?>> frame, Func<bool> busy)
{
    private const int TimeoutMs = 20_000;
    private bool _running;

    /// <summary>({slot: card id}, null) or (null, 中文原因).</summary>
    internal async Task<(JsonObject? Cards, string? Error)> ReadAsync()
    {
        if (busy()) { return (null, "正在运行任务或扫描"); }
        if (_running) { return (null, "正在读取"); }
        _running = true;
        try
        {
            if (await frame() is not { Length: > 0 } png) { return (null, "游戏画面尚未就绪"); }
            using var limit = new CancellationTokenSource(TimeoutMs);
            var result = await Task.Run(() => Run(png, limit.Token), limit.Token);
            return Cards(result);
        }
        catch (Exception ex) when (ex is OperationCanceledException or IOException or InvalidOperationException or JsonException
            or System.ComponentModel.Win32Exception or System.Runtime.InteropServices.COMException)
        { return (null, "读取失败，请重试"); }
        finally { _running = false; }
    }

    internal static (JsonObject? Cards, string? Error) Cards(JsonObject result) => (string?)result["status"] switch
    {
        "ok" when result["cards"] is JsonObject cards => (cards.DeepClone().AsObject(), null),
        "no_team" => (null, "请先在游戏中打开编队页"),
        "no_library" => (null, "请先更新卡资料"),
        _ => (null, "读取失败，请重试"),
    };

    private async Task<JsonObject> Run(byte[] png, CancellationToken token)
    {
        var start = UiEngineSupervisor.NewStartInfo(repoRoot, Path.Combine(repoRoot, ".venv", "Scripts", "python.exe"));
        start.ArgumentList.Add("tools/team_screen_read.py");
        using var proc = new Process { StartInfo = start };
        if (!proc.Start()) { throw new InvalidOperationException("无法启动读取程序"); }
        try
        {
            var stdout = proc.StandardOutput.ReadToEndAsync(token);
            var stderr = proc.StandardError.ReadToEndAsync(token);
            await proc.StandardInput.BaseStream.WriteAsync(png, token);
            proc.StandardInput.Close();
            await proc.WaitForExitAsync(token);
            await stderr;
            return JsonNode.Parse(await stdout) as JsonObject ?? throw new InvalidOperationException("无法读取结果");
        }
        finally
        {
            if (!proc.HasExited)
            {
                try { proc.Kill(entireProcessTree: true); }
                catch (Exception ex) when (ex is InvalidOperationException or System.ComponentModel.Win32Exception or AggregateException) { }
            }
        }
    }
}
