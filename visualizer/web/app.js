/*
 * 语言与运行环境：原生 JavaScript（ES2020+），运行在本地 Chromium / Edge，无第三方运行时。
 * 命名格式：常量使用 UPPER_SNAKE_CASE，函数使用 camelCase，DOM 数据属性使用 kebab-case。
 * 文件目的：把只读 SSE 遥测渲染成可交互拓扑、事件流、存储视图、历史回放与原理导览。
 * 主要实现逻辑：快照进入有界历史缓冲；Canvas 用固定架构坐标叠加实时状态；事件驱动粒子；暂停时按历史索引回放。
 * 方案优势：事件粒子和教学粒子来源分离，避免视觉欺骗；单页无外部请求，离线启动快且数据边界清晰。
 */

"use strict";

const WORLD_FAMILY_COLORS = {
  access: "#56dbc6",
  core: "#f7b955",
  governance: "#b49aff",
  engine: "#ffbc6e",
  storage: "#70bfff",
  observe: "#93a7bb",
};

const EDGE_KIND_COLORS = {
  protocol: "#56dbc6",
  lifecycle: "#f7b955",
  governance: "#b49aff",
  route: "#ffbc6e",
  storage: "#70bfff",
  projection: "#8aeee0",
  observation: "#93a7bb",
  telemetry: "#5bd6c2",
};

const STATE_COLORS = {
  healthy: "#56dbc6",
  active: "#56dbc6",
  running: "#56dbc6",
  ready: "#70bfff",
  standby: "#6f8295",
  dormant: "#6f8295",
  degraded: "#f7b955",
  writing: "#f7b955",
  shrinking: "#f7b955",
  offline: "#ff7d78",
  absent: "#66788b",
  critical: "#ff7d78",
};

const EVENT_COLORS = {
  telemetry: "#56dbc6",
  system: "#f7b955",
  service: "#f7b955",
  storage: "#70bfff",
  session: "#56dbc6",
  lifecycle: "#f7b955",
  mcp: "#b49aff",
  guardian: "#93a7bb",
  warning: "#f7b955",
  error: "#ff7d78",
  log: "#93a7bb",
};

const dom = {};
const viewState = {
  snapshot: null,
  latestSnapshot: null,
  history: [],
  historyLimit: 180,
  paused: false,
  replayIndex: 0,
  nodes: [],
  edges: [],
  nodeById: new Map(),
  edgeById: new Map(),
  selectedId: "orchestrator",
  hoverId: null,
  view: "all",
  eventFilter: "all",
  seenEventIds: new Set(),
  seenReady: false,
  particles: [],
  nodePulses: [],
  guideScenes: [],
  guide: { active: false, index: 0, lastSpawn: 0, edgeCursor: 0 },
  canvas: {
    width: 0,
    height: 0,
    dpr: 1,
    baseScale: 1,
    zoom: 1,
    panX: 0,
    panY: 0,
    worldWidth: 1660,
    worldHeight: 840,
    dragging: false,
    moved: false,
    startX: 0,
    startY: 0,
    lastX: 0,
    lastY: 0,
  },
  lastFrame: performance.now(),
};

/** 按 id 获取页面元素；页面静态骨架缺失时尽早失败，避免静默空转。 */
function $(id) {
  const element = document.getElementById(id);
  if (!element) {
    throw new Error(`缺少界面元素 #${id}`);
  }
  return element;
}

/** 截断长文字，保留完整 title 提示。仅用于展示派生标签，不处理不可信 HTML。 */
function clipText(value, limit = 28) {
  const text = String(value ?? "");
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
}

/** 将字节数转换为便于观察的二进制单位，保持小数位数适合窄卡片。 */
function formatBytes(value, signed = false) {
  const number = Number(value || 0);
  const sign = signed && number > 0 ? "+" : "";
  const abs = Math.abs(number);
  if (abs < 1024) return `${sign}${number} B`;
  if (abs < 1024 ** 2) return `${sign}${(number / 1024).toFixed(1)} KB`;
  if (abs < 1024 ** 3) return `${sign}${(number / 1024 ** 2).toFixed(2)} MB`;
  return `${sign}${(number / 1024 ** 3).toFixed(2)} GB`;
}

/** 把 epoch 秒转换为本地 HH:mm:ss，无法解析时返回破折号。 */
function formatClock(epochSeconds) {
  if (!epochSeconds) return "—";
  const date = new Date(Number(epochSeconds) * 1000);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString("zh-CN", { hour12: false });
}

/** 用 textContent 更新节点文本，避免把日志衍生字段误当作 HTML 执行。 */
function setText(element, value) {
  element.textContent = String(value ?? "");
}

/** 初始化对静态 DOM 的集中引用，并绑定一次事件处理器。 */
function initializeDom() {
  const ids = [
    "versionPill", "connectionDot", "connectionLabel", "healthReason", "pauseButton", "pauseIcon",
    "pauseLabel", "replayRange", "replayLabel", "clockDate", "clockTime", "guideLaunchButton",
    "healthLabel", "healthOrb", "healthCaption", "serviceMetric", "serviceHealthy", "serviceBars",
    "toolMetric", "leaseMetric", "leaseCaption", "storageMetric", "storageDelta", "storageCaption",
    "cpuMetric", "cpuBar", "memoryMetric", "memoryBar", "machineCaption", "stageSubtitle",
    "stageWrap", "topologyCanvas", "canvasTip", "zoomOutButton", "zoomResetButton", "zoomInButton",
    "guideCard", "guideCounter", "guideCloseButton", "guideTitle", "guideSummary", "guideSteps",
    "guidePrevButton", "guideNextButton", "inspectorStateBadge", "inspectorIcon", "inspectorTitle",
    "inspectorSubtitle", "inspectorDescription", "inspectorLiveBadge", "inspectorMetrics",
    "inspectorLiveDetail", "inspectorInputs", "inspectorOutputs", "inspectorStorage",
    "inspectorSources", "eventFilters", "eventList", "storageTotalLabel", "storageList",
    "storageFootnote", "runtimeFooter",
  ];
  ids.forEach((id) => {
    dom[id] = $(id);
  });
  dom.serviceBars.replaceChildren();
  for (let index = 0; index < 5; index += 1) {
    const bar = document.createElement("i");
    dom.serviceBars.append(bar);
  }
  dom.pauseButton.addEventListener("click", togglePause);
  dom.replayRange.addEventListener("input", handleReplayInput);
  dom.guideLaunchButton.addEventListener("click", () => startGuide(0));
  dom.guideCloseButton.addEventListener("click", closeGuide);
  dom.guidePrevButton.addEventListener("click", () => moveGuide(-1));
  dom.guideNextButton.addEventListener("click", () => moveGuide(1));
  dom.zoomOutButton.addEventListener("click", () => zoomBy(0.88));
  dom.zoomInButton.addEventListener("click", () => zoomBy(1.14));
  dom.zoomResetButton.addEventListener("click", () => resetViewport());
  document.querySelectorAll(".view-button").forEach((button) => {
    button.addEventListener("click", () => setView(button.dataset.view || "all"));
  });
  dom.eventFilters.querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", () => setEventFilter(button.dataset.filter || "all"));
  });
  bindCanvasInteractions();
}

