using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace MaaShinyColors.BrowserHost;

/// <summary>
/// 283 Stage route matcher for CoreWebView2 SourceChanged / HistoryChanged (
/// 「宿主侧约束」 1). Null until a real 283 Stage route has been confirmed live: route changes then only open a frame window
/// for a running worker. Reads the URL the host already has; no DOM or script injection.
/// </summary>
internal static class Stage283Route
{
    internal static readonly Func<string, bool>? Matcher = null;
}

/// <summary>
/// The panel's 283 Stage corrections (stage283.override.*; protocol 「overrides.json（面板修正，宿主独写）」, read by
/// agent/core/stage283_session.parse_overrides). Only the host writes dev_assets/private/stage283/overrides.json,
/// atomically (temp file + replace), and every change adds one to rev (it never goes back, also across restarts):
/// <code>
/// {"version": 1, "rev": 7,
///  "insights": ["…", "…"] | null,                       // the whole ordered list (max 8), replaces the observed one
///  "stage_rules": {"confirm_max": 4, "confirm_exact": null}, // a present key overrides, null = no limit
///  "cards": [{"index": 3, "position": "S", "rank": 7, "marks": ["+t20", "r"]}]}   // only while that card is in the slot
/// </code>
/// insight add / remove start from the current corrected list, else from the worker's latest session.insights (the live
/// state, else its session.json, read only).
/// </summary>
internal sealed class Stage283Overrides
{
    internal const int Version = 1, MaxInsights = 8, MaxName = 40, MaxIndex = 19;   // up to 20 cards (S2 「20枚」 effect)
    /// <summary>agent/core/stage283_session.MARK_PATTERN, whole string.</summary>
    internal const string MarkPattern = @"^(?:\+t[0-9]{1,3}|\+s[0-9]{1,2}(?:\.[0-9])?|\+t|\+s|x|r|w|d(?:[1-9]|1[0-3])?)$";
    internal static readonly string[] Commands = ["stage283.override.insight", "stage283.override.insight_order",
        "stage283.override.stage_rules", "stage283.override.card_mark", "stage283.override.clear"];
    private static readonly string[] Positions = ["S", "L", "O", "N"];

    private readonly string _path;
    private readonly Func<IReadOnlyList<string>?> _observed;
    private int _rev;
    private List<string>? _insights;
    // Present keys only (a key mapped to null cancels that limit).
    private SortedDictionary<string, int?> _rules = new(StringComparer.Ordinal);
    private SortedDictionary<int, Card> _cards = new();

    private sealed record Card(string Position, int Rank, string[] Marks);

    /// <param name="observed">The worker's latest session.insights (named slots only); null when there is none.</param>
    internal Stage283Overrides(string root, Func<IReadOnlyList<string>?>? observed = null)
    {
        _path = Path.Combine(Path.GetFullPath(root), "dev_assets", "private", "stage283", "overrides.json");
        _observed = observed ?? (() => null);
        try
        {
            if (File.Exists(_path) && JsonNode.Parse(File.ReadAllText(_path)) is JsonObject saved) { Read(saved); }
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException) { }
    }

    internal string FilePath => _path;
    internal int Rev => _rev;

    /// <summary>One stage283.override.* command whose params already passed the protocol schema. Null = saved.</summary>
    internal string? Apply(string command, JsonElement p)
    {
        static int? Int(JsonElement value) => value.ValueKind == JsonValueKind.Number ? value.GetInt32() : null;
        return command switch
        {
            "stage283.override.insight" => Insight(p.GetProperty("action").GetString()!, p.GetProperty("name").GetString()!),
            "stage283.override.insight_order" => Order(p.GetProperty("names") is { ValueKind: JsonValueKind.Array } names
                ? names.EnumerateArray().Select(v => v.GetString() ?? "").ToList() : null),
            "stage283.override.stage_rules" => StageRules(
                p.TryGetProperty("confirm_max", out var max) ? (true, Int(max)) : (false, null),
                p.TryGetProperty("confirm_exact", out var exact) ? (true, Int(exact)) : (false, null)),
            "stage283.override.card_mark" => CardMark(p.GetProperty("index").GetInt32(), p.GetProperty("position").GetString()!,
                p.GetProperty("rank").GetInt32(), p.GetProperty("marks") is { ValueKind: JsonValueKind.Array } marks
                    ? marks.EnumerateArray().Select(v => v.GetString() ?? "").ToList() : null),
            "stage283.override.clear" => Clear(),
            _ => "未知修正。",
        };
    }

