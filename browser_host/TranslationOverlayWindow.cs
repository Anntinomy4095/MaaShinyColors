using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

namespace MaaShinyColors.BrowserHost;

/// <summary>An owned, non-activating, click-through layer of translated labels, faded in and out.</summary>
internal sealed class TranslationOverlayWindow : NativeWindow, IDisposable
{
    public TranslationOverlayWindow(IntPtr owner)
    {
        CreateHandle(new CreateParams
        {
            Parent = owner,
            Style = unchecked((int)0x80000000), // WS_POPUP
            ExStyle = 0x080800A0, // WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
        });
    }

    private const float LayerInMs = 110, LayerOutMs = 140, PatchInMs = 110, PatchOutMs = 120;
    private readonly System.Windows.Forms.Timer _timer = new() { Interval = 15 };
    private readonly List<Entry> _entries = [];
    private IntPtr _dc, _bitmap, _previous, _bits;
    private Size _size;
    private Rectangle _viewport;
    private float _layer;
    private bool _layerShown, _visible, _dirty;
    private long _last;

    private sealed class Entry(TranslationPatch patch, float alpha)
    {
        internal TranslationPatch Patch { get; } = patch;
        internal float Alpha { get; set; } = alpha;
        internal bool Wanted { get; set; } = true;
    }

    /// <summary>
    /// Shows these translated labels over the displayed game (transparent elsewhere), scaled from 1280x720. The layer
    /// fades in; while it is up, a label that appears fades in and one that is no longer wanted fades out.
    /// </summary>
    public void Show(Rectangle viewport, IReadOnlyList<TranslationPatch> patches)
    {
        if (!_layerShown && _layer <= 0)
        {
            // A fresh layer: draw every label at once and fade the whole layer in (no per-label redraws).
            _entries.Clear();
            foreach (var patch in patches) { _entries.Add(new Entry(patch, 1)); }
        }
        else
        {
            foreach (var entry in _entries) { entry.Wanted = patches.Contains(entry.Patch); }
            foreach (var patch in patches)
            {
                if (!_entries.Any(e => ReferenceEquals(e.Patch, patch))) { _entries.Add(new Entry(patch, 0)); }
            }
        }
        _layerShown = true;
        _viewport = viewport;
        _dirty = true;
        Step();
        Animate();
    }

    /// <summary>Fades the whole layer out, then hides it.</summary>
    public void FadeOut()
    {
        if (!_visible) { return; }
        _layerShown = false;
        Animate();
    }

    private void Animate()
    {
        if (_timer.Enabled) { return; }
        _last = System.Diagnostics.Stopwatch.GetTimestamp();
        if (_timer.Tag is null)
        {
            _timer.Tag = true;
            _timer.Tick += (_, _) => Step();
        }
        _timer.Start();
    }

    // One animation frame: label fades need a redraw; a whole-layer fade only changes the window's constant alpha.
    private void Step()
    {
        var now = System.Diagnostics.Stopwatch.GetTimestamp();
        var ms = (float)((now - _last) * 1000.0 / System.Diagnostics.Stopwatch.Frequency);
        _last = now;
        var settled = true;
        foreach (var entry in _entries)
        {
            var target = entry.Wanted ? 1f : 0f;
            if (entry.Alpha == target) { continue; }
            entry.Alpha = entry.Wanted ? Math.Min(1, entry.Alpha + ms / PatchInMs) : Math.Max(0, entry.Alpha - ms / PatchOutMs);
            _dirty = true;
            settled &= entry.Alpha == target;
        }
        if (_entries.RemoveAll(e => !e.Wanted && e.Alpha <= 0) > 0) { _dirty = true; }
        var layer = _layerShown ? Math.Min(1, _layer + ms / LayerInMs) : Math.Max(0, _layer - ms / LayerOutMs);
        var layerChanged = layer != _layer;
        _layer = layer;
        settled &= _layer == (_layerShown ? 1 : 0);
        if (!_layerShown && _layer <= 0)
        {
            Hide();
            return;
        }
        if (_dirty) { Draw(); }
        else if (layerChanged) { SetOpacity(); }
        if (settled) { _timer.Stop(); }
    }

    private static float Ease(float t) => t * t * (3 - 2 * t);

