using System.Diagnostics;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Runtime.InteropServices;

namespace MaaShinyColors.BrowserHost;

/// <summary>
/// 翻译球: a draggable, non-activating button owned by the host window. A click asks for the current
/// game page's translation; dragging moves it anywhere inside the host window, game or docked panel. On the game it
/// keeps its relative spot there (a panel side switch or detach keeps it on the game); elsewhere it keeps its offset
/// from the window and is clamped into it. Drawn per frame on a layered window: あ→中 cards on a soft gradient disc,
/// with eased appear, hover lift, press, a spinner while reading, gold when the translation is up and a ripple on clicks.
/// </summary>
internal sealed class TranslationBallWindow : NativeWindow, IDisposable
{
    internal enum BallState { Idle, Reading, Shown, Unavailable, Persistent }

    // Logical px at 96 dpi: the disc, and the window around it (room for the shadow, lift and ripple). The window is
    // HintRoom taller than wide: the 下滑锁定 hint lives below the disc and is click-through (hit-testing is the disc only).
    private const int Disc = 46, Frame = 70, Margin = 16, HintRoom = 54;
    // Hold gesture. Press = peek, release = hide. The first DecideDistance px of movement pick the gesture:
    // mostly down (within MaxSwipeAngle of straight down) = lock swipe, anything else = move the ball (cancels the peek).
    // A lock swipe locks persistent translation once it reaches LockDistance px down; released earlier it only ends the peek.
    // A moved ball never locks. The hint fades in HintDelayMs after the press so a quick peek does not flash it.
    internal const int HintDelayMs = 150, DecideDistance = 8, LockDistance = 36;
    internal const double MaxSwipeAngle = 35;
    private const float RippleMs = 480, SpinMs = 900, PopMs = 360, SnapMs = 300;
    private readonly Func<Rectangle> _area, _game;
    private readonly Func<int> _dpi;
    private readonly System.Windows.Forms.Timer _timer = new() { Interval = 15 };
    private Ui.UiShellForm.ShellPalette _palette;
    private BallState _state;
    private bool _placed, _onGame, _hover, _down, _dragging, _windowShown, _decided, _swiping;
    private PointF _fraction;
    private Point _offset, _grab, _start;
    private Spring _appear = new(70), _lift = new(60), _press = new(35), _shown = new(90), _reading = new(80), _hint = new(55), _pull = new(35);
    private float _spin, _phase, _ripple = -1, _pop = -1, _snap = -1;
    private long _last, _downAt;
    private bool _peeking, _locked;
    private IntPtr _dc, _bitmap, _previous, _bits;
    private int _surface, _surfaceHeight;

    /// <summary>Pressed on the ball (not yet dragging): peek the translation.</summary>
    internal event Action? PressStarted;
    /// <summary>The peek ended: released, dragged away or capture lost. Raised after <see cref="Locked"/> too.</summary>
    internal event Action? PressEnded;
    /// <summary>Swiped down past <see cref="LockDistance"/> while holding: switch to persistent translation.</summary>
    internal event Action? Locked;
    /// <summary>A short press while persistent: cancel it.</summary>
    internal event Action? Clicked;
    internal bool Visible { get; private set; }
    /// <summary>The window (disc, room for its shadow, and the hint below), screen px.</summary>
    internal Rectangle Bounds { get; private set; }
    /// <summary>The disc at rest, screen px.</summary>
    internal Rectangle BallBounds
    {
        get
        {
            var disc = Scaled(Disc);
            var pad = (Bounds.Width - disc) / 2;
            return new Rectangle(Bounds.X + pad, Bounds.Y + pad, disc, disc);
        }
    }
    internal BallState State => _state;

    internal TranslationBallWindow(IntPtr owner, Func<Rectangle> area, Func<Rectangle> game, Func<int> dpi,
        Ui.UiShellForm.ShellPalette palette)
    {
        _area = area;
        _game = game;
        _dpi = dpi;
        _palette = palette;
        CreateHandle(new CreateParams
        {
            Parent = owner,
            Style = unchecked((int)0x80000000), // WS_POPUP
            ExStyle = 0x08080080, // WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW
        });
        _timer.Tick += (_, _) => Step();
    }

    private int Scaled(int logical) => Math.Max(logical / 2, logical * _dpi() / 96);

    internal void Show()
    {
        Visible = true;
        _appear.Target = 1;
        Relayout();
        Animate();
    }