/** 每秒刷新顶栏墙钟；与后端快照时间无关，保证窗口即使断线仍能看见当前时间。 */
function updateWallClock() {
  const now = new Date();
  setText(dom.clockDate, now.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit", weekday: "short" }));
  setText(dom.clockTime, now.toLocaleTimeString("zh-CN", { hour12: false }));
}

/** 更新 SSE 连接徽标；`mode` 仅接受 online 或 reconnecting。 */
function setConnectionState(mode, text) {
  dom.connectionDot.classList.toggle("online", mode === "online");
  dom.connectionDot.classList.toggle("reconnecting", mode !== "online");
  setText(dom.connectionLabel, text);
}

/** 接收一份新快照，写入有界历史缓冲并按实时/暂停状态决定是否立即显示。 */
function acceptSnapshot(snapshot) {
  if (!snapshot || snapshot.schema !== 1) return;
  const previous = viewState.history[viewState.history.length - 1];
  if (previous && previous.sample === snapshot.sample) return;
  viewState.history.push(snapshot);
  if (viewState.history.length > viewState.historyLimit) {
    viewState.history.splice(0, viewState.history.length - viewState.historyLimit);
  }
  viewState.latestSnapshot = snapshot;
  dom.replayRange.max = String(Math.max(0, viewState.history.length - 1));
  if (!viewState.paused) {
    viewState.replayIndex = viewState.history.length - 1;
    dom.replayRange.value = String(viewState.replayIndex);
    applySnapshot(snapshot, { replay: false });
  } else {
    setText(dom.replayLabel, "已暂停");
  }
}

/** 将一份快照应用到所有非动画区，并按“新事件”差异生成真实粒子。 */
function applySnapshot(snapshot, { replay = false } = {}) {
  viewState.snapshot = snapshot;
  viewState.nodes = Array.isArray(snapshot.nodes) ? snapshot.nodes : [];
  viewState.edges = Array.isArray(snapshot.edges) ? snapshot.edges : [];
  viewState.nodeById = new Map(viewState.nodes.map((node) => [node.id, node]));
  viewState.edgeById = new Map(viewState.edges.map((edge) => [edge.id, edge]));
  viewState.guideScenes = Array.isArray(snapshot.guide_scenes) ? snapshot.guide_scenes : [];
  if (snapshot.world) {
    viewState.canvas.worldWidth = Number(snapshot.world.width) || 1660;
    viewState.canvas.worldHeight = Number(snapshot.world.height) || 840;
  }
  if (!viewState.nodeById.has(viewState.selectedId)) {
    viewState.selectedId = viewState.nodeById.has("orchestrator") ? "orchestrator" : viewState.nodes[0]?.id;
  }
  updateOverview(snapshot);
  renderInspector();
  renderEvents(snapshot.recent_events || []);
  renderStorage(snapshot.storage || { items: [] });
  if (viewState.guide.active) renderGuide();
  consumeEvents(snapshot.recent_events || [], snapshot.epoch, replay);
}

/** 把摘要、服务和系统读数写入顶部指标带。 */
function updateOverview(snapshot) {
  const summary = snapshot.summary || {};
  const health = snapshot.health || {};
  const system = snapshot.system || {};
  const storageItems = snapshot.storage?.items || [];
  const sqlite = storageItems.find((item) => item.id === "sqlite") || {};
  setText(dom.versionPill, `v${snapshot.monitor?.version || "—"}`);
  setText(dom.healthReason, health.reason || "等待状态说明");
  setText(dom.healthLabel, health.label || "未知");
  dom.healthOrb.className = `state-orb ${health.state || ""}`;
  setText(dom.healthCaption, snapshot.monitor?.read_only ? "只读采集已启用 · 不改变业务状态" : "状态未知");

  const online = Number(summary.services_online || 0);
  const total = Number(summary.services_total || 5);
  const healthy = Number(summary.services_healthy || 0);
  setText(dom.serviceMetric, `${online} / ${total}`);
  setText(dom.serviceHealthy, `健康 ${healthy}`);
  const serviceOrder = ["neo4j", "qdrant", "hindsight", "lore", "mos"];
  Array.from(dom.serviceBars.children).forEach((bar, index) => {
    const row = snapshot.services?.[serviceOrder[index]];
    bar.className = row?.state || "offline";
    bar.title = `${row?.label || serviceOrder[index]}：${row?.state || "unknown"}`;
  });

  setText(dom.toolMetric, String(summary.mcp_tools ?? 11));
  setText(dom.leaseMetric, String(summary.active_leases ?? 0));
  const heartbeat = snapshot.leases?.latest_heartbeat_at
    ? new Date(snapshot.leases.latest_heartbeat_at).toLocaleTimeString("zh-CN", { hour12: false })
    : "—";
  setText(dom.leaseCaption, `桥接进程 ${snapshot.leases?.bridge_pid_count ?? 0} · 最近心跳 ${heartbeat}`);
  setText(dom.storageMetric, formatBytes(summary.sqlite_bytes || 0));
  const rate = Number(summary.sqlite_bytes_per_second || 0);
  const delta = Number(summary.sqlite_delta_bytes || 0);
  setText(dom.storageDelta, delta ? `${rate >= 0 ? "+" : ""}${formatBytes(rate)}/s` : "Δ 0 B");
  setText(dom.storageCaption, `WAL ${formatBytes(sqlite.wal_bytes || 0)} · 不打开数据库文件`);

  const cpu = Number(system.cpu_percent);
  const memory = Number(system.memory_percent);
  setText(dom.cpuMetric, Number.isFinite(cpu) ? `${cpu.toFixed(1)}%` : "—");
  setText(dom.memoryMetric, Number.isFinite(memory) ? `${memory.toFixed(1)}%` : "—");
  dom.cpuBar.style.width = `${Number.isFinite(cpu) ? Math.max(0, Math.min(100, cpu)) : 0}%`;
  dom.memoryBar.style.width = `${Number.isFinite(memory) ? Math.max(0, Math.min(100, memory)) : 0}%`;
  const used = Number(system.memory_used_bytes);
  const totalMemory = Number(system.memory_total_bytes);
  setText(
    dom.machineCaption,
    Number.isFinite(used) && Number.isFinite(totalMemory) && totalMemory > 0
      ? `已用 ${formatBytes(used)} / ${formatBytes(totalMemory)}`
      : "读取系统只读性能计数器",
  );
  if (snapshot.monitor) {
    setText(dom.runtimeFooter, `运行时 ${snapshot.monitor.runtime_root || "—"} · 刷新 ${((snapshot.monitor.refresh_ms || 1500) / 1000).toFixed(1)}s`);
  }
}

/** 将新出现的事件转成真实粒子或节点涟漪；首次快照只建已读集合，不重放历史。 */
function consumeEvents(events, snapshotEpoch, replay) {
  if (!viewState.seenReady) {
    events.forEach((event) => viewState.seenEventIds.add(event.id));
    viewState.seenReady = true;
    return;
  }
  if (replay) return;
  const nowEpoch = Number(snapshotEpoch || Date.now() / 1000);
  for (const event of events) {
    if (viewState.seenEventIds.has(event.id)) continue;
    viewState.seenEventIds.add(event.id);
    if (nowEpoch - Number(event.at || 0) > 20) continue;
    spawnParticlesForEvent(event);
  }
  if (viewState.seenEventIds.size > 900) {
    const keep = events.slice(-120).map((event) => event.id);
    viewState.seenEventIds = new Set(keep);
  }
}

/** 根据事件的真实连线创建粒子，没有连线时在目标节点周围添加一次涟漪。 */
function spawnParticlesForEvent(event, synthetic = false) {
  const edges = Array.isArray(event.edges) ? event.edges : [];
  const edgeColor = EVENT_COLORS[event.kind] || EVENT_COLORS[event.severity] || "#56dbc6";
  let spawned = false;
  edges.forEach((edgeId) => {
    if (!viewState.edgeById.has(edgeId)) return;
    viewState.particles.push({
      edgeId,
      progress: synthetic ? Math.random() * 0.08 : 0,
      duration: synthetic ? 1150 : event.kind === "telemetry" ? 1200 : 1500,
      color: synthetic ? "#f7b955" : edgeColor,
      size: synthetic ? 2.6 : event.kind === "telemetry" ? 2.1 : 3.4,
      synthetic,
    });
    spawned = true;
  });
  (event.targets || []).forEach((nodeId) => {
    if (spawned && event.kind === "telemetry") return;
    if (viewState.nodeById.has(nodeId)) {
      viewState.nodePulses.push({
        nodeId,
        started: performance.now(),
        duration: synthetic ? 1200 : 1000,
        color: synthetic ? "#f7b955" : edgeColor,
      });
    }
  });
}

/** 根据过滤器重建可见事件列表；数据只用 textContent 写入。 */
function renderEvents(events) {
  const ordered = [...events].reverse();
  const filtered = ordered.filter((event) => {
    if (viewState.eventFilter === "change") return event.kind !== "telemetry" && event.kind !== "log";
    if (viewState.eventFilter === "warning") return event.severity === "warning" || event.severity === "error";
    if (viewState.eventFilter === "telemetry") return event.kind === "telemetry";
    return true;
  });
  dom.eventList.replaceChildren();
  if (!filtered.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state small";
    empty.textContent = viewState.eventFilter === "warning" ? "当前没有未解决的告警事件" : "当前过滤器下暂无事件";
    dom.eventList.append(empty);
    return;
  }
  filtered.slice(0, 48).forEach((event) => {
    const row = document.createElement("div");
    row.className = `event-row ${event.severity || "info"}`;
    const time = document.createElement("span");
    time.className = "event-time";
    time.textContent = event.clock || "—";
    const symbol = document.createElement("span");
    symbol.className = "event-symbol";
    symbol.textContent = eventIcon(event);
    const copy = document.createElement("div");
    copy.className = "event-copy";
    const title = document.createElement("strong");
    title.textContent = event.title || "事件";
    const detail = document.createElement("span");
    detail.textContent = event.detail || "";
    detail.title = event.detail || "";
    copy.append(title, detail);
    const source = document.createElement("span");
    source.className = "event-source";
    source.textContent = event.kind === "telemetry" ? "只读探针" : clipText(event.source || "runtime", 12);
    row.append(time, symbol, copy, source);
    dom.eventList.append(row);
  });
}

/** 返回事件类别的小型单字符图标。 */
function eventIcon(event) {
  if (event.severity === "error") return "!";
  if (event.severity === "warning") return "△";
  const icons = { telemetry: "⌁", storage: "▦", session: "S", lifecycle: "↻", service: "◎", system: "N", guardian: "G", mcp: "M" };
  return icons[event.kind] || "·";
}

/** 渲染存储体积行；条形长度相对于当前最大条目，不用于比较未观测的 Docker 卷。 */
function renderStorage(storage) {
  const items = Array.isArray(storage.items) ? storage.items : [];
  const maxBytes = Math.max(1, ...items.map((item) => Number(item.bytes || 0)));
  dom.storageList.replaceChildren();
  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state small";
    empty.textContent = "尚无存储元数据";
    dom.storageList.append(empty);
    return;
  }
  items.forEach((item) => {
    const row = document.createElement("div");
    row.className = "storage-row";
    const head = document.createElement("div");
    head.className = "storage-row-head";
    const name = document.createElement("div");
    name.className = "storage-name";
    const label = document.createElement("b");
    label.textContent = item.label || item.id;
    const subtitle = document.createElement("span");
    subtitle.textContent = `${item.subtitle || ""}${item.truncated ? " · 已截断统计" : ""}`;
    name.append(label, subtitle);
    const numbers = document.createElement("div");
    numbers.className = "storage-numbers";
    const size = document.createElement("b");
    size.textContent = item.exists ? `${formatBytes(item.bytes || 0)} · ${item.files || 0} 文件` : "未发现";
    const delta = document.createElement("span");
    const deltaBytes = Number(item.delta_bytes || 0);
    delta.className = deltaBytes > 0 ? "positive" : deltaBytes < 0 ? "negative" : "";
    delta.textContent = deltaBytes ? `Δ ${formatBytes(deltaBytes, true)}` : "Δ 0 B";
    numbers.append(size, delta);
    head.append(name, numbers);
    const track = document.createElement("div");
    track.className = "storage-track";
    const fill = document.createElement("i");
    fill.style.width = `${Math.max(item.exists ? 2 : 0, Math.min(100, (Number(item.bytes || 0) / maxBytes) * 100))}%`;
    track.append(fill);
    row.append(head, track);
    dom.storageList.append(row);
  });
  setText(dom.storageTotalLabel, `宿主可观测 ${formatBytes(storage.host_observed_bytes || 0)}`);
  setText(dom.storageFootnote, storage.note || "只显示宿主可读取的文件大小、数量与修改时间。");
}

