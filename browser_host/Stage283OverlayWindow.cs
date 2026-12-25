using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

namespace MaaShinyColors.BrowserHost;

/// <summary>
/// 283 Stage 半自动 highlight layer: an owned, non-activating, click-through layered window
/// over the game display with a short marker under each recommended card (Stage283Watch.ReadHighlights: 1280x720
/// canvas bars scaled to the displayed game): a rounded bar with a small pointer up to the card, pink for 出牌 and blue
/// for 换牌 like the game's two buttons. Transparent everywhere else and never hit-tested (WS_EX_TRANSPARENT), so the
/// user's clicks reach the game, and nothing covers the cards themselves.
/// </summary>
internal sealed class Stage283OverlayWindow : NativeWindow, IDisposable
{
    public Stage283OverlayWindow(IntPtr owner)
    {
        CreateHandle(new CreateParams
        {
            Parent = owner,
            Style = unchecked((int)0x80000000), // WS_POPUP
            ExStyle = 0x080800A0, // WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
        });
    }

    private static readonly Color Play = Color.FromArgb(255, 238, 90, 156);    // the game's 確定 pink
    private static readonly Color Change = Color.FromArgb(255, 59, 147, 230);  // the game's 変更 blue
    private static readonly Color Edge = Color.FromArgb(235, 255, 255, 255);
    private static readonly Color Shade = Color.FromArgb(70, 0, 0, 0);
    private IntPtr _dc, _bitmap, _previous, _bits;
    private Size _size;

    internal bool Visible { get; private set; }

    /// <summary>Draws these canvas marker bars over <paramref name="viewport"/> (screen pixels of the displayed game).</summary>
    internal void Show(Rectangle viewport, IReadOnlyList<Rectangle> boxes, bool change = false)
    {
        if (viewport.Width < 16 || viewport.Height < 16) { throw new ArgumentException("game display too small"); }
        Surface(viewport.Size);
        using (var canvas = new Bitmap(viewport.Width, viewport.Height, viewport.Width * 4, PixelFormat.Format32bppPArgb, _bits))
        using (var graphics = Graphics.FromImage(canvas))
        {
            graphics.Clear(Color.Transparent);
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            graphics.ScaleTransform(viewport.Width / 1280f, viewport.Height / 720f);
            using var fill = new SolidBrush(change ? Change : Play);
            using var shade = new SolidBrush(Shade);
            using var edge = new Pen(Edge, 1.6f) { LineJoin = LineJoin.Round };
            foreach (var box in boxes)
            {
                var bar = new RectangleF(box.X, box.Y, box.Width, box.Height);
                var radius = bar.Height / 2;
                // soft shadow, the bar, then a pointer up to the card centred on the bar
                using (var shadow = Rounded(new RectangleF(bar.X, bar.Y + 1.5f, bar.Width, bar.Height), radius)) { graphics.FillPath(shade, shadow); }
                using var path = Rounded(bar, radius);
                var cx = bar.X + bar.Width / 2;
                using var pointer = new GraphicsPath();
                pointer.AddPolygon([new PointF(cx - 6, bar.Y + 0.5f), new PointF(cx, bar.Y - 6), new PointF(cx + 6, bar.Y + 0.5f)]);
                graphics.FillPath(fill, path);
                graphics.FillPath(fill, pointer);
                graphics.DrawPath(edge, path);
            }
        }
        var position = viewport.Location;
        var size = viewport.Size;
        var origin = Point.Empty;
        var blend = new Blend { ConstantAlpha = 255, AlphaFormat = 1 };
        if (!UpdateLayeredWindow(Handle, IntPtr.Zero, ref position, ref size, _dc, ref origin, 0, ref blend, 2))
        { throw new InvalidOperationException("无法显示高亮图层。"); }
        if (!Visible)
        {
            ShowWindow(Handle, 4); // SW_SHOWNOACTIVATE
            Visible = true;
        }
    }

    /// <summary>Self-test only: alpha of the drawn layer at a point of the displayed game (0 = transparent).</summary>
    internal byte AlphaAt(Point point)
    {
        if (!Visible || _bits == IntPtr.Zero || point.X < 0 || point.Y < 0 || point.X >= _size.Width || point.Y >= _size.Height) { return 0; }
        return Marshal.ReadByte(_bits, (point.Y * _size.Width + point.X) * 4 + 3);
    }

    private static GraphicsPath Rounded(RectangleF box, float radius)
    {
        var path = new GraphicsPath();
        var d = Math.Min(radius * 2, Math.Min(box.Width, box.Height));
        path.AddArc(box.Left, box.Top, d, d, 180, 90);
        path.AddArc(box.Right - d, box.Top, d, d, 270, 90);
        path.AddArc(box.Right - d, box.Bottom - d, d, d, 0, 90);
        path.AddArc(box.Left, box.Bottom - d, d, d, 90, 90);
        path.CloseFigure();
        return path;
    }

    /// <summary>Above the other owned layers (the translation layer); never activates.</summary>
    internal void Raise()
    {
        if (Visible) { SetWindowPos(Handle, IntPtr.Zero, 0, 0, 0, 0, 0x0013); } // SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
    }

    internal void Hide()
    {
        Visible = false;
        if (Handle != IntPtr.Zero) { ShowWindow(Handle, 0); }
    }

    private void Surface(Size size)
    {
        if (_dc != IntPtr.Zero && size == _size) { return; }
        Release();
        _dc = CreateCompatibleDC(IntPtr.Zero);
        if (_dc == IntPtr.Zero) { throw new InvalidOperationException("无法创建高亮图层。"); }
        var info = new BitmapInfo { HeaderSize = 40, Width = size.Width, Height = -size.Height, Planes = 1, BitCount = 32 };
        _bitmap = CreateDIBSection(_dc, ref info, 0, out _bits, IntPtr.Zero, 0);
        if (_bitmap == IntPtr.Zero) { Release(); throw new InvalidOperationException("无法分配高亮图层。"); }
        _previous = SelectObject(_dc, _bitmap);
        if (_previous == IntPtr.Zero) { Release(); throw new InvalidOperationException("无法绘制高亮图层。"); }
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

    public void Dispose()
    {
        Hide();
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
    [DllImport("user32.dll")] private static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int width, int height, int flags);
    [DllImport("user32.dll")] private static extern bool UpdateLayeredWindow(IntPtr window, IntPtr screen, ref Point target, ref Size size,
        IntPtr source, ref Point origin, uint colorKey, ref Blend blend, uint flags);
}