    /// <summary>Shrinks and fades out, then hides.</summary>
    internal void Hide()
    {
        Visible = false;
        EndPeek();
        _down = _dragging = _hover = _swiping = false;
        _pull.Target = _pull.Value = 0;
        _lift.Target = _press.Target = 0;
        _appear.Target = 0;
        if (_windowShown) { Animate(); }
    }

    internal void SetState(BallState state)
    {
        if (_state == state) { return; }
        if (state == BallState.Shown) { _ripple = 0; }
        if (state == BallState.Persistent && !_locked) { _pop = 0; }
        _state = state;
        var lit = state is BallState.Shown or BallState.Persistent;
        _shown.Target = lit ? 1 : 0;
        _reading.Target = state == BallState.Reading ? 1 : 0;
        Animate();
    }

    internal void SetPalette(Ui.UiShellForm.ShellPalette palette)
    {
        _palette = palette;
        Render();
    }

    /// <summary>Keeps the ball above the translated layer (both are owned by the host window).</summary>
    internal void Raise()
    {
        if (_windowShown) { SetWindowPos(Handle, IntPtr.Zero, 0, 0, 0, 0, 0x0013); } // SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
    }

    /// <summary>The host window or its layout changed: put the ball back on its spot, inside the window.</summary>
    internal void Relayout()
    {
        if (!Visible || _dragging) { return; }
        var side = Scaled(Frame);
        var disc = Scaled(Disc);
        var area = _area();
        var game = _game();
        if (!_placed)
        {
            // First show: the right edge of the game, a little above the middle.
            _placed = _onGame = true;
            _fraction = new PointF(1 - (Scaled(Margin) + disc / 2f) / Math.Max(1, game.Width), 0.42f);
        }
        Point centre;
        Rectangle limit;
        if (_onGame && !game.IsEmpty)
        {
            centre = new Point((int)Math.Round(game.X + _fraction.X * game.Width), (int)Math.Round(game.Y + _fraction.Y * game.Height));
            limit = Rectangle.Intersect(game, area);
            if (limit.Width < disc || limit.Height < disc) { limit = area; }
        }
        else
        {
            centre = new Point(area.X + _offset.X, area.Y + _offset.Y);
            limit = area;
        }
        MoveTo(Clamp(centre, limit, disc), side);
    }

    // The disc (not its shadow room) stays inside the limit.
    private static Point Clamp(Point centre, Rectangle limit, int disc) => new(
        Math.Clamp(centre.X, limit.Left + disc / 2, Math.Max(limit.Left + disc / 2, limit.Right - (disc - disc / 2))),
        Math.Clamp(centre.Y, limit.Top + disc / 2, Math.Max(limit.Top + disc / 2, limit.Bottom - (disc - disc / 2))));

    private void MoveTo(Point centre, int side)
    {
        Bounds = new Rectangle(centre.X - side / 2, centre.Y - side / 2, side, side + Scaled(HintRoom));
        Render();
    }

    private Point Centre => new(Bounds.X + Bounds.Width / 2, Bounds.Y + Bounds.Width / 2);

    // Records where the ball was dropped: relative to the game when its centre is on the game, else to the window.
    private void Commit()
    {
        var game = _game();
        var area = _area();
        var centre = Centre;
        _onGame = !game.IsEmpty && game.Contains(centre);
        if (_onGame) { _fraction = new PointF((centre.X - game.X) / (float)game.Width, (centre.Y - game.Y) / (float)game.Height); }
        else { _offset = new Point(centre.X - area.X, centre.Y - area.Y); }
    }

    private void EndPeek()
    {
        if (!_peeking) { return; }
        _peeking = false;
        PressEnded?.Invoke();
    }

    private void Animate()
    {
        if (_timer.Enabled) { return; }
        _last = Stopwatch.GetTimestamp();
        _timer.Start();
        Step();
    }

