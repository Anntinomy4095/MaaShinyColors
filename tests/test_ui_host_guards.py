"""Static guards for the U1 UI panel host (U1).

The UI panel WebView is isolated from the game WebView: the host never injects script, never calls the DevTools
Protocol, never touches cookies, and only the UI core (inside browser_host/Ui/) may post web messages. The offline
UI preview can never be combined with the game host modes.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "browser_host"
UI_HOST = HOST / "Ui"

END_OF_METHOD = "\n    }\n"

FORBIDDEN_EVERYWHERE = (
    "ExecuteScriptAsync",
    "AddScriptToExecuteOnDocumentCreated",
    "CallDevToolsProtocolMethod",
    "CookieManager",
    "GetDevToolsProtocolEventReceiver",
)


def _sources() -> list[Path]:
    return sorted(
        path for path in HOST.rglob("*.cs")
        if not any(part in {"bin", "obj"} for part in path.relative_to(HOST).parts)
    )


def _code(path: Path) -> str:
    """Source without // comments and string literals, so prose cannot trip or hide a match."""
    text = path.read_text(encoding="utf-8")
    text = re.sub(r'"""[\s\S]*?"""', '""', text)
    text = re.sub(r'@?\$?"(?:[^"\\\n]|\\.)*"', '""', text)
    return re.sub(r"//[^\n]*", "", text)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class UiHostGuardTests(unittest.TestCase):
    def test_ui_files_exist(self) -> None:
        for name in ("UiShellForm.cs", "UiPanelHost.cs", "UiMessageRouter.cs", "UiProtocol.cs", "UiSelfTest.cs", "UiProfileStore.cs",
                     "UiEngineSupervisor.cs", "UiEngineSelfTest.cs", "UiGameDock.cs"):
            self.assertTrue((UI_HOST / name).is_file(), name)

    def test_no_script_injection_devtools_protocol_or_cookies_anywhere(self) -> None:
        sources = _sources()
        self.assertGreater(len(sources), 30)
        for path in sources:
            code = _code(path)
            for api in FORBIDDEN_EVERYWHERE:
                self.assertNotIn(api, code, f"{path.relative_to(ROOT)} uses {api}")

    def test_post_web_message_only_on_the_ui_core(self) -> None:
        for path in _sources():
            if "PostWebMessage" not in _code(path):
                continue
            self.assertEqual(path.parent, UI_HOST, f"{path.relative_to(ROOT)} posts web messages outside browser_host/Ui")
        users = [path.name for path in UI_HOST.glob("*.cs") if "PostWebMessage" in _code(path)]
        self.assertEqual(users, ["UiPanelHost.cs"])

    def test_ui_code_never_touches_game_capture_or_input(self) -> None:
        banned = ("CaptureBridge", "CompositionDemoForm", "BrowserHostOptions", "PipelineInput", "SendMouseInput",
                  "CompositionController", "AdditionalBrowserArguments", "BackgroundArguments", "HostGuard",
                  "Process.Start")
        for path in UI_HOST.glob("*.cs"):
            code = _code(path)
            for name in banned:
                self.assertNotIn(name, code, f"{path.name} references {name}")
        # The only screenshot is of the UI panel itself, taken by the panel host.
        capture_users = [path.name for path in UI_HOST.glob("*.cs") if "CapturePreviewAsync" in _code(path)]
        self.assertEqual(capture_users, ["UiPanelHost.cs"])

    def test_panel_isolation_settings(self) -> None:
        panel = _read(UI_HOST / "UiPanelHost.cs")
        for snippet in (
            "settings.AreHostObjectsAllowed = false;",
            "settings.AreDefaultContextMenusEnabled = false;",
            "settings.IsPasswordAutosaveEnabled = false;",
            "settings.IsGeneralAutofillEnabled = false;",
            "settings.IsStatusBarEnabled = false;",
            "settings.AreDevToolsEnabled = _devTools;",
            "CoreWebView2HostResourceAccessKind.Deny",
            'AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All)',
            "args.Handled = true;",
            "CoreWebView2PermissionState.Deny",
            "core.DownloadStarting",
            "core.FrameNavigationStarting",
            "CoreWebView2Environment.CreateAsync(null, _userDataFolder",
        ):
            self.assertIn(snippet, panel)
        self.assertEqual(panel.count("SetVirtualHostNameToFolderMapping("), 1)
        self.assertIn("SetVirtualHostNameToFolderMapping(UiProtocol.VirtualHost, _uiFolder, CoreWebView2HostResourceAccessKind.Deny)", panel)
        self.assertIn('internal const string VirtualHost = "maa-ui.test";', _read(UI_HOST / "UiProtocol.cs"))

    def test_router_accepts_only_the_exact_ui_page(self) -> None:
        protocol = json.loads((ROOT / "ui" / "protocol.json").read_text(encoding="utf-8"))
        source = protocol["source"]
        self.assertEqual(f"{source['scheme']}://{source['host']}{source['path']}", "https://maa-ui.test/index.html")
        router = _read(UI_HOST / "UiMessageRouter.cs")
        self.assertIn("string.Equals(source, _protocol.SourceUri, StringComparison.Ordinal)", router)
        self.assertIn("_protocol.Commands.Contains(command)", router)
        self.assertIn("_protocol.Validate(parameters, _protocol.CommandParams(command)", router)
        self.assertIn("MaxMessageBytes", router)
        self.assertIn("MaxMessagesPerSecond", router)

    def test_page_spend_flags_are_never_trusted(self) -> None:
        # spend_flags from the page are read once, only to be recorded next to the host-derived set.
        text = _read(UI_HOST / "UiMessageRouter.cs")
        self.assertEqual(text.count('"spend_flags"'), 1)
        # 2026-10-15: a daily single-task run passes savedEnabledRequired; the flags are still host-derived.
        self.assertIn("_schema.DeriveSpendFlags(_profiles.Load(), requested", text)
        store = _read(UI_HOST / "UiProfileStore.cs")
        derive = store[store.index("internal IReadOnlyList<string> DeriveSpendFlags"):]
        derive = derive[: derive.index("\n    }\n")]
        self.assertNotIn("spend_flags\"", derive.replace('["spend_flags"]', ""))
        self.assertIn("SpendWhen", derive)

    def test_run_commands_do_not_launch_anything_in_u1(self) -> None:
        router = _code(UI_HOST / "UiMessageRouter.cs")
        for name in ("Process", "run_tasks", "File.Delete"):
            self.assertNotIn(name, router)

    def test_only_the_engine_supervisor_starts_processes(self) -> None:
        # U2: the supervisor is the single place in the host that creates a child process.
        users = sorted(path.name for path in _sources() if re.search(r"\bnew Process\b|ProcessStartInfo|Process\.Start", _code(path)))
        # UiEngineSelfTest.cs starts the project Python with tests/fixtures/ui/fake_worker.py for the self-tests.
        # UiCardScan.cs: the 「扫描持有卡」 supervisor, the only place that starts the supervised --live CardScan;
        # UiCardScanSelfTest.cs only starts a trivial PowerShell child to exercise it.
        # UiKnowhowScan.cs: the 「扫描ノウハウ」 supervisor (same mechanics, supervised --live KnowhowScan only);
        # UiKnowhowScanSelfTest.cs only starts a trivial PowerShell child to exercise it.
        # UiEngineSelfTest checks command arguments without launching. UiStage283Preview reads a roster via stdin.
        # UiTeamScreen.cs (带书「读取画面」): one display frame piped to tools/team_screen_read.py; nothing written, no input.
        # UiStartupCheck only checks the local card library index.
        # UiTeamPropose.cs (U05, 2026-10-12): 「重新生成推荐」 runs only the offline tools/auto_team_propose.py (local files,
        # no game frame, no input); one process at a time with a timeout.
        # ShellOpen.cs (2026-10-15 设置 → 问题反馈 / 关于 / 更新): Explorer at a host-chosen dev_assets/private folder or file and
        # the default browser at https://github.com/<interface.json github> pages; the page never supplies a path or URL.
        # UiCardLibrary: fixed public-data updater, independent of game input; its self-test uses local fixture children.
        # UpdateLauncher.cs (2026-11-27 重启并更新): only <root>\MaaShinyColors.exe --update, the package's own launcher.
        # ImmersiveTranslation.cs (2026-12 沉浸翻译): only the fixed local tools/immersive_translation_worker.py via
        # UiEngineSupervisor.NewStartInfo; offline, no game input.
        # Stage283Watch.cs (v0.2 283 Stage 半自动): only the fixed `python -X utf8 tools/stage283_watch_worker.py --stdio`
        # via UiEngineSupervisor.NewStartInfo, one at a time; it receives frames and never sends game input.
        # Stage283SelfTest.cs only starts a PowerShell stand-in worker that answers from a canned script.
        # UiFaultSelfTest.cs (0.1.16) starts only local fixture children to exercise the fault paths.
        # UiDockSelfTest.cs runs tests/fixtures/ui/fake_engine.py (no Maa, no game) to close the window beside a run.
        self.assertEqual(users, ["ImmersiveTranslation.cs", "ShellOpen.cs", "Stage283SelfTest.cs", "Stage283Watch.cs",
                                 "UiCardLibrary.cs", "UiCardLibrarySelfTest.cs", "UiCardScan.cs", "UiCardScanSelfTest.cs", "UiDockSelfTest.cs",
                                 "UiEngineSelfTest.cs", "UiEngineSupervisor.cs", "UiFaultSelfTest.cs", "UiKnowhowScan.cs", "UiKnowhowScanSelfTest.cs",
                                 "UiStage283Preview.cs", "UiStartupCheck.cs",
                                 "UiTeamPropose.cs", "UiTeamScreen.cs", "UpdateLauncher.cs"])
        self.assertNotRegex(_code(UI_HOST / "UiEngineSelfTest.cs"), r"\bnew Process\b|Process\.Start")
        preview = _read(UI_HOST / "UiStage283Preview.cs")
        self.assertIn('start.ArgumentList.Add("tools/stage283_team_advisor.py")', preview)
        self.assertIn('start.ArgumentList.Add("--preview")', preview)
        self.assertIn('start.ArgumentList.Add("--owned-stdin")', preview)
        startup = _read(UI_HOST / "UiStartupCheck.cs")
        self.assertIn('"tools/update_card_library.py", "--check-index"', startup)
        screen = _read(UI_HOST / "UiTeamScreen.cs")
        self.assertIn('start.ArgumentList.Add("tools/team_screen_read.py")', screen)
        for helper in (preview, startup, screen):
            for banned in ("--allow", "--live", "--simulate-input", "--supervised-task", "UseShellExecute = true"):
                self.assertNotIn(banned, helper)
        stage283 = re.sub(r"//[^\n]*", "", _read(HOST / "Stage283Watch.cs"))
        self.assertIn('["-X", "utf8", WorkerScript, "--stdio"]', stage283)
        self.assertIn('WorkerScript = "tools/stage283_watch_worker.py"', stage283)
        for banned in ("UseShellExecute = true", "cmd.exe", "--live", "SendMouseInput"):
            self.assertNotIn(banned, stage283)
        launcher = _read(ROOT / "browser_host" / "UpdateLauncher.cs")
        self.assertIn('Path.Combine(root, "MaaShinyColors.exe")', launcher)
        self.assertIn('Argument = "--update"', launcher)
        self.assertEqual(launcher.count("Process.Start"), 1)

    def test_card_scan_supervisor_only_launches_the_fixed_supervised_scan(self) -> None:
        text = re.sub(r"//[^\n]*", "", _read(UI_HOST / "UiCardScan.cs"))
        self.assertIn('"--live", "--supervised-task"', text)
        for banned in ("--allow", "--simulate-input", "--offline-frames", "cmd.exe", "UseShellExecute = true"):
            self.assertNotIn(banned, text)
        self.assertEqual(text.count("--live"), 1)
        for snippet in ('["allow_spend"] = new JsonArray()', "FileMode.CreateNew", "Kill(entireProcessTree: true)", "dev_assets/private",
                        "CooperativeGraceMs", '"stop.flag"'):
            self.assertIn(snippet, text)
        # No other host source names the live scan command line.
        others = [path.name for path in _sources() if path.name not in ("UiCardScan.cs",) and "supervised-task" in _code(path)]
        self.assertEqual(others, [])

    def test_python_children_use_utf8_mode_on_any_code_page(self) -> None:
        # 2026-11-04: a Chinese Windows (code page 936) must read and write the same UTF-8 files as en-US.
        text = _read(UI_HOST / "UiEngineSupervisor.cs")
        start = text[text.index("internal static ProcessStartInfo NewStartInfo"):]
        self.assertIn('info.Environment["PYTHONUTF8"] = "1";', start[:start.index("return info;")])

    def test_python_children_use_single_threaded_blas(self) -> None:
        # 2026-12-05: the card matcher's small numpy products are ~6x slower per scan frame with threaded OpenBLAS.
        text = _read(UI_HOST / "UiEngineSupervisor.cs")
        start = text[text.index("internal static ProcessStartInfo NewStartInfo"):]
        self.assertIn('info.Environment["OPENBLAS_NUM_THREADS"] = "1";', start[:start.index("return info;")])
        self.assertIn('setdefault("OPENBLAS_NUM_THREADS", "1")', (ROOT / "agent" / "__init__.py").read_text(encoding="utf-8"))

    def test_engine_supervisor_never_passes_live_or_spend_flags(self) -> None:
        text = re.sub(r"//[^\n]*", "", _read(UI_HOST / "UiEngineSupervisor.cs"))  # comments may name the banned flags
        # Both Produce modes have distinct per-launch flags. Neither can authorize the other.
        self.assertEqual(text.count('"--allow-produce-spend"'), 1)
        self.assertIn('if (launch.AllowProduceSpend) { info.ArgumentList.Add("--allow-produce-spend"); }', text)
        self.assertIn("wing && allowProduceSpend", text)
        text = text.replace('"--allow-produce-spend"', "")
        self.assertEqual(text.count('"--allow-stage283-spend"'), 1)
        self.assertIn('stage283 && allowStage283Spend', text)
        self.assertIn('if (allowStage283Spend && !stage283)', text)
        self.assertRegex(text, r'else if \(launch\.Stage283 && launch\.SessionPath is not null\)\s*\{\s*'
                         r'info\.ArgumentList\.Add\("--stage283"\);\s*if \(launch\.AllowStage283Spend\) '
                         r'\{ info\.ArgumentList\.Add\("--allow-stage283-spend"\); \}')
        text = text.replace('"--allow-stage283-spend"', "")
        # UiWingGate reads the host's own pipeline-input state as a precondition; it never sets it.
        self.assertIn('host["pipeline_input_enabled"]?.GetValue<bool>() != true', text)
        text = text.replace('host["pipeline_input_enabled"]', "")
        for banned in ("--live", "--allow", "--simulate-input", "run_tasks.py", "input_enabled", "allow_spend"):
            self.assertNotIn(banned, text)
        self.assertIn('internal const string EngineScript = "tools/ui_engine.py";', text)
        for snippet in ('"--profile"', '"--events"', '"--stop-file"', '"--summary"', '"--session"', '"--offline-frames"',
                        "Kill(entireProcessTree: true)", "FileMode.CreateNew", '"stop.flag"', '"events.jsonl"',
                        "CooperativeGraceMs", "EmergencyGraceMs", "StartupTimeoutMs", "MaxEventBytes", "MaxLineBytes"):
            self.assertIn(snippet, text)
        # Success needs both the event and the summary; a dead or killed child is uncertain.
        self.assertIn("A success needs both the event and the summary.", _read(UI_HOST / "UiEngineSupervisor.cs"))
        self.assertIn('"uncertain", "引擎被终止，结果不确定"', text)
        self.assertIn('"interrupted" => ("uncertain"', text)
        self.assertIn('"timeout" => ("uncertain"', text)
        self.assertIn("dev_assets/private", text)

    def test_router_run_start_uses_host_sanitised_tasks_and_opaque_frames(self) -> None:
        router = _read(UI_HOST / "UiMessageRouter.cs")
        self.assertIn("_profiles.Sanitize(", router)
        self.assertIn("SameTasks(requested, clean)", router)
        self.assertIn("_engine.Start(", router)
        start = router[router.index("private string StartRun"):]
        start = start[: start.index(END_OF_METHOD)]
        self.assertNotIn("spend_flags", start)
        self.assertIn("char.IsAsciiLetterOrDigit(c) || c is '_' or '-'", router)

    def test_game_host_docks_new_panel_and_keeps_canvas(self) -> None:
        form = _read(HOST / "CompositionDemoForm.cs")
        self.assertIn("new Ui.UiGameDock(UiStatus, () => _bridgeSessionPath, new Ui.HostDevTools(", form)
        self.assertIn("new Panel { Location = new Point(0, 44), Size = new Size(1280, 720)", form)
        self.assertIn("_webView.Bounds = new Rectangle(0, 0, 1280, 720);", form)
        self.assertIn("new Panel { Location = new Point(1280, 0)", form)
        status = form[form.index("private System.Text.Json.Nodes.JsonObject UiStatus()"):]
        status = status[: status.index(END_OF_METHOD)]
        for banned in ("CaptureImage", "CapturePreviewAsync", "SendMouseInput", "InvalidateFrame"):
            self.assertNotIn(banned, status)
        options = _read(HOST / "BrowserHostOptions.cs")
        self.assertIn("uiPanel && !compositionDemo", options)
        self.assertIn("public bool DockedUiPanel => CompositionGame || (CompositionDemo && UiPanel);", options)
        dock = _code(UI_HOST / "UiGameDock.cs")
        self.assertIn("ui-webview2-profile", _read(UI_HOST / "UiGameDock.cs"))
        self.assertNotIn("AdditionalBrowserArguments", dock)
        program = _read(HOST / "Program.cs")
        self.assertLess(program.index('"--self-test-ui-dock"'), program.index("BrowserHostOptions.Parse(args)"))

    def test_program_branches_precede_options_and_reject_combinations(self) -> None:
        program = _read(HOST / "Program.cs")
        parse = program.index("BrowserHostOptions.Parse(args)")
        preview = program.index("args[0] == Ui.UiShellOptions.PreviewSwitch")
        self_test = program.index('args.SequenceEqual(new[] { "--self-test-ui" })')
        self.assertLess(preview, parse)
        self.assertLess(self_test, parse)
        branch = program[preview: program.index("return;", preview)]
        self.assertNotIn("BrowserHostOptions", branch)
        self.assertNotIn("CompositionDemoForm", branch)
        self.assertIn("UiShellOptions.ForPreview(args.Skip(1).ToArray())", branch)
        shell = _read(UI_HOST / "UiShellForm.cs")
        self.assertIn('internal const string PreviewSwitch = "--ui-preview";', shell)
        self.assertIn('internal const string DevToolsSwitch = "--ui-devtools";', shell)
        parser = shell[shell.index("internal static UiShellOptions ForPreview"):]
        parser = parser[: parser.index("var root")]
        self.assertIn("argument == DevToolsSwitch && !devTools", parser)
        self.assertIn("throw new ArgumentException", parser)
        self.assertNotIn("--ui-preview", _read(HOST / "BrowserHostOptions.cs"))
        self.assertNotIn("--composition-game", re.sub(r"//[^\n]*", "", shell))

    def test_csproj_embeds_protocol_and_copies_ui(self) -> None:
        project = _read(HOST / "MaaShinyColors.BrowserHost.csproj")
        self.assertIn('<EmbeddedResource Include="..\\ui\\protocol.json" LogicalName="SC.UiProtocol.json" />', project)
        self.assertRegex(project, r'<Content Include="\.\.\\ui\\\*\*\\\*" Link="ui\\%\(RecursiveDir\)%\(Filename\)%\(Extension\)"')
        self.assertIn('"SC.UiProtocol.json"', _read(UI_HOST / "UiProtocol.cs"))

    def test_profile_writes_are_atomic_and_private(self) -> None:
        store = _read(UI_HOST / "UiProfileStore.cs")
        self.assertIn("SafeFile.Replace(temp, Path);", store)
        shell = _read(UI_HOST / "UiShellForm.cs")
        self.assertIn('Path.Combine(data, "ui", "profile.json")', shell)
        self.assertIn('Path.Combine(data, "ui-webview2-profile")', shell)
        self.assertIn('var data = Path.Combine(root, "dev_assets", "private");', shell)

    def test_shell_palette_mirrors_ui_tokens(self) -> None:
        # the host chrome (header/footer beside the game) uses exactly the panel's colour tokens in both themes.
        shell = _read(UI_HOST / "UiShellForm.cs")
        body = shell[shell.index("internal static ShellPalette For(bool dark)"):]
        body = body[: body.index("}")]
        dark = re.findall(r'C\("(#[0-9A-Fa-f]{6})"\)', body[: body.index(": new(")])
        light = re.findall(r'C\("(#[0-9A-Fa-f]{6})"\)', body[body.index(": new("):])
        order = ("--sc-bg", "--sc-canvas", "--sc-border", "--sc-text", "--sc-text-2", "--sc-warning", "--sc-surface",
                 "--sc-umbrella-fill", "--sc-umbrella-line", "--sc-umbrella-rib", "--sc-umbrella-handle", "--sc-umbrella-shine")
        tokens = _read(ROOT / "ui" / "styles" / "tokens.css")
        def block(selector: str) -> dict[str, str]:
            start = tokens.index(selector + " {")
            text = tokens[start: tokens.index("}", start)]
            return {k: v.upper() for k, v in re.findall(r"(--[\w-]+):\s*(#[0-9A-Fa-f]{6})", text)}
        light_tokens, dark_tokens = block(":root"), block(':root[data-theme="dark"]')
        self.assertEqual([c.upper() for c in light], [light_tokens[t] for t in order])
        self.assertEqual([c.upper() for c in dark], [dark_tokens[t] for t in order])

    def test_dock_self_test_never_uses_the_user_profile(self) -> None:
        selftest = _read(HOST / "UiDockSelfTest.cs")
        self.assertIn('foreach (var theme in new[] { "light", "dark" })', selftest)
        self.assertIn("Ui.UiGameDock.SelfTestPaths = (uiProfile,", selftest)
        self.assertIn("Ui.UiGameDock.SelfTestPaths = null;", selftest)
        self.assertNotIn("SelfTestPaths", _read(HOST / "CompositionDemoForm.cs"))

    def test_the_game_page_stays_1280x720_at_scale_1_whatever_the_window_shows(self) -> None:
        """The window scales for display only: the page, the captures and the program's input stay on the canvas."""
        form = _read(HOST / "CompositionDemoForm.cs")

        def method(signature: str) -> str:
            body = form[form.index(signature):]
            return body[: body.index(END_OF_METHOD)]

        for signature in ("private void ApplyDockLayout()", "private bool SetGameDisplay(Rectangle display)",
                          "private bool SuppressClassicFrame(ref Message message)"):
            for banned in ("_webView", "CaptureImage", "SendMouseInput"):
                self.assertNotIn(banned, method(signature))
        self.assertEqual(form.count("_webView.Bounds = "), 1)
        self.assertIn("_webView.Bounds = new Rectangle(0, 0, 1280, 720);", form)
        # 2026-10-16: 150 % devices rendered at DPR 1.5 and missed the 100 % templates.
        self.assertEqual(form.count("RasterizationScale = "), 1)
        self.assertLess(form.index("_webView.ShouldDetectMonitorScaleChanges = false;"),
                        form.index("_webView.RasterizationScale = 1.0;"))
        self.assertIn("_webView.ZoomFactor = 1;", form)
        capture = method("private async Task<byte[]> CaptureImage(string captureSource)")
        self.assertIn("CapturePreviewAsync", capture)
        self.assertIn("Math.Abs(source.Width - 1280) > 2 || Math.Abs(source.Height - 720) > 2", capture)
        self.assertIn("canonical.X * frame.SourceWidth / 1280.0", form)
        manual = method("private void ForwardManualMouse(")
        self.assertIn("GameDisplay.ToCanvas(new Point(mouse.X, mouse.Y), _displaySize)", manual)
        guard = _read(HOST / "HostGuard.cs")
        self.assertIn("state.WebViewBounds != new Rectangle(Point.Empty, Canvas)", guard)
        self.assertIn("state.ViewportSize != state.DisplaySize || !GameDisplay.DisplayAllowed(state.DisplaySize)", guard)
        hook = method("internal Task<byte[]> SelfTestCaptureAsync()")
        self.assertIn("if (!_options.CompositionDemo || _options.CompositionGame) { throw", hook)

    def test_window_buttons_leave_room_for_emergency_stop(self) -> None:
        dock = _read(UI_HOST / "UiGameDock.cs")
        buttons = dock[dock.index("internal sealed class UiWindowButtons"):]
        width = int(re.search(r"internal const int ButtonWidth = (\d+);", buttons).group(1))
        count = int(re.search(r"internal const int Count = (\d+);", buttons).group(1))
        self.assertEqual(count, 3)   # 最小化 / 最大化(还原) / 关闭
        for banned in ("CaptureImage", "CapturePreviewAsync", "SendMouseInput", "CoreWebView2", "PostWebMessage"):
            self.assertNotIn(banned, buttons)
        css = _read(ROOT / "ui" / "styles" / "app.css")
        match = re.search(r"\.app-header\.has-window-controls \{ --window-controls-w: (\d+)px; padding-right: var\(--window-controls-w\); \}", css)
        self.assertIsNotNone(match)
        self.assertEqual(int(match.group(1)), count * width)
        app = _read(ROOT / "ui" / "app.js")
        self.assertIn('hostKind: ready?.host || null,', app)
        router = _read(UI_HOST / "UiMessageRouter.cs")
        self.assertIn('GameHostKind = "browser_host"', router)

    def test_the_user_reload_is_confirmed_and_never_during_a_run(self) -> None:
        form = _read(HOST / "CompositionDemoForm.cs")
        self.assertEqual(form.count("RefreshRequested += RequestManualReload"), 1)
        reload = form[form.index("private void RequestManualReload()"):]
        reload = reload[:reload.index(END_OF_METHOD)]
        order = ("_uiDock?.Engine.Active == true", 'MessageBox.Show(this, "重新载入游戏页面？', "MessageBoxDefaultButton.Button2",
                 'InvalidateFrame("manual_reload");', "_webView.CoreWebView2.Reload();")
        self.assertEqual(sorted(order, key=reload.index), list(order))
        self.assertEqual(reload.count(".Reload()"), 1)  # game-data clearing has its own completion reload

    def test_closing_waits_for_the_run_without_blocking(self) -> None:
        form = _read(HOST / "CompositionDemoForm.cs")
        self.assertIn("if (_closeGate.Hold(closing.CloseReason)) { closing.Cancel = true; }", form)
        self.assertIn("_uiDock!.StopWork();", form)
        self.assertIn("Router.Closing = true;", _read(UI_HOST / "UiGameDock.cs"))
        self.assertIn("程序正在关闭", _read(UI_HOST / "UiMessageRouter.cs"))

    def test_every_game_screenshot_has_a_time_limit(self) -> None:
        form = _read(HOST / "CompositionDemoForm.cs")
        capture = form[form.index("_captureDeadline.Take("):]
        capture = capture[:capture.index(END_OF_METHOD)]
        self.assertIn("CapturePreviewAsync(", capture)
        self.assertIn('InvalidateFrame("capture_failed"); throw;', capture)   # late = failed, never a frame to click on
        limit = int(re.search(r"timeoutMs = ([\d_]+)", _read(HOST / "CaptureDeadline.cs")).group(1).replace("_", ""))
        self.assertLess(limit, 5_000)   # agent/core/browser_bridge.py gives up after 5 s

    def test_prefs_reach_the_disk(self) -> None:
        save = _read(UI_HOST / "UiHostPrefs.cs")
        self.assertLess(save.index("stream.Flush(flushToDisk: true);"), save.index("SafeFile.Replace(temp, path);"))

    def test_no_safety_tab_and_produce_renamed(self) -> None:
        header = _read(ROOT / "ui" / "components" / "header.js")
        self.assertNotIn('key: "safety"', header)   # 2026-11-19 user: removed
        self.assertFalse((ROOT / "ui" / "components" / "safety-panel.js").exists())
        # 2026-10-13: W.I.N.G. is back on its own 「Produce」 tab (not part of the daily queue); 「运行中」 shows the live run.
        self.assertIn('{ key: "produce", label: "培育" },', header)
        # the 「运行中」 tab is additionally shown only while a run is live (state.liveTab, set by app.js).
        self.assertIn("return TABS.filter((t) => (!t.dev || state.prefs?.developer === true)\n"
                      "    && (!t.live || state.liveTab === true)\n"
                      "    && (!t.s283 || state.s283Active === true || state.activeTab === \"s283\"))", header)
        annotations = json.loads(_read(ROOT / "ui" / "annotations.json"))
        self.assertEqual(annotations["tasks"]["AutoProduce"]["name"], "W.I.N.G.")
        task = json.loads(_read(ROOT / "assets" / "tasks" / "auto_produce.json"))["task"][0]
        self.assertEqual((task["name"], task["label"]), ("AutoProduce", "W.I.N.G."))


if __name__ == "__main__":
    unittest.main()
