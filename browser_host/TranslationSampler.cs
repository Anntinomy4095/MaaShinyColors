using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

namespace MaaShinyColors.BrowserHost;

/// <summary>
/// Fast frames for the translation layer's change checks: PrintWindow(PW_RENDERFULLCONTENT) of the host
/// window's game area, the same DWM path the video recorder uses, mapped to the 1280x720 canvas (nearest pixel when the
/// game is displayed scaled). It reads the host window only: the translated layer and the 翻译球 are separate windows
/// and never appear in it. Text is still read from CapturePreview PNGs. Not part of the input frame binding.
/// </summary>
internal sealed class TranslationSampler(Func<IntPtr, IntPtr, uint, bool>? print = null) : IDisposable
{
    private const uint ClientOnly = 1, RenderFullContent = 2;
    private readonly object _gate = new();
    private Bitmap? _window, _canvas;
    private int _disposed;

    /// <summary>Game pixels (BGRA, 1280x720), or null when the window could not be printed.</summary>
    internal TranslationFrame? Sample(IntPtr window, Size client, Rectangle game)
    {
        if (Volatile.Read(ref _disposed) != 0 || client.Width <= 0 || client.Height <= 0 || game.Width < 16 || game.Height < 16) { return null; }
        try
        {
            lock (_gate)
            {
                if (Volatile.Read(ref _disposed) != 0) { return null; }
                return SampleLocked(window, client, game);
            }
        }
        finally { if (Volatile.Read(ref _disposed) != 0) { Dispose(); } }
    }

    private TranslationFrame? SampleLocked(IntPtr window, Size client, Rectangle game)
    {
        if (_window is null || _window.Size != client)
        {
            _window?.Dispose();
            _window = new Bitmap(client.Width, client.Height, PixelFormat.Format32bppRgb);
        }
        bool printed;
        using (var g = Graphics.FromImage(_window))
        {
            var hdc = g.GetHdc();
            try { printed = (print ?? PrintWindow)(window, hdc, ClientOnly | RenderFullContent); }
            finally { g.ReleaseHdc(hdc); }
        }
        if (!printed || Volatile.Read(ref _disposed) != 0) { return null; }
        var region = Rectangle.Intersect(game, new Rectangle(Point.Empty, client));
        if (region.Size != game.Size) { return null; }
        var source = _window;
        if (region.Size != HostGuard.Canvas)
        {
            _canvas ??= new Bitmap(1280, 720, PixelFormat.Format32bppRgb);
            using var g = Graphics.FromImage(_canvas);
            g.InterpolationMode = InterpolationMode.NearestNeighbor;
            g.PixelOffsetMode = PixelOffsetMode.Half;
            g.CompositingMode = CompositingMode.SourceCopy;
            g.DrawImage(_window, new Rectangle(0, 0, 1280, 720), region, GraphicsUnit.Pixel);
            source = _canvas;
            region = new Rectangle(0, 0, 1280, 720);
        }
        var pixels = new byte[1280 * 720 * 4];
        var data = source.LockBits(region, ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
        try
        {
            for (int y = 0; y < 720; y++) { Marshal.Copy(data.Scan0 + y * data.Stride, pixels, y * 1280 * 4, 1280 * 4); }
        }
        finally { source.UnlockBits(data); }
        return new TranslationFrame([], pixels);
    }

    public void Dispose()
    {
        Interlocked.Exchange(ref _disposed, 1);
        // PrintWindow synchronously asks the owning UI thread to draw. That thread must never wait for its lock.
        // An in-flight sample owns its bitmaps until PrintWindow returns, then releases them in its finally block.
        if (!Monitor.TryEnter(_gate)) { return; }
        try { Release(); }
        finally { Monitor.Exit(_gate); }
    }

    private void Release()
    {
        _window?.Dispose();
        _canvas?.Dispose();
        _window = _canvas = null;
    }

    [DllImport("user32.dll")] private static extern bool PrintWindow(IntPtr window, IntPtr hdc, uint flags);
}