/** 将当前选中节点写入右侧检查器；缺失节点时保留骨架文案。 */
function renderInspector() {
  const node = viewState.nodeById.get(viewState.selectedId);
  if (!node) return;
  const live = node.live || {};
  const familyColor = WORLD_FAMILY_COLORS[node.family] || "#f7b955";
  setText(dom.inspectorIcon, node.icon || "N");
  dom.inspectorIcon.style.color = familyColor;
  dom.inspectorIcon.style.borderColor = `${familyColor}55`;
  dom.inspectorIcon.style.background = `${familyColor}14`;
  setText(dom.inspectorTitle, node.title || node.id);
  setText(dom.inspectorSubtitle, node.subtitle || "");
  setText(dom.inspectorDescription, node.description || "");
  setText(dom.inspectorStateBadge, live.badge || live.state_label || "结构节点");
  const stateColor = STATE_COLORS[live.state] || "#93a7bb";
  dom.inspectorStateBadge.style.color = stateColor;
  dom.inspectorStateBadge.style.borderColor = `${stateColor}42`;
  dom.inspectorStateBadge.style.background = `${stateColor}12`;
  setText(dom.inspectorLiveBadge, live.badge || live.state_label || "未知");
  dom.inspectorMetrics.replaceChildren();
  (live.metrics || []).forEach((metric) => {
    const chip = document.createElement("span");
    chip.textContent = metric;
    dom.inspectorMetrics.append(chip);
  });
  setText(dom.inspectorLiveDetail, live.detail || "本节点当前没有额外实时观测值。");
  setText(dom.inspectorInputs, (node.inputs || []).join(" · ") || "—");
  setText(dom.inspectorOutputs, (node.outputs || []).join(" · ") || "—");
  setText(dom.inspectorStorage, (node.storage || []).join(" · ") || "—");
  dom.inspectorSources.replaceChildren();
  (node.sources || []).forEach((source) => {
    const code = document.createElement("code");
    code.textContent = source;
    code.title = source;
    dom.inspectorSources.append(code);
  });
}