    private void Draw()
    {
        _dirty = false;
        var viewport = _viewport;
        Surface(viewport.Size);
        using (var canvas = new Bitmap(viewport.Width, viewport.Height, viewport.Width * 4, PixelFormat.Format32bppPArgb, _bits))
        using (var graphics = Graphics.FromImage(canvas))
        using (var faded = new ImageAttributes())
        {
            graphics.Clear(Color.Transparent);
            graphics.ScaleTransform(viewport.Width / 1280f, viewport.Height / 720f);
            graphics.InterpolationMode = InterpolationMode.Bilinear;
            graphics.PixelOffsetMode = PixelOffsetMode.Half;
            foreach (var entry in _entries)
            {
                var image = entry.Patch.Image;
                var bounds = entry.Patch.Bounds;
                if (entry.Alpha >= 1) { graphics.DrawImage(image, bounds); continue; }
                if (entry.Alpha <= 0) { continue; }
                faded.SetColorMatrix(new ColorMatrix { Matrix33 = Ease(entry.Alpha) });
                graphics.DrawImage(image, bounds, 0, 0, image.Width, image.Height, GraphicsUnit.Pixel, faded);
            }
        }
        var position = viewport.Location;
        var size = viewport.Size;
        var origin = Point.Empty;
        var blend = new Blend { ConstantAlpha = Opacity, AlphaFormat = 1 };
        if (!UpdateLayeredWindow(Handle, IntPtr.Zero, ref position, ref size, _dc, ref origin, 0, ref blend, 2))
        { throw new InvalidOperationException("无法显示译文图层。"); }
        if (!_visible)
        {
            ShowWindow(Handle, 4); // SW_SHOWNOACTIVATE
            _visible = true;
        }
    }

    private byte Opacity => (byte)Math.Round(255 * Ease(Math.Clamp(_layer, 0, 1)));

    private void SetOpacity()
    {
        var blend = new Blend { ConstantAlpha = Opacity, AlphaFormat = 1 };
        UpdateLayeredBlend(Handle, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, 0, ref blend, 2);
    }

    private void Surface(Size size)
    {
        if (_dc != IntPtr.Zero && size == _size) { return; }
        Release();
        _dc = CreateCompatibleDC(IntPtr.Zero);
        if (_dc == IntPtr.Zero) { throw new InvalidOperationException("无法创建译文图层。"); }
        var info = new BitmapInfo { HeaderSize = 40, Width = size.Width, Height = -size.Height, Planes = 1, BitCount = 32 };
        _bitmap = CreateDIBSection(_dc, ref info, 0, out _bits, IntPtr.Zero, 0);
        if (_bitmap == IntPtr.Zero) { Release(); throw new InvalidOperationException("无法分配译文图层。"); }
        _previous = SelectObject(_dc, _bitmap);
        if (_previous == IntPtr.Zero) { Release(); throw new InvalidOperationException("无法绘制译文图层。"); }
        _size = size;
    }

    private void Release()
    {
        if (_previous != IntPtr.Zero) { SelectObject(_dc, _previous); }
        if (_bitmap != IntPtr.Zero) { DeleteObject(_bitmap); }
        if (_dc != IntPtr.Zero) { DeleteDC(_dc); }
        _dc = _bitmap = _previous = _bits = IntPtr.Zero;
        _size = Size.Empty;
    }

    /// <summary>Hides the layer at once (navigation, a hidden host).</summary>
    public void Hide()
    {
        _timer.Stop();
        _entries.Clear();
        _layer = 0;
        _layerShown = _visible = false;
        if (Handle != IntPtr.Zero) { ShowWindow(Handle, 0); }
    }

    public void Dispose()
    {
        _timer.Dispose();
        Release();
        if (Handle != IntPtr.Zero) { DestroyHandle(); }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BitmapInfo
    {
        public uint HeaderSize;
        public int Width, Height;
        public ushort Planes, BitCount;
        public uint Compression, SizeImage;
        public int XPelsPerMeter, YPelsPerMeter;
        public uint ColorsUsed, ColorsImportant;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Blend { public byte Operation, Flags, ConstantAlpha, AlphaFormat; }

    [DllImport("gdi32.dll")] private static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] private static extern IntPtr CreateDIBSection(IntPtr dc, ref BitmapInfo info, uint usage, out IntPtr bits, IntPtr section, uint offset);
    [DllImport("gdi32.dll")] private static extern IntPtr SelectObject(IntPtr dc, IntPtr obj);
    [DllImport("gdi32.dll")] private static extern bool DeleteObject(IntPtr obj);
    [DllImport("gdi32.dll")] private static extern bool DeleteDC(IntPtr dc);
    [DllImport("user32.dll")] private static extern bool ShowWindow(IntPtr window, int show);
    [DllImport("user32.dll")] private static extern bool UpdateLayeredWindow(IntPtr window, IntPtr screen, ref Point target, ref Size size,
        IntPtr source, ref Point origin, uint colorKey, ref Blend blend, uint flags);
    [DllImport("user32.dll", EntryPoint = "UpdateLayeredWindow")]
    private static extern bool UpdateLayeredBlend(IntPtr window, IntPtr screen, IntPtr target, IntPtr size,
        IntPtr source, IntPtr origin, uint colorKey, ref Blend blend, uint flags);
}
