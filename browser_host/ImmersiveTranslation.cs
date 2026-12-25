using System.Buffers.Binary;
using System.Diagnostics;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;

namespace MaaShinyColors.BrowserHost;

/// <summary>A translated label: its painted PNG and the original pixels it was read from.</summary>
internal sealed class TranslationPatch(Rectangle bounds, byte[] png, string text = "") : IDisposable
{
    private Bitmap? _image;
    internal Rectangle Bounds { get; } = bounds;
    internal byte[] Png { get; } = png;
    internal string Text { get; } = text;
    // Numbers (counts, timers) must match their source pixels strictly; labels may tolerate a glow.
    internal bool Numeric { get; } = text.Any(char.IsDigit);
    internal byte[] Source { get; private set; } = [];

    internal void Bind(TranslationFrame frame)
    {
        Source = new byte[Bounds.Width * Bounds.Height * 4];
        for (int y = 0; y < Bounds.Height; y++)
        {
            Buffer.BlockCopy(frame.Pixels, ((Bounds.Y + y) * 1280 + Bounds.X) * 4, Source, y * Bounds.Width * 4, Bounds.Width * 4);
        }
    }

    internal Bitmap Image
    {
        get
        {
            if (_image is null)
            {
                using var stream = new MemoryStream(Png);
                using var decoded = System.Drawing.Image.FromStream(stream);
                _image = new Bitmap(decoded);
            }
            return _image;
        }
    }

    internal bool SameLabel(TranslationPatch other) =>
        Text.Length != 0 && Text == other.Text && Math.Abs(Bounds.Left - other.Bounds.Left) <= 4 &&
        Math.Abs(Bounds.Top - other.Bounds.Top) <= 4 && Math.Abs(Bounds.Right - other.Bounds.Right) <= 4 &&
        Math.Abs(Bounds.Bottom - other.Bounds.Bottom) <= 4;

    public void Dispose()
    {
        _image?.Dispose();
        _image = null;
    }
}

internal sealed record TranslationFrame(byte[] Png, byte[] Pixels)
{
    internal static TranslationFrame Read(byte[] png)
    {
        using var stream = new MemoryStream(png);
        using var image = Image.FromStream(stream);
        if (image.Size != HostGuard.Canvas) { throw new InvalidDataException("译文画布尺寸异常。"); }
        using var bitmap = new Bitmap(1280, 720, PixelFormat.Format32bppArgb);
        using (var graphics = Graphics.FromImage(bitmap)) { graphics.DrawImageUnscaled(image, 0, 0); }
        var data = bitmap.LockBits(new Rectangle(Point.Empty, bitmap.Size), ImageLockMode.ReadOnly, bitmap.PixelFormat);
        try
        {
            var pixels = new byte[1280 * 720 * 4];
            Marshal.Copy(data.Scan0, pixels, 0, pixels.Length);
            return new TranslationFrame(png, pixels);
        }
        finally { bitmap.UnlockBits(data); }
    }

    /// <summary>Grid points (every 16 px, 3600 in all) whose colour differs visibly.</summary>
    internal int ChangedPoints(TranslationFrame other)
    {
        if (ReferenceEquals(this, other)) { return 0; }
        int changed = 0;
        for (int y = 8; y < 720; y += 16)
        for (int x = 8; x < 1280; x += 16)
        {
            int i = (y * 1280 + x) * 4;
            if (Math.Abs(Pixels[i] - other.Pixels[i]) + Math.Abs(Pixels[i + 1] - other.Pixels[i + 1]) +
                Math.Abs(Pixels[i + 2] - other.Pixels[i + 2]) > 48) { changed++; }
        }
        return changed;
    }

    /// <summary>Share of the 8 px grid points inside <paramref name="area"/> whose colour differs visibly.</summary>
    internal double ChangedShare(TranslationFrame other, Rectangle area)
    {
        if (ReferenceEquals(this, other)) { return 0; }
        int changed = 0, total = 0;
        for (int y = area.Top; y < area.Bottom; y += 8)
        for (int x = area.Left; x < area.Right; x += 8)
        {
            int i = (y * 1280 + x) * 4;
            total++;
            if (Math.Abs(Pixels[i] - other.Pixels[i]) + Math.Abs(Pixels[i + 1] - other.Pixels[i + 1]) +
                Math.Abs(Pixels[i + 2] - other.Pixels[i + 2]) > 72) { changed++; }
        }
        return total == 0 ? 0 : (double)changed / total;
    }