/** 选择节点并同步检查器；主要入口是 Canvas 命中。 */
function selectNode(nodeId) {
  if (!viewState.nodeById.has(nodeId)) return;
  viewState.selectedId = nodeId;
  renderInspector();
}

/** 切换运行全景、写入链、检索链或存储层聚焦视图，并退出教学导览。 */
function setView(view) {
  if (!viewState.snapshot?.view_filters?.[view]) return;
  viewState.view = view;
  if (viewState.guide.active) closeGuide();
  document.querySelectorAll(".view-button").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === view);
  });
  const filter = viewState.snapshot.view_filters[view];
  setText(dom.stageSubtitle, view === "all"
    ? "真实端口、进程、租约与文件元数据驱动；连线方向来自当前源码结构。"
    : `聚焦「${filter.title || view}」：非相关节点降亮，点击对象可查看职责与当前观测值。`);
  resetViewport();
}

/** 切换底部事件过滤条件。 */
function setEventFilter(filter) {
  viewState.eventFilter = filter;
  dom.eventFilters.querySelectorAll("button").forEach((button) => {
    button.classList.toggle("active", button.dataset.filter === filter);
  });
  renderEvents(viewState.snapshot?.recent_events || []);
}

/** 暂停实时应用或从历史末端恢复；暂停期间 SSE 仍写入本地回放缓冲。 */
function togglePause() {
  if (!viewState.latestSnapshot) return;
  viewState.paused = !viewState.paused;
  if (viewState.paused) {
    viewState.replayIndex = Math.max(0, viewState.history.length - 1);
    dom.replayRange.disabled = false;
    dom.replayRange.value = String(viewState.replayIndex);
    setText(dom.pauseIcon, "▶");
    setText(dom.pauseLabel, "返回实时");
    setText(dom.replayLabel, "已暂停");
  } else {
    viewState.replayIndex = viewState.history.length - 1;
    dom.replayRange.value = String(viewState.replayIndex);
    dom.replayRange.disabled = true;
    setText(dom.pauseIcon, "Ⅱ");
    setText(dom.pauseLabel, "暂停画面");
    setText(dom.replayLabel, "实时");
    viewState.particles = viewState.particles.filter((particle) => !particle.synthetic);
    applySnapshot(viewState.latestSnapshot, { replay: false });
  }
}

/** 处理历史滑块；仅显示本地本次窗口收到的快照，不伪造更早历史。 */
function handleReplayInput() {
  if (!viewState.history.length) return;
  viewState.paused = true;
  viewState.replayIndex = Math.max(0, Math.min(viewState.history.length - 1, Number(dom.replayRange.value)));
  const selected = viewState.history[viewState.replayIndex];
  if (!selected) return;
  const latest = viewState.latestSnapshot;
  const behind = Math.max(0, Number(latest?.epoch || selected.epoch) - Number(selected.epoch));
  setText(dom.replayLabel, behind < 0.5 ? "暂停点" : `-${behind.toFixed(1)}s`);
  setText(dom.pauseIcon, "▶");
  setText(dom.pauseLabel, "返回实时");
  dom.replayRange.disabled = false;
  applySnapshot(selected, { replay: true });
}

/** 开始并显示第 index 个原理导览场景，高亮节点与连线。 */
function startGuide(index = 0) {
  if (!viewState.guideScenes.length) return;
  viewState.guide.active = true;
  viewState.guide.index = Math.max(0, Math.min(viewState.guideScenes.length - 1, index));
  viewState.guide.lastSpawn = 0;
  viewState.view = "all";
  document.querySelectorAll(".view-button").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === "all");
  });
  dom.guideCard.classList.remove("hidden");
  resetViewport();
  renderGuide();
}

/** 按当前场景更新导览卡片；步骤列表用 DOM 创建，不使用 HTML 拼接。 */
function renderGuide() {
  const scene = viewState.guideScenes[viewState.guide.index];
  if (!scene) return;
  setText(dom.guideCounter, `导览 ${viewState.guide.index + 1} / ${viewState.guideScenes.length}`);
  setText(dom.guideTitle, scene.title || "工作原理");
  setText(dom.guideSummary, scene.summary || "");
  dom.guideSteps.replaceChildren();
  (scene.steps || []).forEach((step) => {
    const item = document.createElement("li");
    item.textContent = step;
    dom.guideSteps.append(item);
  });
  dom.guidePrevButton.disabled = viewState.guide.index === 0;
  setText(dom.guideNextButton, viewState.guide.index === viewState.guideScenes.length - 1 ? "结束导览" : "下一步");
  setText(dom.stageSubtitle, `导览模式 · ${scene.title} · 金色粒子表示教学流程示意`);
  const primaryNode = (scene.nodes || []).find((id) => viewState.nodeById.has(id));
  if (primaryNode) selectNode(primaryNode);
}

/** 在导览中前后移动；最后一页继续前进即退出导览。 */
function moveGuide(direction) {
  if (!viewState.guide.active) return;
  const next = viewState.guide.index + direction;
  if (next < 0) return;
  if (next >= viewState.guideScenes.length) {
    closeGuide();
    return;
  }
  viewState.guide.index = next;
  viewState.guide.lastSpawn = 0;
  renderGuide();
}