    private void Step()
    {
        var now = Stopwatch.GetTimestamp();
        var ms = Math.Min(50f, (float)((now - _last) * 1000.0 / Stopwatch.Frequency));
        _last = now;
        var moving = _appear.Advance(ms) | _lift.Advance(ms) | _press.Advance(ms) | _shown.Advance(ms) | _reading.Advance(ms) | _hint.Advance(ms) | _pull.Advance(ms);
        if (_reading.Value > 0.001f)
        {
            _spin = (_spin + ms / SpinMs * 360) % 360;
            _phase = (_phase + ms / 1400f * MathF.Tau) % MathF.Tau;
            moving = true;
        }
        var waiting = _down && !_dragging && _peeking && !_locked;
        var heldMs = _down ? (float)Stopwatch.GetElapsedTime(_downAt).TotalMilliseconds : 0;
        // The hint shows while holding (after a short delay) and stays through the first part of the lock snap.
        _hint.Target = (waiting && heldMs >= HintDelayMs) || (_snap >= 0 && _snap < 0.6f) ? 1 : 0;
        if (waiting) { moving = true; }
        if (_snap >= 0)
        {
            _snap += ms / SnapMs;
            if (_snap >= 1) { _snap = -1; } else { moving = true; }
        }
        if (_pop >= 0)
        {
            _pop += ms / PopMs;
            if (_pop >= 1) { _pop = -1; } else { moving = true; }
        }
        if (_ripple >= 0)
        {
            _ripple += ms / RippleMs;
            if (_ripple >= 1) { _ripple = -1; } else { moving = true; }
        }
        if (!Visible && _appear.Value <= 0.01f)
        {
            _appear.Value = 0;
            _timer.Stop();
            _ripple = -1;
            if (_windowShown) { ShowWindow(Handle, 0); _windowShown = false; }
            return;
        }
        Render();
        if (!moving) { _timer.Stop(); }
    }

    private static float Ease(float t) => 1 - MathF.Pow(1 - Math.Clamp(t, 0, 1), 3);
    private static Color Mix(Color a, Color b, float t, int alpha = 255) => Color.FromArgb(alpha,
        (int)(a.R + (b.R - a.R) * t), (int)(a.G + (b.G - a.G) * t), (int)(a.B + (b.B - a.B) * t));
    private static int Alpha(float value) => Math.Clamp((int)Math.Round(value * 255), 0, 255);

