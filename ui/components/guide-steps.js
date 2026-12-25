// 新手指引的步骤与文案（文案规则）。纯数据与纯函数：按安装情况和资源状态决定给哪些步骤、写什么。
import { cardDetailsStatus, cardLibraryCard, cardLibraryModel } from "./card-library.js";

/** 卡牌数据的状态：none（当前程序不能下载）/ missing / busy / paused / ready。 */
export function dataState(host) {
  const model = cardLibraryModel(host);
  if (!model.supported) return "none";
  if (cardDetailsStatus(host).ready) return "ready";
  if (model.busy) return "busy";
  return cardLibraryCard(model).action === "resume" ? "paused" : "missing";
}
export const recognitionMissing = (host) => host?.recognition_ready === false || host?.startup_check?.recognition === "missing";
const dataMissing = (host) => !["none", "ready"].includes(dataState(host));

/** 识别资源随安装包提供，程序内不能下载。 */
const BROKEN = { key: "recognition", tab: "home", at: ["[data-key='todo']", ".home-scroll .today"], view: () => ({
  title: "安装包不完整",
  text: "缺少识别资源，无法识别游戏画面，所有任务都不能运行。",
  facts: [["处理", "关闭程序，将完整安装包 MaaShinyColors.zip 解压到原目录"], ["保留", "设置与登录信息"]],
  action: { label: "打开下载页", run: "openReleases" }, later: "下一步",
}) };

const NEEDS = ["需要", "扫描持有卡、推荐编队、Produce"], FREE = ["不影响", "商店、Match Live、营业等日常任务"];
/** 卡牌数据：先说明是什么、哪些功能需要，再把亮处落到下载按钮上。 */
const DATA = { key: "data", tab: "resources", when: dataMissing, at: ["[data-key='library']"], view: ({ host }) => ({
  missing: {
    title: "下载卡牌数据",
    text: "全部偶像卡的图片、属性与技能，用于识别持有的卡并推荐编队。安装包未附带，需下载一次。",
    facts: [NEEDS, FREE, ["用时", "约 35 分钟，后台进行"]],
    action: { label: "下载", run: "cardLibraryUpdate" }, later: "稍后",
  },
  paused: {
    title: "继续下载卡牌数据", text: "上次下载中断，进度已保存。",
    facts: [NEEDS, FREE],
    action: { label: "继续下载", run: "cardLibraryResume" }, later: "稍后",
  },
  busy: { title: "正在下载卡牌数据", text: "后台进行，不影响后续步骤。卡图完成后即可扫描持有卡。" },
}[dataState(host)] || { title: "卡牌数据已就绪", text: "可扫描持有卡、推荐编队。新卡上线后点「更新」。" }) };

/** 运行中的画面用示例数据（demo），看完这一步就收起；页头的「紧急停止」和「运行中」页签平时不显示。 */
const STOP = { key: "stop", tab: "live", demo: true, at: [".live-hero"], also: [".app-header .btn-emergency"], title: "停止任务", text: "任务运行时自动打开「运行中」页，显示当前步骤与进度。",
  facts: [["停止", "当前步骤完成后结束，可继续剩余任务"], ["紧急停止", "立即停止后续操作，各页面均可使用"]] };
/** 任务设置：展开「训练」这一行（双栏时在右侧打开）。 */
const DETAIL = { key: "detail", tab: "tasks", open: "Training", at: ["#task-detail", ".task-row.is-expanded"], title: "任务设置", text: "点任务右侧箭头展开，修改后自动保存。", wide: "选中任务后在右侧设置，修改后自动保存。",
  facts: [["训练", "选择 S 卡、训练券与数量"], ["自动选卡", "使用列表中第一张可升级的卡"]] };
const SPLIT = { key: "split", tab: "home", when: (host) => host?.window_layout?.supported === true, at: ["[data-focus-key='header-panel-window']"], view: ({ host }) => {
  const split = host?.window_layout?.panel_side === "detached";
  return { title: "独立窗口", text: split ? "面板当前为独立窗口，点此放回游戏窗口。" : "点此将面板拆分为独立窗口，可移至其他屏幕。",
    facts: [["加宽窗口", "自动切换为双栏"], ...(split ? [] : [["放回", "再次点击此按钮"]]), ["左右位置", "在「设置 → 外观与窗口」中更改"]] };
} };
const LOG = { key: "log", tab: "home", at: ["[data-focus-key='header-log']"], title: "日志", text: "查看任务结果与失败原因，不离开当前页面。" };
const SETTINGS = { key: "settings", tab: "settings", at: [".settings-scroll .deck-nav", ".settings-scroll > *"], title: "设置", text: "外观、窗口、通知与数据管理。「更新与关于」可重新查看本指引。" };
const BOOKS = { key: "books", tab: "knowhow", at: ["[data-key='kh-sub']"] };
const PRODUCE = { key: "produce", tab: "produce", at: [".produce-rail, .wing-hero"] };

