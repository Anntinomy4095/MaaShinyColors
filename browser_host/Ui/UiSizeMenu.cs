using System.Drawing;
using System.Runtime.InteropServices;

namespace MaaShinyColors.BrowserHost.Ui;

/// <summary>
/// The 游戏画面大小 list opened from the footer: the sizes of <see cref="GameDisplay.PresetWidths"/> that
/// fit the monitor, the current one checked. Display only: the game WebView keeps rendering and being captured at 1280x720.
/// </summary>
internal sealed class UiSizeMenu : ContextMenuStrip
{
    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

    internal const string DefaultMark = "默认";
    private readonly UiShellForm.ShellPalette _palette;
    private readonly int _width;

    internal static string SizeText(Size size) => $"{size.Width} × {size.Height}";

    internal UiSizeMenu(UiShellForm.ShellPalette palette, Size current, Func<int, bool> fits, Action<int> pick, float dpi)
    {
        _palette = palette;
        _width = (int)(176 * dpi);
        Font = new Font("Microsoft YaHei UI", 12.5f * dpi, FontStyle.Regular, GraphicsUnit.Pixel);
        BackColor = palette.Canvas;
        ForeColor = palette.Text;
        ShowImageMargin = false;
        ShowCheckMargin = false;
        Padding = new Padding((int)(4 * dpi));
        Renderer = new Painter(palette, dpi);
        foreach (var width in GameDisplay.PresetWidths.Where(width => width == GameDisplay.DefaultWidth || fits(width)))
        {
            var size = GameDisplay.DisplaySize(GameDisplay.ScaleOf(width));
            var item = new ToolStripMenuItem(SizeText(size))
            {
                AutoSize = false, Size = new Size(_width, (int)(30 * dpi)), Margin = Padding.Empty,
                Checked = size == current, Enabled = fits(width), Tag = width == GameDisplay.DefaultWidth ? DefaultMark : null,
            };
            item.Click += (_, _) => pick(width);
            Items.Add(item);
        }
    }

    /// <summary>The menu measures only the size texts; 「默认」 at the right needs the full row.</summary>
    public override Size GetPreferredSize(Size proposed) => base.GetPreferredSize(proposed) with { Width = _width };

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        try
        {
            int round = 3;   // DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUNDSMALL
            DwmSetWindowAttribute(Handle, 33, ref round, sizeof(int));
            int border = _palette.Border.R | (_palette.Border.G << 8) | (_palette.Border.B << 16);   // DWMWA_BORDER_COLOR
            DwmSetWindowAttribute(Handle, 34, ref border, sizeof(int));
        }
        catch (Exception exception) when (exception is DllNotFoundException or EntryPointNotFoundException) { }
    }

    protected override void Dispose(bool disposing)
    {
        var font = Font;
        base.Dispose(disposing);
        if (disposing) { font.Dispose(); }
    }

    /// <summary>Panel tokens: flat rows, the hovered one on --sc-surface, a check at the left, 「默认」 at the right.</summary>
    private sealed class Painter(UiShellForm.ShellPalette palette, float dpi) : ToolStripRenderer
    {
        protected override void OnRenderToolStripBackground(ToolStripRenderEventArgs e)
        {
            using var fill = new SolidBrush(palette.Canvas);
            e.Graphics.FillRectangle(fill, e.AffectedBounds);
        }

        protected override void OnRenderToolStripBorder(ToolStripRenderEventArgs e) { }   // DWM draws it

        protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e)
        {
            if (!e.Item.Selected || !e.Item.Enabled) { return; }
            var g = e.Graphics;
            g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            using var fill = new SolidBrush(palette.Surface);
            using var shape = UiWindowButtons.RoundRect(new RectangleF(0, 0, e.Item.Width - 1, e.Item.Height - 1), 6 * dpi);
            g.FillPath(fill, shape);
        }

        protected override void OnRenderItemText(ToolStripItemTextRenderEventArgs e)
        {
            const TextFormatFlags Flags = TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine | TextFormatFlags.NoPrefix | TextFormatFlags.NoPadding;
            var item = e.Item;
            var row = new Rectangle((int)(30 * dpi), 0, item.Width - (int)(42 * dpi), item.Height);
            TextRenderer.DrawText(e.Graphics, item.Text, e.TextFont, row, item.Enabled ? palette.Text : palette.Border, Flags);
            if (item.Tag is string mark) { TextRenderer.DrawText(e.Graphics, mark, e.TextFont, row, palette.Text2, Flags | TextFormatFlags.Right); }
            if (item is not ToolStripMenuItem { Checked: true }) { return; }
            var g = e.Graphics;
            g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            float x = 11 * dpi, y = item.Height / 2f;
            using var pen = new Pen(palette.Text, 1.6f * dpi) { StartCap = System.Drawing.Drawing2D.LineCap.Round, EndCap = System.Drawing.Drawing2D.LineCap.Round, LineJoin = System.Drawing.Drawing2D.LineJoin.Round };
            g.DrawLines(pen, new[] { new PointF(x, y), new PointF(x + 3.4f * dpi, y + 3.4f * dpi), new PointF(x + 9.6f * dpi, y - 3.6f * dpi) });
        }

        protected override void OnRenderItemCheck(ToolStripItemImageRenderEventArgs e) { }
    }
}