    /// <summary>A page change or modal fade still in progress changes distant parts of the canvas.</summary>
    internal bool Moving(TranslationFrame other)
    {
        if (ReferenceEquals(this, other)) { return false; }
        var bands = 0;
        for (var y = 15; y < 720; y += 30)
        {
            var changed = 0;
            for (var x = 16; x < 1280; x += 32)
            {
                var i = (y * 1280 + x) * 4;
                if (Math.Abs(Pixels[i] - other.Pixels[i]) + Math.Abs(Pixels[i + 1] - other.Pixels[i + 1]) +
                    Math.Abs(Pixels[i + 2] - other.Pixels[i + 2]) > 72) { changed++; }
            }
            if (changed >= 13 && ++bands >= 9) { return true; }
        }
        return false;
    }

    /// <summary>The label is still on screen here: same pixels, or the same strokes under a moving highlight.</summary>
    internal bool Matches(TranslationPatch patch)
    {
        var area = patch.Bounds;
        var source = patch.Source;
        if (source.Length != area.Width * area.Height * 4) { return false; }
        int start = (area.Y * 1280 + area.X) * 4;
        var remaining = Math.Clamp(area.Width * area.Height / 100, 3, 16);
        for (int y = 0; y < area.Height; y++)
        {
            int a = y * area.Width * 4, b = start + y * 1280 * 4;
            if (source.AsSpan(a, area.Width * 4).SequenceEqual(Pixels.AsSpan(b, area.Width * 4))) { continue; }
            for (int x = 0; x < area.Width * 4; x += 4)
            {
                if ((Math.Abs(source[a + x] - Pixels[b + x]) > 20 || Math.Abs(source[a + x + 1] - Pixels[b + x + 1]) > 20 ||
                     Math.Abs(source[a + x + 2] - Pixels[b + x + 2]) > 20) && --remaining < 0)
                {
                    return !patch.Numeric && SameStrokes(source, area.Width, start, area.Size);
                }
            }
        }
        return true;
    }

    // A glow changes colours, but the strokes keep their signed contrast against nearby pixels. A dimmed (modal)
    // background moves the mean brightness too far and fails, so a bright patch never sits on a darkened page.
    private bool SameStrokes(byte[] source, int width, int start, Size size)
    {
        static int Gray(byte[] data, int i) => (data[i] + 2 * data[i + 1] + data[i + 2]) >> 2;
        int edges = 0, lost = 0, delta = 0;
        for (int y = 1; y < size.Height - 1; y += 2)
        {
            int a = y * width * 4, b = start + y * 1280 * 4;
            for (int x = 1; x < size.Width - 1; x++, a += 4, b += 4)
            {
                int i = a + 4, j = b + 4;
                int dx = Gray(source, i + 4) - Gray(source, i - 4);
                int dy = Gray(source, i + width * 4) - Gray(source, i - width * 4);
                bool horizontal = Math.Abs(dx) >= Math.Abs(dy);
                int original = horizontal ? dx : dy;
                if (Math.Abs(original) < 48) { continue; }
                int offset = horizontal ? 4 : 1280 * 4;
                int observed = Gray(Pixels, j + offset) - Gray(Pixels, j - offset);
                edges++;
                delta += Math.Abs(Gray(source, i) - Gray(Pixels, j));
                if (Math.Abs(original - observed) > Math.Max(26, Math.Abs(original) / 3)) { lost++; }
            }
        }
        return edges >= 18 && lost * 12 <= edges && delta <= edges * 28;
    }
}

