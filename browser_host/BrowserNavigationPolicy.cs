namespace MaaShinyColors.BrowserHost;

/// <summary>Manual browsing includes HTTPS login pages; game automation has its own game-only policy.</summary>
internal static class BrowserNavigationPolicy
{
    internal static bool CanBrowse(string raw) => Uri.TryCreate(raw, UriKind.Absolute, out var uri) &&
        (uri.Scheme == Uri.UriSchemeHttps || uri.AbsoluteUri == "about:blank");

    /// <summary>The game page itself: the only address program input and exploration may be bound to.</summary>
    internal static bool IsGameUri(string raw) => Uri.TryCreate(raw, UriKind.Absolute, out var uri) &&
        uri.Scheme == "https" && uri.Host == "shinycolors.enza.fun" && uri.IsDefaultPort && string.IsNullOrEmpty(uri.UserInfo);
}