/** 关闭导览并移除教学粒子，保留此前真实的观测粒子。 */
function closeGuide() {
  viewState.guide.active = false;
  dom.guideCard.classList.add("hidden");
  viewState.particles = viewState.particles.filter((particle) => !particle.synthetic);
  setText(dom.stageSubtitle, viewState.view === "all"
    ? "真实端口、进程、租约与文件元数据驱动；连线方向来自当前源码结构。"
    : `当前聚焦：${viewState.snapshot?.view_filters?.[viewState.view]?.title || viewState.view}`);
}

/** 返回当前视图或导览对应的节点/边集合；空数组表示不过滤。 */
function activeTopologySets() {
  if (viewState.guide.active) {
    const scene = viewState.guideScenes[viewState.guide.index];
    return { nodes: new Set(scene?.nodes || []), edges: new Set(scene?.edges || []) };
  }
  if (viewState.view !== "all") {
    const filter = viewState.snapshot?.view_filters?.[viewState.view];
    return { nodes: new Set(filter?.nodes || []), edges: new Set(filter?.edges || []) };
  }
  return { nodes: null, edges: null };
}

/** 初始化 Canvas 像素尺寸并设置首次适配比例。 */
function resizeCanvas() {
  const rect = dom.topologyCanvas.getBoundingClientRect();
  const width = Math.max(320, Math.round(rect.width));
  const height = Math.max(300, Math.round(rect.height));
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  if (width === viewState.canvas.width && height === viewState.canvas.height && dpr === viewState.canvas.dpr) return;
  viewState.canvas.width = width;
  viewState.canvas.height = height;
  viewState.canvas.dpr = dpr;
  dom.topologyCanvas.width = Math.round(width * dpr);
  dom.topologyCanvas.height = Math.round(height * dpr);
  viewState.canvas.baseScale = Math.min(width / viewState.canvas.worldWidth, height / viewState.canvas.worldHeight) * 0.96;
}

/** 将世界坐标转换为 Canvas CSS 像素坐标。 */
function worldToScreen(x, y) {
  const canvas = viewState.canvas;
  const scale = canvas.baseScale * canvas.zoom;
  return {
    x: canvas.width / 2 + canvas.panX + (x - canvas.worldWidth / 2) * scale,
    y: canvas.height / 2 + canvas.panY + (y - canvas.worldHeight / 2) * scale,
  };
}

/** 将 Canvas CSS 像素坐标转换为世界坐标。 */
function screenToWorld(x, y) {
  const canvas = viewState.canvas;
  const scale = canvas.baseScale * canvas.zoom;
  return {
    x: (x - canvas.width / 2 - canvas.panX) / scale + canvas.worldWidth / 2,
    y: (y - canvas.height / 2 - canvas.panY) / scale + canvas.worldHeight / 2,
  };
}

/** 恢复默认缩放与居中平移。 */
function resetViewport() {
  viewState.canvas.zoom = 1;
  viewState.canvas.panX = 0;
  viewState.canvas.panY = 0;
}

/** 以画布中心为锚点缩放，范围限制在 0.72 到 1.72，避免节点过小或彻底丢失。 */
function zoomBy(factor) {
  const canvas = viewState.canvas;
  const next = Math.max(0.72, Math.min(1.72, canvas.zoom * factor));
  const centerWorld = screenToWorld(canvas.width / 2, canvas.height / 2);
  canvas.zoom = next;
  const scale = canvas.baseScale * canvas.zoom;
  canvas.panX = canvas.width / 2 - (centerWorld.x - canvas.worldWidth / 2) * scale - canvas.width / 2;
  canvas.panY = canvas.height / 2 - (centerWorld.y - canvas.worldHeight / 2) * scale - canvas.height / 2;
}

/** 以鼠标位置为中心缩放，使指针下的节点保持不动。 */
function zoomAt(screenX, screenY, factor) {
  const canvas = viewState.canvas;
  const before = screenToWorld(screenX, screenY);
  canvas.zoom = Math.max(0.72, Math.min(1.72, canvas.zoom * factor));
  const scale = canvas.baseScale * canvas.zoom;
  canvas.panX = screenX - canvas.width / 2 - (before.x - canvas.worldWidth / 2) * scale;
  canvas.panY = screenY - canvas.height / 2 - (before.y - canvas.worldHeight / 2) * scale;
}

/** 根据世界坐标查找最上层命中的节点。 */
function nodeAtWorld(x, y) {
  for (let index = viewState.nodes.length - 1; index >= 0; index -= 1) {
    const node = viewState.nodes[index];
    if (x >= node.x && x <= node.x + node.w && y >= node.y && y <= node.y + node.h) return node;
  }
  return null;
}

/** 绑定画布拖拽、滚轮缩放、悬停提示与点击选择。 */
function bindCanvasInteractions() {
  const canvas = dom.topologyCanvas;
  canvas.addEventListener("pointerdown", (event) => {
    canvas.setPointerCapture?.(event.pointerId);
    const c = viewState.canvas;
    c.dragging = true;
    c.moved = false;
    c.startX = event.offsetX;
    c.startY = event.offsetY;
    c.lastX = event.offsetX;
    c.lastY = event.offsetY;
    canvas.classList.add("dragging");
  });
  canvas.addEventListener("pointermove", (event) => {
    const c = viewState.canvas;
    if (c.dragging) {
      const dx = event.offsetX - c.lastX;
      const dy = event.offsetY - c.lastY;
      c.panX += dx;
      c.panY += dy;
      c.lastX = event.offsetX;
      c.lastY = event.offsetY;
      if (Math.hypot(event.offsetX - c.startX, event.offsetY - c.startY) > 4) c.moved = true;
      hideCanvasTip();
      return;
    }
    const point = screenToWorld(event.offsetX, event.offsetY);
    const node = nodeAtWorld(point.x, point.y);
    viewState.hoverId = node?.id || null;
    canvas.style.cursor = node ? "pointer" : "grab";
    if (node) showCanvasTip(node, event.offsetX, event.offsetY); else hideCanvasTip();
  });
  canvas.addEventListener("pointerup", (event) => {
    const c = viewState.canvas;
    if (c.dragging && !c.moved) {
      const point = screenToWorld(event.offsetX, event.offsetY);
      const node = nodeAtWorld(point.x, point.y);
      if (node) selectNode(node.id);
    }
    c.dragging = false;
    canvas.classList.remove("dragging");
  });
  canvas.addEventListener("pointercancel", () => {
    viewState.canvas.dragging = false;
    canvas.classList.remove("dragging");
  });
  canvas.addEventListener("pointerleave", () => {
    if (!viewState.canvas.dragging) {
      viewState.hoverId = null;
      hideCanvasTip();
    }
  });
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    zoomAt(event.offsetX, event.offsetY, event.deltaY < 0 ? 1.1 : 0.9);
    hideCanvasTip();
  }, { passive: false });
}

