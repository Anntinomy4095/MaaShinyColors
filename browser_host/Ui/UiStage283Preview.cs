using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>Only the latest preview for this saved roster can supply a future run's expected team.
/// No cache across requests: card library, manifest and observations can change independently of the profile.</summary>
internal sealed partial class UiStage283Preview(string repoRoot)
{
    private const int TimeoutMs = 15_000;
    private CancellationTokenSource? _pending;
    private Snapshot? _shown;

    [GeneratedRegex(@"\A1[0-9]{9}\z")]
    private static partial Regex PCardId();

    [GeneratedRegex(@"\A2[0-9]{9}\z")]
    private static partial Regex SCardId();

    internal static bool IsPCard(string? id) => id is not null && PCardId().IsMatch(id);

    /// <summary>The team chosen from the recommendations: the P card, then four different S cards; null otherwise.</summary>
    internal static JsonArray? Pick(JsonNode? node)
    {
        if (node is not JsonArray { Count: 5 } cards) { return null; }
        var ids = cards.Select(c => c is JsonValue v && v.TryGetValue<string>(out var id) ? id : "").ToList();
        if (!IsPCard(ids[0]) || ids.Skip(1).Any(id => !SCardId().IsMatch(id)) || ids.Distinct(StringComparer.Ordinal).Count() != 5) { return null; }
        return new JsonArray([.. ids.Select(id => (JsonNode?)JsonValue.Create(id))]);
    }

    /// <summary>One preview request. Lock / Exclude only look for another team; such a result never starts a run.</summary>
    internal sealed record Request(string Stat, int Slot, string Role, long? ReqId = null, string? PCard = null, JsonArray? Pick = null,
        IReadOnlyList<string>? Lock = null, IReadOnlyList<string>? Exclude = null)
    {
        internal bool Constrained => Lock is { Count: > 0 } || Exclude is { Count: > 0 };
    }

    internal sealed record Snapshot(string Stat, int Slot, string Role, JsonObject Owned, string Version, JsonArray Members, string? PCard = null, JsonArray? Pick = null)
    {
        internal bool Attach(JsonObject options, JsonObject? owned)
        {
            if (options["team"]?.GetValue<string>() != "auto" ||
                (options["stat"]?.GetValue<string>() ?? "auto") != Stat ||
                (options["slot"]?.GetValue<int>() ?? 1) != Slot ||
                (options["role_target"]?.GetValue<string>() ?? "auto") != Role ||
                options["p"]?.GetValue<string>() != PCard ||
                !JsonNode.DeepEquals(options["pick"], Pick) ||
                !JsonNode.DeepEquals(Owned, owned)) { return false; }
            options["team_version"] = Version;
            options["team_members"] = Members.DeepClone();
            return true;
        }
    }

    internal bool Attach(JsonObject options, JsonObject? owned) => _shown?.Attach(options, owned) == true;

    internal void Cancel()
    {
        _pending?.Cancel();
        _pending = null;
        _shown = null;
    }

    // Called from the panel thread. Only the isolated CLI runs in the background.
    internal async Task<JsonObject> PreviewAsync(JsonObject? saved, Request request)
    {
        Cancel();
        var owned = saved?.DeepClone().AsObject() ?? new JsonObject();
        using var current = new CancellationTokenSource(TimeoutMs);
        _pending = current;
        try
        {
            var result = await Task.Run(() => RunAdvisor(owned, request, current.Token), current.Token);
            current.Token.ThrowIfCancellationRequested();
            if (result["status"]?.GetValue<string>() == "ok")
            {
                if (result["version"]?.GetValue<string>() is not { Length: > 0 } version ||
                    result["p_card"]?.GetValue<string>() is not { Length: > 0 } p ||
                    result["s_cards"] is not JsonArray { Count: 4 } supports)
                { throw new InvalidOperationException("推荐结果不完整"); }
                var members = new JsonArray(p);
                foreach (var card in supports)
                {
                    if (card?.GetValue<string>() is not { Length: > 0 } id)
                    { throw new InvalidOperationException("推荐成员不完整"); }
                    members.Add(id);
                }
                if (!request.Constrained)
                { _shown = new Snapshot(request.Stat, request.Slot, request.Role, owned, version, members, request.PCard, request.Pick); }
            }
            return result;
        }
        finally
        {
            if (_pending == current) { _pending = null; }
        }
    }

    private async Task<JsonObject> RunAdvisor(JsonObject owned, Request request, CancellationToken token)
    {
        var python = Path.Combine(repoRoot, ".venv", "Scripts", "python.exe");
        var start = UiEngineSupervisor.NewStartInfo(repoRoot, python);
        start.StandardInputEncoding = new UTF8Encoding(false);
        start.ArgumentList.Add("tools/stage283_team_advisor.py");
        start.ArgumentList.Add("--preview");
        start.ArgumentList.Add("--owned-stdin");
        void Add(string name, string? value)
        {
            if (string.IsNullOrEmpty(value)) { return; }
            start.ArgumentList.Add(name);
            start.ArgumentList.Add(value);
        }
        Add("--stat", request.Stat);
        Add("--slot", request.Slot.ToString(System.Globalization.CultureInfo.InvariantCulture));
        Add("--role-target", request.Role);
        Add("--p-card", request.PCard);
        Add("--req-id", request.ReqId?.ToString(System.Globalization.CultureInfo.InvariantCulture));
        Add("--pick", request.Pick is null ? null : string.Join(',', request.Pick.Select(c => c!.GetValue<string>())));
        Add("--lock", string.Join(',', request.Lock ?? []));
        Add("--exclude", string.Join(',', request.Exclude ?? []));

        using var proc = new Process { StartInfo = start };
        token.ThrowIfCancellationRequested();
        if (!proc.Start()) { throw new InvalidOperationException("无法启动推荐程序"); }
        try
        {
            var stdout = proc.StandardOutput.ReadToEndAsync(token);
            var stderr = proc.StandardError.ReadToEndAsync(token);
            await proc.StandardInput.WriteAsync(owned.ToJsonString().AsMemory(), token);
            proc.StandardInput.Close();
            await proc.WaitForExitAsync(token);
            await stderr;
            if (proc.ExitCode != 0 || JsonNode.Parse(await stdout) is not JsonObject result)
            { throw new InvalidOperationException("无法读取推荐结果"); }
            return result;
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