    /// <summary>add / remove one insight on the current list (the correction, else what the worker last saw).</summary>
    internal string? Insight(string action, string name)
    {
        name = name.Trim();
        if (name.Length == 0 || name.Length > MaxName) { return "心得名无效。"; }
        var seed = _insights ?? _observed() ?? SessionInsights();
        var list = seed.Where(n => !string.IsNullOrWhiteSpace(n)).Select(n => n.Trim()).Distinct().Take(MaxInsights).ToList();
        if (action == "add")
        {
            if (list.Contains(name)) { return null; }
            if (list.Count >= MaxInsights) { return $"心得最多 {MaxInsights} 个。"; }
            list.Add(name);
        }
        else if (!list.Remove(name)) { return null; }
        return Commit(() => _insights = list);
    }

    // The worker's own session.json next to overrides.json (read only), when no live state is at hand.
    private IReadOnlyList<string> SessionInsights()
    {
        try
        {
            var session = Path.Combine(Path.GetDirectoryName(_path)!, "session.json");
            if (File.Exists(session) && JsonNode.Parse(File.ReadAllText(session))?["insights"] is JsonArray list)
            { return list.Select(n => n is JsonValue v && v.TryGetValue<string>(out var t) ? t : "").ToList(); }
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException) { }
        return [];
    }

    /// <summary>The whole ordered list; null goes back to the observed list.</summary>
    internal string? Order(IReadOnlyList<string>? names)
    {
        var clean = names?.Select(n => n.Trim()).ToList();
        if (clean is not null && (clean.Count > MaxInsights || clean.Any(n => n.Length == 0 || n.Length > MaxName)
            || clean.Distinct().Count() != clean.Count)) { return "心得列表无效。"; }
        return Commit(() => _insights = clean);
    }

    /// <summary>The stage rule keys to override (a missing key follows the observed rule; null = no limit).</summary>
    internal string? StageRules((bool Set, int? Value) confirmMax, (bool Set, int? Value) confirmExact)
    {
        if (confirmMax.Value is < 1 or > 5 || confirmExact.Value is < 1 or > 5) { return "出牌规则无效。"; }
        if (confirmMax.Value is not null && confirmExact.Value is not null) { return "出牌规则只能选一种。"; }
        return Commit(() =>
        {
            _rules = new(StringComparer.Ordinal);
            if (confirmMax.Set) { _rules["confirm_max"] = confirmMax.Value; }
            if (confirmExact.Set) { _rules["confirm_exact"] = confirmExact.Value; }
        });
    }

    /// <summary>The whole mark list of the card now at <paramref name="index"/> (bound to its position + rank); null
    /// removes the correction for that slot.</summary>
    internal string? CardMark(int index, string position, int rank, IReadOnlyList<string>? marks)
    {
        if (index is < 0 or > MaxIndex || !Positions.Contains(position) || rank is < 1 or > 13) { return "手牌无效。"; }
        if (marks is not null && (marks.Any(m => !Regex.IsMatch(m, MarkPattern, RegexOptions.CultureInvariant)) || marks.Distinct().Count() != marks.Count
            || marks.Count(m => m.StartsWith("+t", StringComparison.Ordinal)) > 1 || marks.Count(m => m.StartsWith("+s", StringComparison.Ordinal)) > 1
            || marks.Count(m => m.StartsWith('d')) > 1)) { return "手牌标记无效。"; }
        return Commit(() =>
        {
            if (marks is null) { _cards.Remove(index); } else { _cards[index] = new Card(position, rank, marks.ToArray()); }
        });
    }