/** 在指针附近显示节点提示，并限制在画布容器内。 */
function showCanvasTip(node, x, y) {
  dom.canvasTip.replaceChildren();
  const strong = document.createElement("b");
  strong.textContent = node.title || node.id;
  const span = document.createElement("span");
  span.textContent = `${node.live?.state_label || "结构节点"} · ${node.subtitle || ""}`;
  dom.canvasTip.append(strong, span);
  dom.canvasTip.classList.add("visible");
  const left = Math.max(8, Math.min(dom.stageWrap.clientWidth - 250, x + 16));
  const top = Math.max(8, Math.min(dom.stageWrap.clientHeight - 72, y + 14));
  dom.canvasTip.style.left = `${left}px`;
  dom.canvasTip.style.top = `${top}px`;
}

/** 隐藏节点悬停提示。 */
function hideCanvasTip() {
  dom.canvasTip.classList.remove("visible");
}

/** 计算矩形中心到另一中心连线在矩形边界的交点，使箭头停在节点外沿。 */
function edgeAnchor(node, towardX, towardY) {
  const cx = node.x + node.w / 2;
  const cy = node.y + node.h / 2;
  const dx = towardX - cx;
  const dy = towardY - cy;
  if (!dx && !dy) return { x: cx, y: cy };
  const scale = Math.min(
    dx ? (node.w / 2) / Math.abs(dx) : Number.POSITIVE_INFINITY,
    dy ? (node.h / 2) / Math.abs(dy) : Number.POSITIVE_INFINITY,
  );
  return { x: cx + dx * scale, y: cy + dy * scale };
}

/** 计算一条边的起点、终点、控制点与终点单位切线。 */
function edgeGeometry(edge) {
  const source = viewState.nodeById.get(edge.source);
  const target = viewState.nodeById.get(edge.target);
  if (!source || !target) return null;
  const sCenter = { x: source.x + source.w / 2, y: source.y + source.h / 2 };
  const tCenter = { x: target.x + target.w / 2, y: target.y + target.h / 2 };
  const start = edgeAnchor(source, tCenter.x, tCenter.y);
  const end = edgeAnchor(target, sCenter.x, sCenter.y);
  const dx = end.x - start.x;
  const dy = end.y - start.y;
  const length = Math.hypot(dx, dy) || 1;
  const curve = Number(edge.curve || 0);
  const control = {
    x: (start.x + end.x) / 2 + (-dy / length) * curve,
    y: (start.y + end.y) / 2 + (dx / length) * curve,
  };
  const tangentX = end.x - control.x;
  const tangentY = end.y - control.y;
  const tangentLength = Math.hypot(tangentX, tangentY) || 1;
  return {
    start,
    end,
    control,
    tangent: { x: tangentX / tangentLength, y: tangentY / tangentLength },
  };
}

/** 返回二次贝塞尔曲线在 t 处的坐标。 */
function bezierPoint(geometry, t) {
  const inverse = 1 - t;
  return {
    x: inverse * inverse * geometry.start.x + 2 * inverse * t * geometry.control.x + t * t * geometry.end.x,
    y: inverse * inverse * geometry.start.y + 2 * inverse * t * geometry.control.y + t * t * geometry.end.y,
  };
}

/** 绘制分层背景与分区标签；它们只是结构分区，不代表实时流量。 */
function drawLayerBackdrops(ctx, now) {
  const pulse = 0.5 + 0.5 * Math.sin(now / 4500);
  const layers = [
    { x: 18, y: 112, w: 422, h: 568, label: "接入与会话", color: "86,219,198" },
    { x: 462, y: 116, w: 528, h: 590, label: "中枢与治理", color: "180,154,255" },
    { x: 1056, y: 58, w: 250, h: 632, label: "引擎分区", color: "247,185,85" },
    { x: 1358, y: 58, w: 286, h: 472, label: "后端存储", color: "112,191,255" },
  ];
  ctx.save();
  layers.forEach((layer) => {
    ctx.beginPath();
    ctx.roundRect(layer.x, layer.y, layer.w, layer.h, 22);
    ctx.fillStyle = `rgba(${layer.color},${0.018 + pulse * 0.006})`;
    ctx.fill();
    ctx.strokeStyle = `rgba(${layer.color},0.085)`;
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.font = '700 9px "Cascadia Code", Consolas, monospace';
    ctx.fillStyle = `rgba(${layer.color},0.48)`;
    ctx.letterSpacing = "1.4px";
    ctx.fillText(layer.label.toUpperCase(), layer.x + 15, layer.y + 18);
  });
  ctx.restore();
}

/** 绘制一条架构边，包含箭头、选择性标签与聚焦/降亮。 */
function drawEdge(ctx, edge, geometry, { active, emphasis, selectedAdjacent, showLabel }) {
  const color = EDGE_KIND_COLORS[edge.kind] || "#93a7bb";
  const alpha = active ? 0.22 + emphasis * 0.5 : 0.07;
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(geometry.start.x, geometry.start.y);
  ctx.quadraticCurveTo(geometry.control.x, geometry.control.y, geometry.end.x, geometry.end.y);
  ctx.setLineDash(edge.dashed ? [6, 6] : []);
  ctx.lineWidth = selectedAdjacent ? 2.3 : 1.1 + emphasis * 0.65;
  ctx.strokeStyle = hexToRgba(color, alpha);
  if (active && emphasis > 0.72) {
    ctx.shadowColor = hexToRgba(color, 0.42);
    ctx.shadowBlur = 7;
  }
  ctx.stroke();
  ctx.shadowBlur = 0;
  ctx.setLineDash([]);

  // 在终点前画一个小箭头，避免宽节点遮住线头方向。
  const tip = geometry.end;
  const tangent = geometry.tangent;
  const normal = { x: -tangent.y, y: tangent.x };
  const size = selectedAdjacent ? 7 : 5.5;
  ctx.beginPath();
  ctx.moveTo(tip.x, tip.y);
  ctx.lineTo(tip.x - tangent.x * size + normal.x * size * 0.55, tip.y - tangent.y * size + normal.y * size * 0.55);
  ctx.lineTo(tip.x - tangent.x * size - normal.x * size * 0.55, tip.y - tangent.y * size - normal.y * size * 0.55);
  ctx.closePath();
  ctx.fillStyle = hexToRgba(color, Math.min(0.9, alpha + 0.22));
  ctx.fill();

  if (showLabel && active && edge.label) {
    const middle = bezierPoint(geometry, 0.5);
    ctx.font = '600 8.5px "Microsoft YaHei UI", "Segoe UI", sans-serif';
    const textWidth = ctx.measureText(edge.label).width;
    const width = textWidth + 12;
    ctx.beginPath();
    ctx.roundRect(middle.x - width / 2, middle.y - 9, width, 17, 6);
    ctx.fillStyle = "rgba(7,11,17,0.84)";
    ctx.fill();
    ctx.strokeStyle = hexToRgba(color, 0.17);
    ctx.lineWidth = 0.7;
    ctx.stroke();
    ctx.fillStyle = hexToRgba(color, 0.9);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(edge.label, middle.x, middle.y);
  }
  ctx.restore();
}