/// <summary>
/// Game text translation. The 翻译球 click (<see cref="Pin"/>) lays the translated labels over the game
/// until the page changes broadly; holding 译 in the header (<see cref="Press"/>) shows them while held. While enabled
/// (the ball is shown) the current frame is read in the background, so both appear at once on a page already read.
/// Samples every 250 ms drop labels whose pixels changed and read new text once the screen settles; the game stays
/// visible and live under the click-through layer. Checks use fast <paramref name="sample"/> frames (PrintWindow);
/// text is read from a CapturePreview PNG (<paramref name="capturePng"/>). Never sends game input.
/// <paramref name="read"/> replaces the worker process (PNG in, one JSON line out) in the self-test.
/// </summary>
internal sealed class ImmersiveTranslation(
    IntPtr owner, Func<Rectangle?> viewport, Func<Task<TranslationFrame?>> sample, Func<Task<byte[]?>> capturePng,
    Action<string?> setStatus, Func<byte[], CancellationToken, Task<string?>>? read = null) : IDisposable
{
    // Sampling: 250 ms in the background, 100 ms while the layer is wanted, 40 ms for a moment after a game click.
    // A press trusts the last background frame for this long, unless the user clicked the game since.
    internal const int SampleInterval = 250, ShownInterval = 100, InputInterval = 40, InputMs = 1500, TapMs = 250, FreshMs = 1000;
    // Text that changed (a new dialog line, another popup) moves well over 24 of the 3600 grid points.
    internal const int ChangedText = 24;
    // A reading that found the same labels waits this long before reading an animated screen again; each further
    // unchanged reading doubles the wait in the background (up to 12 s), so an animated page is not read nonstop.
    private const int QuietMs = 1500, QuietMaxMs = 12000;
    private int _quietMs = QuietMs;
    private readonly System.Windows.Forms.Timer _timer = new() { Interval = SampleInterval };
    private Process? _worker;
    private TranslationOverlayWindow? _overlay;
    private TranslationFrame? _previous, _analyzed;
    private TranslationPatch[] _patches = [], _visible = [];
    private Rectangle _shownBounds;
    private bool _capturing, _analyzing, _disposed, _pressed;
    private long _generation, _retryAfter, _quietUntil, _previousAt, _pressAt, _inputAt;
    private double _captureMs, _readMs, _firstShowMs = -1;
    private string? _status;
    internal bool Enabled { get; private set; }
    internal bool Showing { get; private set; }
    /// <summary>The 翻译球 asked for this page; ends on a broad change, navigation or a second click.</summary>
    internal bool Pinned { get; private set; }
    /// <summary>The pinned page has been read and its labels are on screen.</summary>
    internal bool PinShown { get; private set; }
    /// <summary>常驻翻译 (2026-12-18, the 翻译球 held past its threshold): keeps translating every page, through broad
    /// page changes, until <see cref="Cancel"/>.</summary>
    internal bool Persistent { get; private set; }
    internal string? Status => _status;
    internal int VisiblePatchCount => Showing ? _visible.Length : 0;
    internal int PatchCount => _patches.Length;
    /// <summary>Pinned, PinShown or Status changed.</summary>
    internal event Action? StateChanged;
    private void NotifyState() => Ui.UiHostErrorLog.Raise(Ui.UiPaths.RepoRoot(), "translation.state", StateChanged);
    /// <summary>The layer was drawn (it may now cover the 翻译球).</summary>
    internal event Action? Drawn;
    private bool Wanted => _pressed || Pinned;

    internal void Start(bool enabled)
    {
        _timer.Tick += Tick;
        SetEnabled(enabled);
    }

    internal void SetEnabled(bool enabled)
    {
        Enabled = enabled;
        _retryAfter = 0;
        Report(null);
        if (enabled)
        {
            StartWorker();
            _timer.Start();
            Tick(null, EventArgs.Empty);
        }
        else
        {
            Unpin();
            if (!_pressed) { StopSampling(); }
        }
    }

    // Without samples the last frame soon stops describing the screen.
    private void StopSampling()
    {
        _timer.Stop();
        _previousAt = 0;
    }

    /// <summary>Navigation, a login window or a hidden host: the frames before it no longer describe the page.</summary>
    internal void Invalidate()
    {
        _generation++;
        _previous = _analyzed = null;
        Replace([]);
        _quietUntil = 0;
        Hide(fade: false);
        if (Persistent) { PinShown = false; NotifyState(); } else { Unpin(); }
    }

    /// <summary>The host or the game display moved or was resized: redraw the layer at the new place.</summary>
    internal void Reposition()
    {
        if (Showing && _previous is not null) { Present(_previous); }
    }

    /// <summary>The user clicked the game: the last background frame may no longer be on screen, and the page may change.</summary>
    internal void InputSeen()
    {
        _previousAt = 0;
        _inputAt = Stopwatch.GetTimestamp();
        if (Wanted) { Pace(); }
    }

    // Samples faster while the layer is wanted, fastest right after a game click, when a page change is likely.
    private void Pace()
    {
        var interval = !Wanted ? SampleInterval
            : _inputAt != 0 && Stopwatch.GetElapsedTime(_inputAt).TotalMilliseconds < InputMs ? InputInterval : ShownInterval;
        if (_timer.Interval != interval) { _timer.Interval = interval; }
    }

    private bool Fresh => _previous is not null && _previousAt != 0 &&
        Stopwatch.GetElapsedTime(_previousAt).TotalMilliseconds <= FreshMs;

    /// <summary>翻译球 click: translate this page until it changes broadly; a second click closes it.</summary>
    internal void Pin()
    {
        if (_disposed) { return; }
        if (Pinned) { Unpin(); return; }
        if (viewport() is null) { return; }
        Pinned = true;
        PinShown = false;
        _pressAt = Stopwatch.GetTimestamp();
        _firstShowMs = -1;
        NotifyState();
        StartWorker();
        _timer.Start();
        if (Fresh) { Present(_previous!); }
        Tick(null, EventArgs.Empty);
    }

    /// <summary>The ball held past its threshold: keep translating (reading every new page) until <see cref="Cancel"/>.</summary>
    internal void Persist()
    {
        if (_disposed || Persistent) { return; }
        if (!Pinned) { Pin(); }
        if (!Pinned) { return; }
        Persistent = true;
        NotifyState();
    }

    /// <summary>A click on the ball while persistent: back to idle, the layer goes.</summary>
    internal void Cancel() => Unpin();

    private void Unpin()
    {
        if (!Pinned) { return; }
        Pinned = PinShown = Persistent = false;
        if (!_pressed) { Hide(); }
        if (!Enabled && !_pressed) { StopSampling(); }
        NotifyState();
    }

    /// <summary>Left button down on 译: lay the labels over the game at once when the last frame is fresh.</summary>
    internal void Press()
    {
        if (_disposed) { return; }
        _pressed = true;
        _pressAt = Stopwatch.GetTimestamp();
        _firstShowMs = -1;
        StartWorker();
        _timer.Start();
        if (Fresh) { Present(_previous!); }
        Tick(null, EventArgs.Empty);
    }

    /// <summary>Button released: true for a short click (the host toggles the 翻译球); a hold only ends its view.</summary>
    internal bool Release(bool click)
    {
        if (!_pressed) { return false; }
        var tap = click && Stopwatch.GetElapsedTime(_pressAt).TotalMilliseconds < TapMs;
        _pressed = false;
        if (!Pinned) { Hide(); }
        if (!Enabled && !Pinned) { StopSampling(); }
        return tap;
    }

    private void StartWorker()
    {
        if (read is not null) { return; }
        try { Worker(); }
        catch (Exception error) when (error is IOException or InvalidOperationException or ExternalException or
            System.ComponentModel.Win32Exception)
        { DelayRetry("翻译组件暂不可用"); }
    }

    private void Hide(bool fade = true)
    {
        Showing = false;
        _visible = [];
        if (fade) { _overlay?.FadeOut(); } else { _overlay?.Hide(); }
    }

    private async void Tick(object? sender, EventArgs args)
    {
        Pace();
        if (_disposed || (!Enabled && !Wanted) || _capturing) { return; }
        if (viewport() is null) { _previous = null; Hide(); if (!Persistent) { Unpin(); } return; }
        var previous = _previous;
        if (await Capture() is not { } frame || (!Enabled && !Wanted)) { return; }
        // A page change or a modal over the pinned page: the ball's translation ends instead of chasing the new page.
        if (PinShown && !Persistent && (previous?.Moving(frame) == true || _analyzed?.Moving(frame) == true)) { Unpin(); }
        Observe(frame);
        if (Wanted) { Present(frame); }
    }

    private async Task<TranslationFrame?> Capture()
    {
        var generation = _generation;
        _capturing = true;
        var started = Stopwatch.GetTimestamp();
        try
        {
            var frame = await sample();
            if (_disposed || generation != _generation || frame is null || viewport() is null) { return null; }
            _captureMs = Average(_captureMs, Stopwatch.GetElapsedTime(started).TotalMilliseconds);
            return _previous is not null && _previous.Pixels.AsSpan().SequenceEqual(frame.Pixels) ? _previous : frame;
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or IOException or ExternalException)
        {
            _previous = null;
            return null;
        }
        finally { _capturing = false; }
    }

    private static double Average(double average, double sample) => average <= 0 ? sample : average * 0.8 + sample * 0.2;

    /// <summary>One sample: read it again once the screen holds still and its text has changed (a broad change, or a
    /// translated label whose pixels no longer match).</summary>
    internal void Observe(TranslationFrame frame)
    {
        var settled = _previous is not null && (ReferenceEquals(_previous, frame) || !_previous.Moving(frame));
        _previous = frame;
        _previousAt = Stopwatch.GetTimestamp();
        // A translated label whose pixels changed is new text: read it without waiting out the quiet period.
        var changedLabel = !_patches.All(frame.Matches);
        if (!changedLabel && Current(frame)) { return; }
        var now = Stopwatch.GetTimestamp();
        if (_analyzing || now < _retryAfter || !settled) { return; }
        if (!changedLabel && now < _quietUntil && _analyzed?.Moving(frame) == false) { return; }
        _ = Analyze(frame, _generation);
    }

    // The same page as the last reading: animation (an idol, effects) is allowed, a page change or modal is not.
    private bool SamePage(TranslationFrame frame) => _analyzed is not null &&
        (ReferenceEquals(_analyzed, frame) || !_analyzed.Moving(frame));

    private bool Current(TranslationFrame frame) => _analyzed is not null &&
        (ReferenceEquals(_analyzed, frame) || _analyzed.ChangedPoints(frame) < ChangedText);

    private async Task Analyze(TranslationFrame frame, long generation)
    {
        _analyzing = true;
        var started = Stopwatch.GetTimestamp();
        try
        {
            // The check frame settled; read its text from a full-quality PNG of the same screen.
            var png = frame.Png.Length != 0 ? frame.Png : await capturePng();
            if (_disposed || generation != _generation || png is null || png.Length == 0) { return; }
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(12));
            var line = await (read ?? ReadWithWorker)(png, timeout.Token);
            if (_disposed || generation != _generation) { return; }
            using var doc = JsonDocument.Parse(line ?? throw new EndOfStreamException());
            var body = doc.RootElement;
            if (body.TryGetProperty("error", out var error))
            {
                DelayRetry(error.GetString() switch
                {
                    "ocr_missing" => "缺少 OCR 模型",
                    _ => "画面识字暂不可用",
                });
                return;
            }
            _readMs = Stopwatch.GetElapsedTime(started).TotalMilliseconds;
            Apply(frame, body.GetProperty("patches").EnumerateArray().Select(ParsePatch).ToArray());
            _retryAfter = 0;
            Report(null);
        }
        catch (Exception error) when (error is IOException or InvalidOperationException or ExternalException or
            JsonException or FormatException or OperationCanceledException or ArgumentException or KeyNotFoundException or
            System.ComponentModel.Win32Exception)
        {
            StopWorker();
            if (!_disposed && generation == _generation) { DelayRetry("翻译组件暂不可用"); }
        }
        finally { _analyzing = false; }
    }

    internal void Apply(TranslationFrame frame, TranslationPatch[] patches)
    {
        // Keep an unchanged label's patch so the view does not shift by a pixel of OCR jitter. A label the reading
        // missed stays while its pixels are unchanged; the next sample drops it once they change.
        var next = new List<TranslationPatch>();
        foreach (var patch in patches)
        {
            var existing = _patches.FirstOrDefault(p => p.SameLabel(patch) && frame.Matches(p));
            if (existing is not null) { if (!next.Contains(existing)) { next.Add(existing); } patch.Dispose(); continue; }
            patch.Bind(frame);
            next.Add(patch);
        }
        foreach (var old in _patches)
        {
            if (!next.Contains(old) && !next.Any(p => p.Bounds.IntersectsWith(old.Bounds)) && frame.Matches(old)) { next.Add(old); }
        }
        var same = next.Count == _patches.Length && next.All(p => _patches.Any(old => old.SameLabel(p)));
        _quietMs = same ? Math.Min(QuietMaxMs, _quietMs * 2) : QuietMs;
        // While the layer is up, new text in an empty spot still shows within about 1.5 s plus a reading.
        _quietUntil = same ? Stopwatch.GetTimestamp() + Stopwatch.Frequency * (Wanted ? QuietMs : _quietMs) / 1000 : 0;
        _analyzed = frame;
        Replace(next.ToArray());
        if (Wanted && _previous is not null) { Present(_previous); }
    }

    private void Replace(TranslationPatch[] next)
    {
        foreach (var old in _patches) { if (!next.Contains(old)) { old.Dispose(); } }
        _patches = next;
        _visible = _visible.Where(next.Contains).ToArray();
    }

    private async Task<string?> ReadWithWorker(byte[] png, CancellationToken token)
    {
        var worker = Worker();
        var input = worker.StandardInput.BaseStream;
        var length = new byte[4];
        BinaryPrimitives.WriteInt32LittleEndian(length, png.Length);
        await input.WriteAsync(length, token);
        await input.WriteAsync(png, token);
        await input.FlushAsync(token);
        return await worker.StandardOutput.ReadLineAsync(token);
    }

    private static TranslationPatch ParsePatch(JsonElement item)
    {
        var bounds = new Rectangle(item.GetProperty("x").GetInt32(), item.GetProperty("y").GetInt32(),
            item.GetProperty("width").GetInt32(), item.GetProperty("height").GetInt32());
        if (bounds.Width <= 0 || bounds.Height <= 0 || !new Rectangle(Point.Empty, HostGuard.Canvas).Contains(bounds))
        { throw new InvalidDataException("译文位置越界。"); }
        return new TranslationPatch(bounds, item.GetProperty("png").GetBytesFromBase64(),
            item.TryGetProperty("text", out var text) ? text.GetString() ?? "" : "");
    }

    /// <summary>Lays the labels that still match <paramref name="frame"/> over the game.</summary>
    private void Present(TranslationFrame frame)
    {
        if (!Wanted || viewport() is not { } bounds) { return; }
        var current = SamePage(frame);
        var visible = ReferenceEquals(frame, _analyzed) ? _patches : _patches.Where(frame.Matches).ToArray();
        if (Pinned && !PinShown && current)
        {
            PinShown = true;
            NotifyState();
        }
        if (Showing && bounds == _shownBounds && visible.SequenceEqual(_visible)) { return; }
        try
        {
            _overlay ??= new TranslationOverlayWindow(owner);
            _overlay.Show(bounds, visible);
            Showing = true;
            _visible = visible;
            _shownBounds = bounds;
            if (_firstShowMs < 0 && visible.Length != 0) { _firstShowMs = Stopwatch.GetElapsedTime(_pressAt).TotalMilliseconds; }
            Drawn?.Invoke();
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or ExternalException)
        {
            Hide(fade: false);
            Report("译文图层暂不可用");
        }
    }

    /// <summary>Read-only timings for the capture-bridge status (milliseconds).</summary>
    internal object Stats() => new
    {
        enabled = Enabled, held = _pressed, pinned = Pinned, persistent = Persistent, showing = Showing, analyzing = _analyzing, patches = _patches.Length,
        visible_patches = VisiblePatchCount, capture_ms = Math.Round(_captureMs, 1), read_ms = Math.Round(_readMs, 1),
        first_show_ms = Math.Round(_firstShowMs, 1),
    };

    private void DelayRetry(string message)
    {
        _retryAfter = Stopwatch.GetTimestamp() + Stopwatch.Frequency * 6;
        Report(message);
    }

    private void Report(string? message)
    {
        if (_status == message) { return; }
        _status = message;
        setStatus(message);
        NotifyState();
    }

    private Process Worker()
    {
        if (_worker is { HasExited: false }) { return _worker; }
        StopWorker();
        var root = SelectionLoopBudget.Root();
        var python = Path.Combine(root, ".venv", "Scripts", "python.exe");
        var info = Ui.UiEngineSupervisor.NewStartInfo(root, python);
        info.StandardInputEncoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false);
        info.ArgumentList.Add(Path.Combine(root, "tools", "immersive_translation_worker.py"));
        var worker = Process.Start(info) ?? throw new InvalidOperationException("无法启动翻译组件。");
        worker.BeginErrorReadLine();
        _worker = worker;
        return worker;
    }

    private void StopWorker()
    {
        if (_worker is not { } worker) { return; }
        _worker = null;
        try { if (!worker.HasExited) { worker.Kill(entireProcessTree: true); } }
        catch (Exception error) when (error is InvalidOperationException or ExternalException or AggregateException) { }
        finally { worker.Dispose(); }
    }

    public void Dispose()
    {
        _disposed = true;
        _pressed = false;
        _timer.Dispose();
        _overlay?.Dispose();
        Replace([]);
        StopWorker();
    }
}
