namespace MaaShinyColors.BrowserHost;

/// <summary>Replacing a saved file: an indexer, a virus scanner or a reader can hold the old one for a moment.</summary>
internal static class SafeFile
{
    private const int Attempts = 5, PauseMs = 40;

    /// <summary>Moves <paramref name="temp"/> over <paramref name="target"/>, waiting out a short lock (160 ms at most).
    /// The last failure is thrown as before; the old file is then unchanged.</summary>
    internal static void Replace(string temp, string target)
    {
        for (var attempt = 1; ; attempt++)
        {
            try { File.Move(temp, target, overwrite: true); return; }
            catch (Exception error) when (attempt < Attempts && Busy(error)) { Thread.Sleep(PauseMs); }
        }
    }

    /// <summary>A lock that may pass; a missing file or folder does not.</summary>
    internal static bool Busy(Exception error) =>
        error is UnauthorizedAccessException or IOException and not (FileNotFoundException or DirectoryNotFoundException);
}