/** 绘制真实或教学粒子，用光晕和尾迹表现正在沿真实结构移动。 */
function drawParticle(ctx, particle) {
  const edge = viewState.edgeById.get(particle.edgeId);
  if (!edge) return;
  const geometry = edgeGeometry(edge);
  if (!geometry) return;
  const progress = Math.max(0, Math.min(1, particle.progress));
  const point = bezierPoint(geometry, progress);
  const tail = bezierPoint(geometry, Math.max(0, progress - 0.055));
  ctx.save();
  const gradient = ctx.createLinearGradient(tail.x, tail.y, point.x, point.y);
  gradient.addColorStop(0, hexToRgba(particle.color, 0));
  gradient.addColorStop(1, hexToRgba(particle.color, particle.synthetic ? 0.55 : 0.45));
  ctx.beginPath();
  ctx.moveTo(tail.x, tail.y);
  ctx.lineTo(point.x, point.y);
  ctx.lineWidth = particle.size * 1.5;
  ctx.lineCap = "round";
  ctx.strokeStyle = gradient;
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(point.x, point.y, particle.size, 0, Math.PI * 2);
  ctx.fillStyle = particle.color;
  ctx.shadowColor = particle.color;
  ctx.shadowBlur = particle.synthetic ? 15 : 12;
  ctx.fill();
  ctx.restore();
}

/** 把十六进制颜色转换为带透明度的 rgba；非法值回退青色。 */
function hexToRgba(hex, alpha) {
  const normalized = String(hex || "#56dbc6").replace("#", "");
  const value = normalized.length === 3
    ? normalized.split("").map((part) => part + part).join("")
    : normalized.padEnd(6, "0").slice(0, 6);
  const number = Number.parseInt(value, 16);
  if (!Number.isFinite(number)) return `rgba(86,219,198,${alpha})`;
  const red = (number >> 16) & 255;
  const green = (number >> 8) & 255;
  const blue = number & 255;
  return `rgba(${red},${green},${blue},${alpha})`;
}

/** 绘制节点底部状态点与文字，并处理窄卡片截断。 */
function fitText(ctx, text, maxWidth) {
  const value = String(text || "");
  if (ctx.measureText(value).width <= maxWidth) return value;
  let output = value;
  while (output.length > 1 && ctx.measureText(`${output}…`).width > maxWidth) {
    output = output.slice(0, -1);
  }
  return `${output}…`;
}

/** 绘制单个节点卡片，叠加选中、悬停、聚焦和运行时轻微呼吸。 */
function drawNode(ctx, node, { focusActive, now }) {
  const live = node.live || {};
  const color = WORLD_FAMILY_COLORS[node.family] || "#93a7bb";
  const stateColor = STATE_COLORS[live.state] || "#6f8295";
  const selected = viewState.selectedId === node.id;
  const hovered = viewState.hoverId === node.id;
  const alpha = focusActive ? 1 : 0.23;
  const breathe = 0.5 + 0.5 * Math.sin(now / 1200 + node.x * 0.011 + node.y * 0.007);
  ctx.save();
  ctx.globalAlpha = alpha;

  if (selected || hovered) {
    ctx.beginPath();
    ctx.roundRect(node.x - 5, node.y - 5, node.w + 10, node.h + 10, 18);
    ctx.strokeStyle = hexToRgba(selected ? "#f7b955" : color, selected ? 0.58 : 0.32);
    ctx.lineWidth = selected ? 2 : 1.2;
    ctx.shadowColor = hexToRgba(selected ? "#f7b955" : color, 0.55);
    ctx.shadowBlur = selected ? 18 : 10;
    ctx.stroke();
    ctx.shadowBlur = 0;
  }

  ctx.beginPath();
  ctx.roundRect(node.x, node.y, node.w, node.h, 14);
  const fill = ctx.createLinearGradient(node.x, node.y, node.x + node.w, node.y + node.h);
  fill.addColorStop(0, hexToRgba(color, selected ? 0.15 : 0.09));
  fill.addColorStop(0.55, "rgba(15,22,32,0.93)");
  fill.addColorStop(1, hexToRgba(stateColor, live.state === "offline" ? 0.025 : 0.065));
  ctx.fillStyle = fill;
  ctx.fill();
  ctx.strokeStyle = hexToRgba(color, selected ? 0.53 : 0.23 + breathe * 0.05);
  ctx.lineWidth = selected ? 1.4 : 0.9;
  ctx.stroke();

  // 顶部细光条让节点在缩放后仍有稳定的族类辨识度。
  ctx.beginPath();
  ctx.moveTo(node.x + 18, node.y + 1);
  ctx.lineTo(node.x + Math.min(node.w - 18, 86), node.y + 1);
  ctx.strokeStyle = hexToRgba(color, 0.72);
  ctx.lineWidth = 2;
  ctx.lineCap = "round";
  ctx.stroke();

  const iconX = node.x + 23;
  const iconY = node.y + 25;
  ctx.beginPath();
  ctx.arc(iconX, iconY, 11.5, 0, Math.PI * 2);
  ctx.fillStyle = hexToRgba(color, 0.13);
  ctx.fill();
  ctx.strokeStyle = hexToRgba(color, 0.33);
  ctx.lineWidth = 0.8;
  ctx.stroke();
  ctx.fillStyle = color;
  ctx.font = '700 10.5px "Cascadia Code", Consolas, monospace';
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(node.icon || "·", iconX, iconY + 0.5);

  const textX = node.x + 42;
  const textWidth = node.w - 54;
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillStyle = "#eff5fb";
  ctx.font = '700 11.5px "Segoe UI", "Microsoft YaHei UI", sans-serif';
  ctx.fillText(fitText(ctx, node.title, textWidth), textX, node.y + 22);
  ctx.fillStyle = "rgba(151,170,190,0.88)";
  ctx.font = '500 8.6px "Segoe UI", "Microsoft YaHei UI", sans-serif';
  ctx.fillText(fitText(ctx, node.subtitle, textWidth), textX, node.y + 38);

  const badgeY = node.y + node.h - 15;
  ctx.beginPath();
  ctx.arc(node.x + 16, badgeY, 3.2, 0, Math.PI * 2);
  ctx.fillStyle = stateColor;
  if (live.state !== "offline" && live.state !== "absent") {
    ctx.shadowColor = stateColor;
    ctx.shadowBlur = 5 + breathe * 3;
  }
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.fillStyle = hexToRgba(stateColor, 0.95);
  ctx.font = '600 8.8px "Microsoft YaHei UI", "Segoe UI", sans-serif';
  ctx.fillText(fitText(ctx, live.badge || live.state_label || "结构节点", node.w - 34), node.x + 24, badgeY + 0.2);

  if (node.h >= 100 && Array.isArray(live.metrics) && live.metrics.length) {
    const metric = live.metrics[0];
    ctx.textAlign = "right";
    ctx.fillStyle = "rgba(165,184,203,0.68)";
    ctx.font = '500 8.2px "Cascadia Code", Consolas, monospace';
    ctx.fillText(fitText(ctx, metric, 94), node.x + node.w - 12, node.y + 17);
  }
  ctx.restore();
}