    /// <summary>Every correction removed (rev still grows so the worker sees the change).</summary>
    internal string? Clear() => Commit(() =>
    {
        _insights = null;
        _rules = new(StringComparer.Ordinal);
        _cards = new();
    });

    /// <summary>The file content (also status.update.stage283.overrides).</summary>
    internal JsonObject Snapshot()
    {
        var rules = new JsonObject();
        foreach (var (key, value) in _rules) { rules[key] = value; }
        return new JsonObject
        {
            ["version"] = Version,
            ["rev"] = _rev,
            ["insights"] = _insights is null ? null : new JsonArray(_insights.Select(n => (JsonNode)n).ToArray()),
            ["stage_rules"] = rules,
            ["cards"] = new JsonArray(_cards.Select(c => (JsonNode)new JsonObject
            {
                ["index"] = c.Key, ["position"] = c.Value.Position, ["rank"] = c.Value.Rank,
                ["marks"] = new JsonArray(c.Value.Marks.Select(m => (JsonNode)m).ToArray()),
            }).ToArray()),
        };
    }

    // Apply, bump rev, write atomically; a failed write puts the previous state back.
    private string? Commit(Action change)
    {
        var before = Snapshot();
        change();
        _rev++;
        var json = Snapshot().ToJsonString(new JsonSerializerOptions
        { WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping });
        var temp = _path + ".tmp";
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
            File.WriteAllText(temp, json, new UTF8Encoding(false));
            SafeFile.Replace(temp, _path);
            return null;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            try { File.Delete(temp); } catch (Exception cleanup) when (cleanup is IOException or UnauthorizedAccessException) { }
            Read(before);
            return "修正未能保存。";
        }
    }

    // A saved file of another version or with bad entries keeps only its rev (so rev never goes back) and valid parts.
    private void Read(JsonObject saved)
    {
        _rev = saved["rev"] is JsonValue rev && rev.TryGetValue<int>(out var number) && number > 0 ? number : 0;
        var current = saved["version"] is JsonValue v && v.TryGetValue<int>(out var version) && version == Version;
        _insights = current && saved["insights"] is JsonArray names
            ? names.Select(n => n is JsonValue s && s.TryGetValue<string>(out var t) ? t.Trim() : "")
                .Where(t => t.Length is > 0 and <= MaxName).Distinct().Take(MaxInsights).ToList()
            : null;
        _rules = new(StringComparer.Ordinal);
        if (current && saved["stage_rules"] is JsonObject rules)
        {
            foreach (var key in new[] { "confirm_max", "confirm_exact" })
            {
                if (!rules.ContainsKey(key)) { continue; }
                if (rules[key] is null) { _rules[key] = null; }
                else if (rules[key] is JsonValue value && value.TryGetValue<int>(out var n) && n is >= 1 and <= 5) { _rules[key] = n; }
            }
        }
        _cards = new();
        if (current && saved["cards"] is JsonArray cards)
        {
            foreach (var item in cards.OfType<JsonObject>())
            {
                if (item["index"] is not JsonValue i || !i.TryGetValue<int>(out var index) || index is < 0 or > MaxIndex) { continue; }
                if (item["position"] is not JsonValue p || !p.TryGetValue<string>(out var position) || !Positions.Contains(position)) { continue; }
                if (item["rank"] is not JsonValue r || !r.TryGetValue<int>(out var rank) || rank is < 1 or > 13) { continue; }
                if (item["marks"] is not JsonArray list) { continue; }
                var marks = list.Select(m => m is JsonValue s && s.TryGetValue<string>(out var t) ? t : "")
                    .Where(t => Regex.IsMatch(t, MarkPattern, RegexOptions.CultureInvariant)).Distinct().ToArray();
                _cards[index] = new Card(position, rank, marks);
            }
        }
    }
}
