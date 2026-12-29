namespace MaaShinyColors.BrowserHost;

/// <summary>The project folder this host was started from (the one holding project_policy.json).</summary>
internal static class RepoPaths
{
    internal static string Root()
    {
        var root = new DirectoryInfo(Directory.GetCurrentDirectory());
        while (root is not null && !File.Exists(Path.Combine(root.FullName, "project_policy.json"))) { root = root.Parent; }
        return root?.FullName ?? throw new InvalidOperationException("未找到项目文件夹，请从本项目启动。");
    }
}