/** 绘制节点事件涟漪；坐标和节点位置在同一世界变换中。 */
function drawNodePulses(ctx, now) {
  viewState.nodePulses = viewState.nodePulses.filter((pulse) => now - pulse.started < pulse.duration);
  viewState.nodePulses.forEach((pulse) => {
    const node = viewState.nodeById.get(pulse.nodeId);
    if (!node) return;
    const progress = (now - pulse.started) / pulse.duration;
    const grow = 8 + progress * 28;
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(node.x - grow, node.y - grow, node.w + grow * 2, node.h + grow * 2, 18 + grow * 0.5);
    ctx.strokeStyle = hexToRgba(pulse.color, (1 - progress) * 0.56);
    ctx.lineWidth = 2.2 * (1 - progress) + 0.4;
    ctx.shadowColor = pulse.color;
    ctx.shadowBlur = 12 * (1 - progress);
    ctx.stroke();
    ctx.restore();
  });
}

/** 在导览模式下按节拍生成教学粒子，并明显标注为金色示意。 */
function spawnGuideParticles(now) {
  if (!viewState.guide.active) return;
  const scene = viewState.guideScenes[viewState.guide.index];
  const edges = (scene?.edges || []).filter((edgeId) => viewState.edgeById.has(edgeId));
  if (!edges.length || now - viewState.guide.lastSpawn < 310) return;
  viewState.guide.lastSpawn = now;
  const edgeId = edges[viewState.guide.edgeCursor % edges.length];
  viewState.guide.edgeCursor += 1;
  spawnParticlesForEvent({ kind: "guide", edges: [edgeId], targets: [], severity: "info" }, true);
}

/** 主绘制函数：清屏、应用 DPR/平移缩放、绘制分区、边、粒子、节点与涟漪。 */
function drawFrame(now) {
  const dt = Math.min(0.08, Math.max(0.001, (now - viewState.lastFrame) / 1000));
  viewState.lastFrame = now;
  const canvas = viewState.canvas;
  const ctx = dom.topologyCanvas.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(canvas.dpr, 0, 0, canvas.dpr, 0, 0);
  ctx.clearRect(0, 0, canvas.width, canvas.height);

  // 背景微尘是氛围层，不携带数据语义。
  ctx.save();
  for (let x = 34; x < canvas.width; x += 64) {
    for (let y = 28; y < canvas.height; y += 64) {
      const twinkle = 0.04 + 0.025 * Math.sin((x + y) * 0.013 + now / 2200);
      ctx.fillStyle = `rgba(150,185,210,${twinkle})`;
      ctx.fillRect(x, y, 1, 1);
    }
  }
  ctx.restore();

  const scale = canvas.baseScale * canvas.zoom;
  ctx.save();
  ctx.translate(canvas.width / 2 + canvas.panX, canvas.height / 2 + canvas.panY);
  ctx.scale(scale, scale);
  ctx.translate(-canvas.worldWidth / 2, -canvas.worldHeight / 2);

  drawLayerBackdrops(ctx, now);
  const active = activeTopologySets();
  const selectedNode = viewState.nodeById.get(viewState.selectedId);
  const focusNodeId = viewState.hoverId || viewState.selectedId;
  const showAllLabels = viewState.view !== "all" || viewState.guide.active;

  viewState.edges.forEach((edge) => {
    const geometry = edgeGeometry(edge);
    if (!geometry) return;
    const inScene = !active.edges || active.edges.has(edge.id);
    const selectedAdjacent = Boolean(selectedNode && (edge.source === selectedNode.id || edge.target === selectedNode.id));
    const hoverAdjacent = Boolean(viewState.hoverId && (edge.source === viewState.hoverId || edge.target === viewState.hoverId));
    const emphasis = viewState.guide.active || viewState.view !== "all" ? (inScene ? 1 : 0.15) : (selectedAdjacent || hoverAdjacent ? 0.82 : 0.4);
    drawEdge(ctx, edge, geometry, {
      active: inScene,
      emphasis,
      selectedAdjacent: selectedAdjacent || hoverAdjacent,
      showLabel: showAllLabels || selectedAdjacent || hoverAdjacent || viewState.guide.active,
    });
  });

  // 教学节拍与真实事件共用同一解析器，但 synthetic 标记决定金色和“示意”来源。
  spawnGuideParticles(now);
  viewState.particles.forEach((particle) => {
    particle.progress += dt * 1000 / particle.duration;
    drawParticle(ctx, particle);
  });
  viewState.particles = viewState.particles.filter((particle) => particle.progress < 1);

  drawNodePulses(ctx, now);
  viewState.nodes.forEach((node) => {
    const focusActive = !active.nodes || active.nodes.has(node.id);
    drawNode(ctx, node, { focusActive, now });
  });
  ctx.restore();
  requestAnimationFrame(drawFrame);
}

/** 连接 SSE；浏览器原生 EventSource 自动重连，本函数只更新显示状态。 */
function connectStream() {
  const stream = new EventSource("/api/stream");
  stream.addEventListener("open", () => {
    setConnectionState("online", "本地只读遥测已连接");
  });
  stream.addEventListener("snapshot", (event) => {
    try {
      acceptSnapshot(JSON.parse(event.data));
      setConnectionState("online", "本地只读遥测已连接");
    } catch (error) {
      console.error("无法解析遥测快照", error);
      setConnectionState("reconnecting", "快照解析失败，等待下一帧");
    }
  });
  stream.addEventListener("error", () => {
    setConnectionState("reconnecting", "连接短暂中断，正在自动重连");
  });
  window.addEventListener("beforeunload", () => stream.close(), { once: true });
}

/** 页面入口：首屏主动拉取一帧，随后建立 SSE；即使 SSE 延迟也能快速显示。 */
async function boot() {
  initializeDom();
  updateWallClock();
  setInterval(updateWallClock, 1000);
  resizeCanvas();
  if ("ResizeObserver" in window) {
    new ResizeObserver(() => resizeCanvas()).observe(dom.stageWrap);
  } else {
    window.addEventListener("resize", resizeCanvas);
  }
  try {
    const response = await fetch("/api/snapshot", { cache: "no-store" });
    if (response.ok) acceptSnapshot(await response.json());
  } catch (error) {
    console.warn("首帧请求失败，改由 SSE 重试", error);
  }
  connectStream();
  requestAnimationFrame(drawFrame);
}

boot().catch((error) => {
  console.error(error);
  const label = document.getElementById("connectionLabel");
  if (label) label.textContent = `监控界面启动失败：${error.message}`;
});