    private void Render()
    {
        if ((!Visible && !_windowShown) || Bounds.IsEmpty || Handle == IntPtr.Zero) { return; }
        var side = Bounds.Width;
        var height = Bounds.Height;
        Surface(side, height);
        var k = side / (float)Frame;
        var appear = Ease(_appear.Value);
        // Settle after the lock: a quick swell that eases back.
        var pop = _pop >= 0 ? MathF.Sin(MathF.PI * Ease(_pop)) * 0.14f * (1 - _pop) : 0;
        // Ball follows the finger down toward the lock target; on lock it snaps there and settles back with a small bounce.
        var travel = 9f * k;
        var dy = _snap >= 0 ? travel * MathF.Exp(-5 * _snap) * MathF.Cos(10 * _snap) : travel * _pull.Value;
        var hint = Ease(_hint.Value) * appear;
        var progress = _snap >= 0 ? 1f : Math.Clamp(_pull.Value, 0f, 1f);
        var scale = (0.6f + 0.4f * appear) * (1 + 0.07f * _lift.Value - 0.08f * _press.Value + pop);
        var c = side / 2f;
        var r = Disc / 2f * k * scale;
        var shown = _shown.Value;
        var dark = _palette.Background.GetBrightness() < 0.5f;
        var accent = _palette.Warning;
        var ink = Mix(_palette.Text, dark ? Color.FromArgb(28, 27, 32) : Color.White, shown);
        var faint = Mix(_palette.Text2, ink, shown * 0.6f);
        if (_state == BallState.Unavailable) { ink = _palette.Text2; }
        using (var canvas = new Bitmap(side, height, side * 4, PixelFormat.Format32bppPArgb, _bits))
        using (var g = Graphics.FromImage(canvas))
        {
            g.Clear(Color.Transparent);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            if (hint > 0.01f) { DrawHint(g, c, k, hint, progress, _snap >= 0 ? Ease(_snap / 0.3f) : 0, accent, dark); }
            g.TranslateTransform(0, dy);
            // Soft shadow: stacked translucent discs, lower and wider while lifted.
            var drop = (1.6f + 2.2f * _lift.Value) * k;
            for (var i = 6; i >= 0; i--)
            {
                var spread = r + i * k * (1 + 0.4f * _lift.Value);
                using var shade = new SolidBrush(Color.FromArgb(Alpha((0.05f - i * 0.006f) * (1 + 0.6f * _lift.Value) * appear), 0, 0, 0));
                g.FillEllipse(shade, c - spread, c + drop - spread, spread * 2, spread * 2);
            }
            if (_ripple >= 0)
            {
                var grow = r * (1 + 0.42f * Ease(_ripple));
                using var wave = new Pen(Color.FromArgb(Alpha(0.6f * (1 - _ripple) * appear), accent), 2f * k);
                g.DrawEllipse(wave, c - grow, c - grow, grow * 2, grow * 2);
            }
            var body = new RectangleF(c - r, c - r, r * 2, r * 2);
            var top = Mix(Mix(_palette.Surface, _palette.Text, 0.10f), Mix(accent, Color.White, 0.22f), shown);
            var bottom = Mix(_palette.Surface, Mix(accent, Color.Black, 0.10f), shown);
            var opacity = (0.86f + 0.14f * Math.Max(shown, _lift.Value)) * appear;
            using (var fill = new LinearGradientBrush(body, Color.FromArgb(Alpha(opacity), top), Color.FromArgb(Alpha(opacity), bottom), 90f))
            { g.FillEllipse(fill, body); }
            using (var rim = new Pen(Color.FromArgb(Alpha(appear), Mix(_palette.Border, Mix(accent, Color.Black, 0.25f), shown)), k))
            { g.DrawEllipse(rim, body); }
            using (var gloss = new Pen(Color.FromArgb(Alpha(0.22f * appear), Color.White), 1.1f * k))
            { g.DrawArc(gloss, RectangleF.Inflate(body, -1.6f * k, -1.6f * k), 205, 130); }
            if (_reading.Value > 0.01f)
            {
                var sweep = 40 + 200 * (0.5f - 0.5f * MathF.Cos(_phase));
                using var arc = new Pen(Color.FromArgb(Alpha(_reading.Value * appear), accent), 2.4f * k)
                { StartCap = LineCap.Round, EndCap = LineCap.Round };
                g.DrawArc(arc, RectangleF.Inflate(body, -3.2f * k, -3.2f * k), _spin, sweep);
            }
            if (_state == BallState.Persistent)
            {
                using var ring = new Pen(Color.FromArgb(Alpha(0.9f * appear), Mix(accent, Color.Black, 0.2f)), 2.2f * k);
                g.DrawEllipse(ring, RectangleF.Inflate(body, -3f * k, -3f * k));
            }
            DrawIcon(g, c, k * scale, ink, faint, Mix(top, bottom, 0.6f), appear);
            if (_state == BallState.Persistent)
            {
                // Lock badge, bottom right.
                var bx = c + r * 0.62f;
                var by = c + r * 0.62f;
                var br = 6.2f * k;
                using var back = new SolidBrush(Color.FromArgb(Alpha(appear), Mix(accent, Color.Black, 0.35f)));
                using var edge = new Pen(Color.FromArgb(Alpha(appear), _palette.Surface), 1.4f * k);
                g.FillEllipse(back, bx - br, by - br, br * 2, br * 2);
                g.DrawEllipse(edge, bx - br, by - br, br * 2, br * 2);
                using var stroke = new Pen(Color.FromArgb(Alpha(appear), Color.White), 1.3f * k);
                g.DrawArc(stroke, bx - 2.1f * k, by - 4.1f * k, 4.2f * k, 4.6f * k, 180, 180);
                using var bodyBrush = new SolidBrush(Color.FromArgb(Alpha(appear), Color.White));
                g.FillRectangle(bodyBrush, bx - 2.9f * k, by - 1.6f * k, 5.8f * k, 4.4f * k);
            }
            if (_state == BallState.Unavailable)
            {
                var dot = 4.5f * k;
                using var ring = new SolidBrush(Color.FromArgb(Alpha(appear), _palette.Surface));
                using var warn = new SolidBrush(Color.FromArgb(Alpha(appear), _palette.Warning));
                g.FillEllipse(ring, c + r * 0.6f - dot - k, c - r * 0.6f - dot - k, (dot + k) * 2, (dot + k) * 2);
                g.FillEllipse(warn, c + r * 0.6f - dot, c - r * 0.6f - dot, dot * 2, dot * 2);
            }
        }
        var position = Bounds.Location;
        var size = Bounds.Size;
        var origin = Point.Empty;
        var blend = new Blend { ConstantAlpha = 255, AlphaFormat = 1 };
        UpdateLayeredWindow(Handle, IntPtr.Zero, ref position, ref size, _dc, ref origin, 0, ref blend, 2);
        if (!_windowShown)
        {
            ShowWindow(Handle, 4); // SW_SHOWNOACTIVATE
            _windowShown = true;
        }
    }