const FRESH = [
  { key: "connect", tab: "home", at: [], title: "连接游戏", text: "在游戏窗口登录并停在首页。游戏画面右下角显示连接状态。" },
  DATA,
  { key: "today", tab: "home", at: [".home-scroll .today"], title: "今日日常", text: "「开始日常」依次运行已勾选的任务，图标下方显示各任务的完成状态。" },
  { key: "tasks", tab: "tasks", at: [".panel-head, .task-list"], wideAt: [".task-list"], wideAlso: [".panel-head"], title: "选择任务", text: "勾选需要运行的任务，拖动左侧调整顺序。",
    facts: [["方案", "保存多套设置，可按星期自动切换"]] },
  DETAIL,
  STOP,
  { key: "cards", tab: "resources", at: [".owned"], view: ({ host }) => ({ title: "持有卡牌",
    text: "点相机图标读取游戏内的卡牌列表，供训练选卡与推荐编队使用。", facts: dataMissing(host) ? [["前提", "卡牌数据的卡图已下载"]] : [] }) },
  { ...PRODUCE, title: "培育", text: "选择剧本、P 偶像、培养目标与编队，点底部「开始」运行 Produce。" },
  { ...BOOKS, title: "ノウハウ书", text: "Produce 开局时带入，提供书中条目的效果。",
    facts: [["书库", "读取持有的书"], ["目标", "设定所需条目"], ["带书", "按编队推荐"]] },
  LOG,
  SPLIT,
  SETTINGS,
];

/** 从 0.1 升级：只列位置变化和新功能。 */
const UPGRADE = [
  { key: "today", tab: "home", at: ["[data-key='look']", ".home-scroll .today"], title: "主页", text: "新增资源与进度、本周记录、偶像生日。原有设置与方案已保留。" },
  DATA,
  { ...PRODUCE, title: "培育", text: "原「Produce」页，新增 283 Stage。", facts: [["托管模式", "自动完成整局"], ["辅助模式", "提示推荐出牌"]] },
  { ...BOOKS, title: "书库", text: "原「ノウハウ」页，分为三页。", facts: [["书库", "书架与列表两种显示"], ["目标", "设定所需条目"], ["带书", "可读取游戏内的当前编队"]] },
  { ...LOG, text: "改为从右侧展开，不离开当前页面。" },
  SETTINGS,
];

/** 打开指引时的步骤：缺识别资源排最前；卡牌数据只在未就绪时出现，独立窗口只在程序支持时出现。kind: "fresh" | "upgrade"。 */
export function guideSteps(kind, host) {
  const list = (kind === "upgrade" ? UPGRADE : FRESH).filter((step) => !step.when || step.when(host));
  return recognitionMissing(host) ? [BROKEN, ...list] : list;
}
/** 一步当前要显示的内容（下载开始后同一步改为进度说明）。 */
export function stepView(step, ctx) {
  const view = step.view ? step.view(ctx) : step;
  return { title: view.title, text: (ctx.wide && view.wide) || view.text, facts: view.facts || [], action: view.action || null, later: view.later || null, demo: step.demo === true };
}

/** 「停止任务」一步的示例运行：只覆盖画面所用的状态，不写入 store，也不发给宿主。 */
export function demoRun(state) {
  const now = new Date().toISOString();
  const row = (name, label, status, text) => ({ name, label, state: status, text });
  const tasks = [row("Startup", "启动", "done", "完成"), row("Shop", "商店", "done", "已购 2 件"), row("Training", "训练", "running", "进行"), row("MatchSkip", "Match Live", "pending", "待办"), row("Business", "营业", "pending", "待办")];
  return { ...state, liveTab: true, run: { active: true, id: "guide-demo", mode: "supervised_daily", tasks: tasks.map((t) => t.name), startedAt: now }, taskStatus: {},
    host: { ...state.host, run_live: { version: 1, run_id: "guide-demo", state: "running", started_at: now, updated_at: now, elapsed_s: 74, age_s: 1, tasks, current: "Training", step: "使用铜训练券",
      progress: { done: 2, total: tasks.length }, clicks: { used: 0, cap: null } } } };
}

/** 初次安装还是升级：以前保存过任务设置或有运行记录就是升级。 */
export const guideKind = (profile, runs = []) => (profile?.tasks?.length || runs.length ? "upgrade" : "fresh");