    // 下滑锁定: one control under the ball. A slim track the ball is pulled along, filled with the accent as the swipe nears
    // the threshold, a lock in a round knob at its end (the shackle closes and the knob fills at the snap, with a small pulse),
    // and a short caption plate below. c is the window's horizontal centre (also the disc centre's y). Not part of hit-testing.
    private void DrawHint(Graphics g, float c, float k, float alpha, float progress, float closed, Color accent, bool dark)
    {
        var trackW = 14 * k;
        var top = 64 * k;
        var knobY = 93 * k;
        var left = MathF.Round(c - trackW / 2);
        var tw = MathF.Round(trackW);
        var topY = MathF.Round(top);
        var track = new RectangleF(left, topY, tw, MathF.Round(knobY + 6 * k) - topY);
        var lit = Math.Max(progress, closed);
        var onAccent = dark ? Color.FromArgb(28, 27, 32) : Color.White;
        using (var path = Rounded(track, tw / 2))
        {
            using var fill = new SolidBrush(Color.FromArgb(Alpha(alpha * 0.9f), Mix(_palette.Surface, _palette.Text, 0.12f)));
            using var edge = new Pen(Color.FromArgb(Alpha(alpha * 0.9f), Mix(Mix(_palette.Border, _palette.Text2, 0.45f), accent, lit * 0.6f)), Math.Max(1f, MathF.Round(k)));
            g.FillPath(fill, path);
            g.DrawPath(edge, RoundedPath(RectangleF.Inflate(track, -0.5f, -0.5f), tw / 2 - 0.5f));
        }
        // The accent fills the track from the top down to the swipe depth.
        var inner = RectangleF.Inflate(track, -2 * k, -2 * k);
        var tip = Math.Max(0, (knobY - inner.Y) * progress);
        if (tip > 2 * k)
        {
            var bar = new RectangleF(inner.X, inner.Y, inner.Width, tip);
            using var path = Rounded(bar, Math.Min(bar.Width, bar.Height) / 2);
            using var brush = new LinearGradientBrush(new RectangleF(bar.X, bar.Y - 1, bar.Width, bar.Height + 2),
                Color.FromArgb(Alpha(alpha), Mix(accent, Color.White, 0.25f)), Color.FromArgb(Alpha(alpha), accent), 90f);
            g.FillPath(brush, path);
        }
        else if (progress < 0.25f)
        {
            // Idle cue: a soft dot drifts down the track.
            var t = Environment.TickCount % 1300 / 1300f;
            var y = inner.Y + 3 * k + t * (knobY - inner.Y - 14 * k);
            var fade = MathF.Sin(MathF.PI * t) * (1 - progress * 4);
            using var dot = new SolidBrush(Color.FromArgb(Alpha(alpha * fade * 0.6f), _palette.Text2));
            g.FillEllipse(dot, c - 1.8f * k, y - 1.8f * k, 3.6f * k, 3.6f * k);
        }
        // Knob with the lock.
        var pulse = _snap >= 0 ? 1 + 0.16f * MathF.Sin(MathF.PI * Math.Clamp(_snap / 0.5f, 0, 1)) : 1;
        var kr = 9.5f * k * pulse;
        var knob = new RectangleF(c - kr, knobY - kr, kr * 2, kr * 2);
        using (var back = new SolidBrush(Color.FromArgb(Alpha(alpha), Mix(Mix(_palette.Surface, _palette.Text, 0.12f), accent, closed))))
        using (var edge = new Pen(Color.FromArgb(Alpha(alpha), Mix(Mix(_palette.Border, _palette.Text2, 0.45f), accent, Math.Max(closed, progress * progress))), Math.Max(1f, MathF.Round(k))))
        {
            g.FillEllipse(back, knob);
            g.DrawEllipse(edge, RectangleF.Inflate(knob, -0.5f, -0.5f));
        }
        var ink = Mix(Mix(_palette.Text2, _palette.Text, progress), onAccent, closed);
        var sw = Math.Max(1f, MathF.Round(1.6f * k));
        float S(float v) => sw % 2 == 0 ? MathF.Round(v) : MathF.Floor(v) + 0.5f;
        var lx = S(c);
        var by = MathF.Round(knobY - 0.5f * k * pulse);
        var bw = MathF.Round(8 * k); var bh = MathF.Round(5.6f * k);
        var lift = MathF.Round(2.4f * k * (1 - Ease(closed)));
        var leg = S(2.6f * k);
        var arcR = leg;
        var sy = by - MathF.Round(3.2f * k);
        using (var stroke = new Pen(Color.FromArgb(Alpha(alpha), ink), sw) { StartCap = LineCap.Flat, EndCap = LineCap.Flat })
        using (var body = new SolidBrush(Color.FromArgb(Alpha(alpha), ink)))
        using (var shackle = new GraphicsPath())
        {
            var yTop = sy - lift;
            shackle.AddLine(lx - arcR, by, lx - arcR, yTop);
            shackle.AddArc(lx - arcR, yTop - arcR, arcR * 2, arcR * 2, 180, 180);
            shackle.AddLine(lx + arcR, yTop, lx + arcR, by);
            g.DrawPath(stroke, shackle);
            using var bodyPath = Rounded(new RectangleF(MathF.Round(lx - bw / 2 + (sw % 2 == 0 ? 0 : 0.5f)), by, bw, bh), 1.4f * k);
            g.FillPath(body, bodyPath);
        }
        // Caption plate, centred under the knob.
        var cw = 56 * k;
        var ch = 15 * k;
        var plate = new RectangleF(MathF.Round(c - cw / 2), MathF.Round(114 * k - ch / 2), MathF.Round(cw), MathF.Round(ch));
        using (var path = Rounded(plate, plate.Height / 2))
        using (var fill = new SolidBrush(Color.FromArgb(Alpha(alpha * 0.92f), Mix(_palette.Surface, _palette.Text, 0.05f))))
        { g.FillPath(fill, path); }
        using var font = new Font("Microsoft YaHei UI", 10.5f * k, FontStyle.Regular, GraphicsUnit.Pixel);
        using var text = new SolidBrush(Color.FromArgb(Alpha(alpha), Mix(_palette.Text2, _palette.Text, 0.55f + lit * 0.45f)));
        using var centred = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center, FormatFlags = StringFormatFlags.NoWrap };
        g.DrawString("下滑锁定", font, text, plate, centred);
    }

    private static GraphicsPath RoundedPath(RectangleF box, float radius) => Rounded(box, Math.Max(0.5f, radius));

    // あ (the game's text, outlined card behind) to 中 (the translation, solid card in front).
    private static void DrawIcon(Graphics g, float c, float k, Color ink, Color faint, Color body, float appear)
    {
        var card = 15f * k;
        var radius = 3.6f * k;
        var back = new RectangleF(c - 12.5f * k, c - 12.5f * k, card, card);
        var front = new RectangleF(c - 3f * k, c - 2.5f * k, card, card);
        using var small = new Font("Microsoft YaHei UI", 8.2f * k, FontStyle.Bold, GraphicsUnit.Pixel);
        using var large = new Font("Microsoft YaHei UI", 9.8f * k, FontStyle.Bold, GraphicsUnit.Pixel);
        using var centred = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center };
        using (var path = Rounded(back, radius))
        using (var outline = new Pen(Color.FromArgb(Alpha(appear), faint), 1.3f * k))
        { g.DrawPath(outline, path); }
        // あ sits in the part of the back card that the front card leaves visible.
        using (var text = new SolidBrush(Color.FromArgb(Alpha(appear), faint)))
        { g.DrawString("あ", small, text, new RectangleF(back.X, back.Y + 0.2f * k, 9.6f * k, 9.6f * k), centred); }
        using (var path = Rounded(front, radius))
        {
            using (var gap = new Pen(Color.FromArgb(Alpha(appear), body), 2.6f * k)) { g.DrawPath(gap, path); }
            using (var solid = new SolidBrush(Color.FromArgb(Alpha(appear), ink))) { g.FillPath(solid, path); }
        }
        using (var knockout = new SolidBrush(Color.FromArgb(Alpha(appear), body)))
        { g.DrawString("中", large, knockout, new RectangleF(front.X, front.Y + 0.5f * k, front.Width, front.Height), centred); }
    }

    private static GraphicsPath Rounded(RectangleF box, float radius)
    {
        var path = new GraphicsPath();
        var d = radius * 2;
        path.AddArc(box.X, box.Y, d, d, 180, 90);
        path.AddArc(box.Right - d, box.Y, d, d, 270, 90);
        path.AddArc(box.Right - d, box.Bottom - d, d, d, 0, 90);
        path.AddArc(box.X, box.Bottom - d, d, d, 90, 90);
        path.CloseFigure();
        return path;
    }

    /// <summary>The last drawn frame (premultiplied BGRA), for the self-test's preview strip.</summary>
    internal Bitmap? Snapshot()
    {
        if (_bits == IntPtr.Zero) { return null; }
        using var view = new Bitmap(_surface, _surfaceHeight, _surface * 4, PixelFormat.Format32bppPArgb, _bits);
        return new Bitmap(view);
    }

    private void Surface(int side, int height)
    {
        if (_dc != IntPtr.Zero && side == _surface && height == _surfaceHeight) { return; }
        ReleaseSurface();
        _dc = CreateCompatibleDC(IntPtr.Zero);
        var info = new BitmapInfo { HeaderSize = 40, Width = side, Height = -height, Planes = 1, BitCount = 32 };
        _bitmap = CreateDIBSection(_dc, ref info, 0, out _bits, IntPtr.Zero, 0);
        if (_dc == IntPtr.Zero || _bitmap == IntPtr.Zero) { ReleaseSurface(); throw new InvalidOperationException("无法绘制翻译球。"); }
        _previous = SelectObject(_dc, _bitmap);
        _surface = side;
        _surfaceHeight = height;
    }

    private void ReleaseSurface()
    {
        if (_previous != IntPtr.Zero) { SelectObject(_dc, _previous); }
        if (_bitmap != IntPtr.Zero) { DeleteObject(_bitmap); }
        if (_dc != IntPtr.Zero) { DeleteDC(_dc); }
        _dc = _bitmap = _previous = _bits = IntPtr.Zero;
        _surface = _surfaceHeight = 0;
    }

    private Point ScreenPoint(IntPtr lParam)
    {
        var value = unchecked((int)(long)lParam);
        return new Point(Bounds.X + (short)(value & 0xFFFF), Bounds.Y + (short)((value >> 16) & 0xFFFF));
    }

    protected override void WndProc(ref Message m)
    {
        switch (m.Msg)
        {
            case 0x0021: // WM_MOUSEACTIVATE: never take focus from the game or the panel.
                m.Result = 3; // MA_NOACTIVATE
                return;
            case 0x0084: // WM_NCHITTEST: only the disc takes the mouse; the hint and shadow room pass it on.
                {
                    var value = unchecked((int)(long)m.LParam);
                    var centre = Centre;
                    var dx = (short)(value & 0xFFFF) - centre.X;
                    var dyHit = (short)((value >> 16) & 0xFFFF) - centre.Y;
                    var reach = Scaled(Disc) / 2 + Scaled(3);
                    m.Result = (long)dx * dx + (long)dyHit * dyHit <= (long)reach * reach ? 1 : -1; // HTCLIENT : HTTRANSPARENT
                    return;
                }
            case 0x0020: // WM_SETCURSOR
                SetCursor(LoadCursor(IntPtr.Zero, _dragging ? 32646 : 32649)); // IDC_SIZEALL : IDC_HAND
                m.Result = 1;
                return;
            case 0x0201: // WM_LBUTTONDOWN
                if (!Visible) { return; }
                _down = true;
                _dragging = false;
                _locked = _decided = _swiping = false;
                _snap = -1;
                _peeking = false;
                _downAt = Stopwatch.GetTimestamp();
                if (_state != BallState.Persistent) { _peeking = true; PressStarted?.Invoke(); }
                _grab = ScreenPoint(m.LParam);
                _start = Centre;
                _press.Target = 1;
                SetCapture(Handle);
                Animate();
                return;
            case 0x0200: // WM_MOUSEMOVE
                if (!_hover && Visible)
                {
                    _hover = true;
                    _lift.Target = 1;
                    var track = new TrackMouse { Size = Marshal.SizeOf<TrackMouse>(), Flags = 2, Window = Handle }; // TME_LEAVE
                    TrackMouseEvent(ref track);
                    Animate();
                }
                if (_down)
                {
                    var point = ScreenPoint(m.LParam);
                    int dx = point.X - _grab.X, dy = point.Y - _grab.Y;
                    if (!_decided && Math.Sqrt((double)dx * dx + (double)dy * dy) >= Scaled(DecideDistance))
                    {
                        _decided = true;
                        // Lock swipe only while peeking and within MaxSwipeAngle of straight down; everything else moves the ball.
                        _swiping = _peeking && !_locked && dy > 0 && Math.Abs(dx) <= dy * Math.Tan(MaxSwipeAngle * Math.PI / 180);
                        if (!_swiping)
                        {
                            _dragging = true;
                            EndPeek();
                            _press.Target = 0;
                        }
                        Animate();
                    }
                    if (_swiping && !_locked)
                    {
                        _pull.Target = Math.Clamp(dy / (float)Scaled(LockDistance), 0f, 1f);
                        if (dy >= Scaled(LockDistance))
                        {
                            _locked = true;
                            _snap = 0;
                            _ripple = 0;
                            _pull.Target = _pull.Value = 0;
                            Locked?.Invoke();
                        }
                        Animate();
                    }
                    if (_dragging) { MoveTo(Clamp(new Point(_start.X + dx, _start.Y + dy), _area(), Scaled(Disc)), Bounds.Width); }
                }
                return;
            case 0x02A3: // WM_MOUSELEAVE
                _hover = false;
                if (!_dragging) { _lift.Target = 0; }
                Animate();
                return;
            case 0x0202: // WM_LBUTTONUP
                if (!_down) { return; }
                var dragged = _dragging;
                var wasLocked = _locked;
                var persistentTap = _state == BallState.Persistent && !_peeking;
                EndPeek();
                _down = _dragging = _swiping = false;
                _pull.Target = 0;
                _press.Target = 0;
                _lift.Target = _hover ? 1 : 0;
                ReleaseCapture();
                if (dragged) { Commit(); }
                else if (persistentTap && !wasLocked)
                {
                    _ripple = 0;
                    Clicked?.Invoke();
                }
                Animate();
                return;
            case 0x0215: // WM_CAPTURECHANGED: capture taken away mid-drag; keep the ball where it is.
                if (_dragging) { Commit(); }
                EndPeek();
                _down = _dragging = _swiping = false;
                _pull.Target = 0;
                _press.Target = 0;
                break;
        }
        base.WndProc(ref m);
    }

    public void Dispose()
    {
        _timer.Dispose();
        ReleaseSurface();
        if (Handle != IntPtr.Zero) { DestroyHandle(); }
    }

    /// <summary>An eased value moving toward its target with time constant <c>tau</c> (ms).</summary>
    private struct Spring(float tau)
    {
        internal float Value;
        internal float Target;

        internal bool Advance(float ms)
        {
            if (Value == Target) { return false; }
            Value += (Target - Value) * (1 - MathF.Exp(-ms / tau));
            if (Math.Abs(Target - Value) < 0.004f) { Value = Target; }
            return true;
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Blend
    {
        public byte BlendOp, BlendFlags, ConstantAlpha, AlphaFormat;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct TrackMouse
    {
        public int Size, Flags;
        public IntPtr Window;
        public int HoverTime;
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

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool UpdateLayeredWindow(IntPtr window, IntPtr destination, ref Point position, ref Size size,
        IntPtr source, ref Point origin, int key, ref Blend blend, int flags);
    [DllImport("user32.dll")] private static extern bool ShowWindow(IntPtr window, int command);
    [DllImport("user32.dll")] private static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int width, int height, int flags);
    [DllImport("user32.dll")] private static extern IntPtr SetCapture(IntPtr window);
    [DllImport("user32.dll")] private static extern bool ReleaseCapture();
    [DllImport("user32.dll")] private static extern bool TrackMouseEvent(ref TrackMouse track);
    [DllImport("user32.dll")] private static extern IntPtr SetCursor(IntPtr cursor);
    [DllImport("user32.dll")] private static extern IntPtr LoadCursor(IntPtr instance, int name);
    [DllImport("gdi32.dll")] private static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] private static extern IntPtr CreateDIBSection(IntPtr dc, ref BitmapInfo info, uint usage, out IntPtr bits, IntPtr section, uint offset);
    [DllImport("gdi32.dll")] private static extern IntPtr SelectObject(IntPtr dc, IntPtr value);
    [DllImport("gdi32.dll")] private static extern bool DeleteObject(IntPtr value);
    [DllImport("gdi32.dll")] private static extern bool DeleteDC(IntPtr dc);
}
