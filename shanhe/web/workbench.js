"use strict";

const $ = id => document.getElementById(id);
const svg = $("map");
const initialView = [44, 95, 1150, 755];
const project = ([lon, lat]) => [(lon - 96) * 34, (42 - lat) * 39];
const unproject = (x, y) => [96 + x / 34, 42 - y / 39];
const roles = {coordinate: "协调智能体", historian: "史料智能体", data: "数据智能体", spatial: "空间智能体", vision: "影像智能体", code: "代码智能体", cartographer: "制图智能体", verifier: "核验智能体", synthesis: "综合智能体"};
const eventTitles = {plan: "任务计划", delegate: "子任务", model_route: "模型调度", model_usage: "模型用量", model_retry: "结构化输出重试", retrieval: "原文检索", tools_discovered: "工具发现", tool_call: "工具调用", tool_result: "工具产物", tool_failed: "工具反馈", handoff: "智能体交接", visual_inputs: "实际影像输入", crop_observed: "局部影像观察", worker_result: "智能体结果", draft: "综合草稿", verification: "独立核验", repair: "定向返工", experience: "检索已验证方法", experience_verified: "保存已核验证据的方法", stage_failed: "子任务状态", finish: "任务状态"};
const roleIcons = {coordinate: "◎", historian: "文", data: "数", spatial: "域", vision: "像", code: "算", cartographer: "图", verifier: "✓", synthesis: "合"};
const roleStatusLabels = {idle: "待调度", queued: "已计划", active: "进行中", done: "已执行", error: "需复核"};
const roleNodes = new Map();
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
let atlas, currentPhase, selectedArea, drag, selectedPlace, timer, task, stream, featured = [];
let overviewStops = [];
let activeFrame = null;
let targetView = initialView;
let cameraAnimation;
let readerRequest = 0;
let replayToken = 0;
let replayPaused = false;
let resumeReplay;
let analysisRunning = false;
let demoOnly = false;
let currentTrace, caseEvidence = {};
const stageHistory = new Map();
const roleHistory = new Map();
const replayButtons = document.querySelectorAll("[data-replay]");

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function shape(tag, attrs) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
  return element;
}

function sourceLink(url, text = "查看出处 ↗") {
  if (typeof url !== "string" || !url.startsWith("https://")) return null;
  const link = node("a", text);
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener";
  return link;
}

async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {}
    throw new Error(detail || response.status);
  }
  return response.json();
}

function row(item) {
  const result = node("article", null, "quote");
  result.append(node("small", [item.chapter || item.chapter_id, item.year || item.years?.join("、"), item.source_date_label].filter(Boolean).join(" · ")));
  result.append(node("p", item.original || item.text, "original"));
  if (item.translation) result.append(node("p", item.translation, "translation"));
  else if (item.translationStatus === "missing") result.append(node("small", "暂无来源译文"));
  const source = sourceLink(item.sourceSentenceUrl || item.source);
  if (source) result.append(source);
  return result;
}

function uniqueFeatures(features, byPlace = false) {
  const keys = new Set();
  return features.filter(feature => {
    if (feature.geometry?.type !== "Point") return false;
    const key = byPlace ? feature.geometry.coordinates.join(",") : feature.id;
    if (keys.has(key)) return false;
    keys.add(key);
    return true;
  });
}

function focusReader() {
  $("reader").scrollIntoView({behavior: "smooth", block: "start"});
}

async function openSentence(identifier) {
  const reading = $("reading");
  const request = ++readerRequest;
  $("search-summary").textContent = "";
  try {
    const result = await api("/api/sentences/" + encodeURIComponent(identifier));
    if (request !== readerRequest) return;
    reading.replaceChildren(row(result));
    focusReader();
  } catch (error) {
    if (request === readerRequest) reading.textContent = error.message;
  }
}

function pointDetails(feature) {
  stopPlayback();
  selectedPlace = feature.id;
  draw();
  const p = feature.properties || {};
  const evidence = $("map-evidence");
  const label = {diary: "游记记载", record: "年谱／旁证", context: "背景参照"}[p.evidenceType] || "游记提及 · 今地推定";
  evidence.replaceChildren(node("h3", p.placeName || feature.id), node("small", label + " · " + (p.sourceDateLabel || p.year || "日期待考")));
  if (p.chapterName || p.modernReference) evidence.append(node("p", p.chapterName || p.modernReference));
  if (p.note) evidence.append(node("p", p.note));
  if (p.chapterId && Number.isInteger(p.sentenceIndex)) {
    const button = node("button", "读对应原句", "plain");
    button.addEventListener("click", () => openSentence(p.chapterId + ":s-" + p.sentenceIndex));
    evidence.append(button);
  }
  const source = sourceLink(p.sourceSentenceUrl || p.sourceUrl);
  if (source) {
    const note = node("p");
    note.append(source);
    evidence.append(note);
  }
}

function draw() {
  if (!atlas) return;
  const scale = Math.min(targetView[2] / svg.clientWidth, targetView[3] / svg.clientHeight);
  const pointLayer = $("dots");
  const framePoints = activeFrame?.points || [];
  const frameIds = new Set(framePoints.map(feature => feature.id));
  const mentions = activeFrame ? [] : uniqueFeatures(atlas.candidates.features, true);
  const curated = activeFrame ? [] : uniqueFeatures(atlas.curated.features, true);
  const active = uniqueFeatures([...framePoints, ...featured], true);
  const foreground = new Set(active.map(feature => feature.geometry.coordinates.join(",")));
  const features = [
    ...mentions.filter(feature => !foreground.has(feature.geometry.coordinates.join(","))).map(feature => [feature, "#8ab9a9", 3.1]),
    ...curated.filter(feature => !foreground.has(feature.geometry.coordinates.join(","))).map(feature => [feature, "#fac187", 5.2]),
    ...active.map(feature => [feature, frameIds.has(feature.id) ? activeFrame.color : "#ffefd0", 6.5]),
  ];
  const marks = document.createDocumentFragment();
  const labels = document.createDocumentFragment();
  const usedLabels = [];
  const [left, top, width, height] = targetView;
  const intersects = (a, b) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
  for (const [f, fill, radius] of features) {
    const [x, y] = project(f.geometry.coordinates);
    const selected = selectedPlace === f.id;
    const labelled = radius >= 5 || selected;
    const current = frameIds.has(f.id);
    if (selected || current) {
      marks.append(shape("circle", {cx:x, cy:y, r:(radius+4.8)*scale, fill:"none", stroke:fill, "stroke-width":2*scale, class:"map-pulse"}));
    }
    const pin = shape("circle", {cx:x, cy:y, r:(selected ? radius+2.5 : radius)*scale, fill, "stroke-width":1.5*scale, class:"map-pin", "data-place":f.id});
    const placeName = f.properties?.placeName || f.id;
    pin.append(shape("title", {}));
    pin.firstChild.textContent = placeName;
    if (labelled) {
      pin.setAttribute("tabindex", "0");
      pin.setAttribute("role", "button");
      pin.setAttribute("aria-label", placeName);
      const activate = () => pointDetails(f);
      pin.addEventListener("keydown", event => {
        if (!drag && (event.key === " " || event.key === "Enter")) {
          event.preventDefault();
          activate();
        }
      });
    }
    pin.style.cursor = "pointer";
    pin.addEventListener("click", () => {
      if ($("choose-region").getAttribute("aria-pressed") === "false") pointDetails(f);
    });
    marks.append(pin);
    if (selected || current || radius >= 6.5 || f.properties?.showOverviewLabel) {
      const w = (14 * placeName.length + 5) * scale, h = 18 * scale;
      const positions = [
        [x + 11 * scale, y - 21 * scale],
        [x - w - 11 * scale, y - 21 * scale],
        [x + 11 * scale, y + 4 * scale],
      ];
      for (const [labelX, labelY] of positions) {
        const box = {x:labelX, y:labelY, w, h};
        if (labelX < left || labelX + w > left + width || labelY < top || labelY + h > top + height) continue;
        if (!selected && usedLabels.some(item => intersects(item, box))) continue;
        const text = shape("text", {x:labelX, y:labelY+14*scale, "font-size":14*scale, "stroke-width":3.3*scale, class:"map-label"});
        text.textContent = placeName;
        labels.append(text);
        usedLabels.push(box);
        break;
      }
    }
  }
  pointLayer.replaceChildren(marks, labels);
  drawRoute();
  drawScope();
}

function drawRoute() {
  const layer = $("route-lines");
  layer.replaceChildren();
  const routes = activeFrame?.routes || (!featured.length && !selectedArea ? overviewStops.flatMap(scene => scene.routes) : []);
  for (const route of routes) {
    const points = route.points.map(item => project(item.geometry.coordinates));
    if (points.length < 2) continue;
    const path = [`M${points[0]}`];
    for (let i = 1; i < points.length; i++) {
      const [x1, y1] = points[i - 1], [x2, y2] = points[i];
      const distance = Math.hypot(x2 - x1, y2 - y1);
      const bend = Math.sign(route.bend || 0) * Math.min(Math.abs(route.bend || 0), distance * .32);
      path.push(`Q${(x1 + x2) / 2},${(y1 + y2) / 2 + bend} ${x2},${y2}`);
    }
    const line = shape("path", {d:path.join(" "), class:"map-route", pathLength:100});
    line.style.setProperty("--route", route.color || activeFrame.color);
    if (route.type === "direction") line.classList.add("direction");
    if (!activeFrame) line.classList.add("overview");
    const caption = shape("title", {});
    caption.textContent = route.type === "direction" ? "归程方向示意" : "游记节点之间的示意线";
    line.append(caption);
    layer.append(line);
  }
}

function drawScope() {
  const bounds = drag?.bbox || selectedArea;
  $("scope").replaceChildren();
  if (bounds) {
    const scale = Math.min(targetView[2] / svg.clientWidth, targetView[3] / svg.clientHeight);
    const [left, top] = project([bounds[0], bounds[3]]);
    const [right, bottom] = project([bounds[2], bounds[1]]);
    $("scope").append(shape("rect", {x:left, y:top, width:right-left, height:bottom-top, fill:"#8dddba33", stroke:"#a6f7d4", "stroke-width":2.5*scale, "stroke-dasharray":8*scale, "pointer-events":"none"}));
  }
}

function moveView(view, animated = false) {
  cancelAnimationFrame(cameraAnimation);
  const start = svg.getAttribute("viewBox").split(/\s+/).map(Number);
  targetView = view;
  if (!animated || reduceMotion.matches) {
    svg.setAttribute("viewBox", view.join(" "));
    return;
  }
  const startTime = performance.now();
  function advance(now) {
    const progress = Math.min(1, (now - startTime) / 710);
    const fraction = progress * progress * (3 - 2 * progress);
    const next = view.map((value, i) => start[i] + (value - start[i]) * fraction);
    svg.setAttribute("viewBox", next.join(" "));
    if (progress < 1) cameraAnimation = requestAnimationFrame(advance);
  }
  cameraAnimation = requestAnimationFrame(advance);
}

function fit(features, animated = true, minimumWidth = 68) {
  const coords = features.filter(f => f.geometry?.type === "Point").map(f => project(f.geometry.coordinates));
  if (!coords.length) return draw();
  const xs = coords.map(p => p[0]), ys = coords.map(p => p[1]);
  const left = Math.min(...xs), right = Math.max(...xs), top = Math.min(...ys), bottom = Math.max(...ys);
  const aspectRatio = svg.clientWidth / svg.clientHeight || 1.5;
  const width = Math.max((right - left) * 1.58 + 17, ((bottom - top) * 1.75 + 16) * aspectRatio, minimumWidth);
  const height = width / aspectRatio;
  moveView([(left + right - width) / 2, (top + bottom - height) / 2, width, height], animated);
  draw();
}

function fitRegion(bounds) {
  const corners = [[bounds[0], bounds[1]], [bounds[2], bounds[3]]].map(coordinates => ({geometry:{type:"Point", coordinates}}));
  fit(corners, true, 22);
}

function showResearchScene(title) {
  $("map-story").style.setProperty("--chapter", "#94d3bd");
  $("map-story-title").textContent = title;
  $("map-story-date").textContent = "案例研究区";
  $("map-story").hidden = false;
}

function stopPlayback() {
  clearInterval(timer);
  timer = null;
  $("play").textContent = "▶ 播放";
  $("play").setAttribute("aria-pressed", "false");
}

function syncControls() {
  const count = currentPhase ? currentPhase.frames.length - 1 : overviewStops.length;
  $("day").max = Math.max(0, count);
  $("day").disabled = count < 1;
  $("play").disabled = count < 1;
  $("day").setAttribute("aria-label", currentPhase ? "游记日序" : "行旅阶段");
}

function diaryScene(index) {
  const frame = currentPhase.frames[index];
  if (!frame) return null;
  const points = frame.pointIds.map(id => atlas.byId.get(id)).filter(Boolean);
  const chapter = points[0]?.properties.chapterId;
  const route = [];
  for (let i = index; i >= Math.max(0, index - 4); i--) {
    const day = currentPhase.frames[i];
    const point = atlas.byId.get(day.pointIds[0]);
    if (day.datePrecision !== "day" || point?.properties.chapterId !== chapter) break;
    route.unshift(point);
  }
  return {
    title: points[0]?.properties.chapterName || currentPhase.name,
    dates: frame.dateLabel || "这段原文没有注明日期",
    intro: uniqueFeatures(points, true).map(point => point.properties.placeName).join("、"),
    note: frame.datePrecision === "day" ? "" : "日期随原文标示。",
    points, routes: [{points: route}], color: "#f4c787",
  };
}

function displayScene() {
  if (!atlas) return;
  const index = Number($("day").value);
  activeFrame = currentPhase ? diaryScene(index) : overviewStops[index - 1] || null;
  selectedPlace = null;
  const evidence = $("map-evidence");
  $("map-story").hidden = !activeFrame;
  $("journey-stops").querySelectorAll("button").forEach((button, step) => {
    if (!currentPhase && step === index - 1) button.setAttribute("aria-current", "step");
    else button.removeAttribute("aria-current");
  });
  $("day-label").textContent = activeFrame?.dates || "全卷总览";
  $("day").setAttribute("aria-valuetext", activeFrame?.dates || "全卷总览");
  if (!activeFrame) {
    evidence.replaceChildren(node("h3", "地点与史料"), node("p", "点击地图标记可查看相关记载和出处。"));
    moveView(initialView, true);
    draw();
    return;
  }
  const {tab, title, dates, intro, points, routes, color, note} = activeFrame;
  $("map-story").style.setProperty("--chapter", color);
  $("map-story-title").textContent = tab || title;
  $("map-story-date").textContent = dates;
  evidence.replaceChildren(node("h3", title));
  if (intro) evidence.append(node("p", intro));
  if (note) evidence.append(node("small", note));
  const choices = uniqueFeatures(points, true).slice(0, currentPhase ? 5 : 10);
  if (choices.length) {
    const locations = node("div", null, "location-links");
    for (const feature of choices) {
      const button = node("button", feature.properties.placeName, "reference");
      button.type = "button";
      button.addEventListener("click", () => pointDetails(feature));
      locations.append(button);
    }
    evidence.append(locations);
    const visible = currentPhase ? [...points, ...routes.flatMap(route => route.points.slice(-2))] : points;
    fit(visible, true, currentPhase ? 104 : 290);
  } else {
    moveView(initialView, true);
    draw();
  }
}

function clearMapScene() {
  stopPlayback();
  currentPhase = null;
  activeFrame = null;
  selectedPlace = null;
  $("phase").value = "";
  $("day").value = 0;
  $("day-label").textContent = "全卷总览";
  $("day").setAttribute("aria-valuetext", "全卷总览");
  $("map-story").hidden = true;
  $("journey-stops").querySelector("[aria-current]")?.removeAttribute("aria-current");
  $("map-evidence").replaceChildren(node("h3", "地点与史料"), node("p", "点击地图标记可查看相关记载和出处。"));
  syncControls();
}

$("phase").addEventListener("change", () => {
  stopPlayback();
  currentPhase = atlas?.playback.phases.find(phase => phase.id === $("phase").value);
  $("day").value = 0;
  featured = [];
  selectedArea = null;
  syncControls();
  displayScene();
});
$("day").addEventListener("input", () => {
  stopPlayback();
  featured = [];
  selectedArea = null;
  displayScene();
});
$("play").addEventListener("click", () => {
  if (timer) return stopPlayback();
  if (!atlas) return;
  featured = [];
  selectedArea = null;
  const last = Number($("day").max);
  const first = currentPhase ? 0 : 1;
  const index = Number($("day").value);
  if (index >= last || index < first) $("day").value = first;
  $("play").textContent = "Ⅱ 暂停";
  $("play").setAttribute("aria-pressed", "true");
  timer = setInterval(() => {
    if (Number($("day").value) >= last) return stopPlayback();
    $("day").stepUp();
    displayScene();
  }, currentPhase ? 1370 : 2800);
  displayScene();
});
$("show-all").addEventListener("click", () => {
  clearMapScene();
  featured = [];
  selectedArea = null;
  $("imagery-preview").hidden = true;
  displayScene();
});
$("choose-region").addEventListener("click", () => {
  stopPlayback();
  moveView(targetView);
  const selecting = svg.classList.toggle("selecting");
  $("choose-region").setAttribute("aria-pressed", String(selecting));
});

function pointerLocation(event) {
  const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(svg.getScreenCTM().inverse());
  return unproject(point.x, point.y);
}

svg.addEventListener("pointerdown", event => {
  if (!svg.classList.contains("selecting")) return;
  drag = {start: pointerLocation(event)};
  svg.setPointerCapture(event.pointerId);
});
svg.addEventListener("pointermove", event => {
  if (!drag) return;
  const [x, y] = pointerLocation(event);
  const [sx, sy] = drag.start;
  drag.bbox = [Math.min(x, sx), Math.min(y, sy), Math.max(x, sx), Math.max(y, sy)].map(n => Number(n.toFixed(5)));
  drawScope();
});
function stopRegion(event) {
  if (!drag) return;
  const bounds = drag.bbox;
  if (event.type === "pointerup" && bounds && bounds[2] - bounds[0] > .005 && bounds[3] - bounds[1] > .005) {
    selectedArea = bounds;
    $("map-evidence").replaceChildren(node("h3", "图上研究区"), node("p", bounds.join("，")), node("p", "运行分析时使用此范围。"));
  }
  drag = null;
  svg.classList.remove("selecting");
  $("choose-region").setAttribute("aria-pressed", "false");
  draw();
}
svg.addEventListener("pointerup", stopRegion);
svg.addEventListener("pointercancel", stopRegion);

$("text-search").addEventListener("submit", async event => {
  event.preventDefault();
  const reading = $("reading");
  const query = $("query").value.trim();
  if (!query) {
    $("search-summary").textContent = "请输入地名、篇章或原句。";
    return;
  }
  const request = ++readerRequest;
  $("search-summary").textContent = "正在检索…";
  reading.replaceChildren();
  try {
    const result = await api("/api/search?q=" + encodeURIComponent(query));
    if (request !== readerRequest) return;
    const locations = uniqueFeatures(result.hits.flatMap(item => item.locations || []), true);
    $("search-summary").textContent = result.hits.length ? `“${query}” · 显示 ${result.hits.length} 条结果` : `“${query}” · 未找到对应原文`;
    reading.replaceChildren(...result.hits.map(item => {
      const entry = row(item);
      for (const feature of uniqueFeatures(item.locations || [], true).slice(0, 4)) {
        const button = node("button", "定位 " + feature.properties.placeName, "reference");
        button.type = "button";
        button.addEventListener("click", () => {
          clearMapScene();
          featured = [feature];
          fit(featured);
          pointDetails(feature);
          $("atlas").scrollIntoView({behavior: "smooth", block: "start"});
        });
        entry.append(button);
      }
      return entry;
    }));
    clearMapScene();
    featured = locations;
    if (featured.length) fit(featured);
    else displayScene();
  } catch (error) {
    if (request === readerRequest) $("search-summary").textContent = error.message;
  }
});

$("chapter").addEventListener("change", async () => {
  const request = ++readerRequest;
  $("search-summary").textContent = "";
  const reading = $("reading");
  if (!$("chapter").value) return reading.replaceChildren();
  reading.textContent = "正在载入篇章…";
  try {
    const items = await api("/api/chapters/" + encodeURIComponent($("chapter").value));
    if (request === readerRequest) reading.replaceChildren(...items.map(row));
  } catch (error) {
    if (request === readerRequest) reading.textContent = error.message;
  }
});

$("guilin").addEventListener("click", () => {
  $("prompt").value = "比较《粤西游日记》里七星岩、栖霞洞的原文和现代桂林地形。用 DEM 和卫星影像解释七星岩一带的坡度，区分游记证据与现代地貌。请用代码智能体生成可复算计算并核验坐标和 NoData。";
  clearMapScene();
  selectedArea = [110.19, 25.20, 110.35, 25.34];
  featured = atlas?.curated.features.filter(feature => feature.id === "guilin") || [];
  fitRegion(selectedArea);
  showResearchScene("桂林岩溶");
  $("map-evidence").replaceChildren(node("h3", "桂林岩溶"), node("p", "七星岩一带 · 研究区已选定"));
  $("atlas").scrollIntoView({behavior: "smooth", block: "start"});
});
$("huangshan").addEventListener("click", async () => {
  $("prompt").value = "离线对读徐霞客两次黄山考察，标出两篇游记对应的原文、日期和地点。";
  clearMapScene();
  selectedArea = null;
  const chapterIds = ["huangshan", "huangshan-2"];
  if (atlas) {
    featured = atlas.candidates.features.filter(f => chapterIds.includes(f.properties.chapterId));
    fit(featured);
  }
  const request = ++readerRequest;
  const reading = $("reading");
  $("search-summary").textContent = "";
  reading.textContent = "正在载入两篇游记…";
  try {
    const groups = await Promise.all(chapterIds.map(id => api("/api/chapters/" + id)));
    if (request !== readerRequest) return;
    reading.replaceChildren(...groups.map(items => {
      const detail = node("details");
      detail.open = true;
      detail.append(node("summary", items[0].chapter + " · " + (items[0].year || "")), ...items.map(row));
      return detail;
    }));
    focusReader();
  } catch (error) {
    if (request === readerRequest) reading.textContent = error.message;
  }
});

function showStatus(text, error = false) {
  $("run-status").textContent = text;
  $("run-status").classList.toggle("error", error);
}

function showEvidence(item) {
  const assetId = item.asset_id || item.data?.preview_id || item.data?.image_asset_id || item.data?.artifact_id || item.data?.asset_id;
  if (assetId) showImagery(assetId, item.tool || item.title || imageryName(assetId));
  if (item.sentence_ids?.length) {
    openSentence(item.sentence_ids[0]);
  } else if (item.id?.includes(":s-")) {
    openSentence(item.id);
  } else if (item.text && !assetId) {
    readerRequest++;
    $("search-summary").textContent = "";
    $("reading").replaceChildren(row(item));
    focusReader();
  }
  if (item.locations?.length) {
    clearMapScene();
    featured = uniqueFeatures(item.locations, true);
    fit(featured);
  }
  if (item.data) {
    const panel = $("map-evidence");
    panel.replaceChildren(node("h3", item.tool), node("pre", JSON.stringify(item.data, null, 2).slice(0, 4500)));
    const asset = item.data.image_asset_id || item.data.artifact_id || item.data.asset_id || item.data.id;
    if (typeof asset === "string" && /^[\w-]+$/.test(asset)) {
      const image = node("img");
      image.alt = "工具产物 " + asset;
      image.addEventListener("error", () => image.remove());
      image.src = "/api/artifacts/" + encodeURIComponent(asset);
      panel.prepend(image);
    }
    $("atlas").scrollIntoView({behavior: "smooth", block: "nearest"});
  }
}

function imageryName(id) {
  if (id.includes("sentinel")) return "Sentinel‑2 真彩色";
  if (id.includes("hillshade")) return "DEM 地形晕渲";
  if (id.includes("dem")) return "DEM 高程预览";
  return "分析影像";
}

function showImagery(identifier, label) {
  if (typeof identifier !== "string" || !/^[a-z0-9:_-]+$/i.test(identifier)) return;
  $("imagery-caption").textContent = label;
  $("imagery-image").alt = label;
  $("imagery-image").src = "/api/artifacts/" + encodeURIComponent(identifier);
  $("imagery-preview").hidden = false;
}

$("imagery-close").addEventListener("click", () => { $("imagery-preview").hidden = true; });
$("imagery-image").addEventListener("error", () => { $("imagery-preview").hidden = true; });

function render(report) {
  const target = $("report");
  target.replaceChildren(node("h3", report.report.title));
  for (const claim of report.report.claims) {
    const article = node("article", null, "claim");
    article.append(node("p", claim.text));
    for (const id of claim.sources) {
      const item = report.evidence[id];
      if (!item) continue;
      const button = node("button", evidenceLabel(item, id), "reference");
      button.addEventListener("click", () => showEvidence(item));
      article.append(button);
    }
    target.append(article);
  }
  if (!report.report.claims.length) {
    for (const [id, item] of Object.entries(report.evidence).slice(0, 10)) {
      const button = node("button", evidenceLabel(item, id), "reference");
      button.addEventListener("click", () => showEvidence(item));
      target.append(button);
    }
  }
  if (report.report.gaps.length) {
    const details = node("details");
    details.append(node("summary", "证据与分析限制"));
    const list = node("ul");
    list.append(...report.report.gaps.map(gap => node("li", gap)));
    details.append(list);
    target.append(details);
  }
  featured = uniqueFeatures(report.locations.features, true);
  if (selectedArea) fitRegion(selectedArea);
  else fit(featured);
}

function evidenceLabel(item, id) {
  return item.tool || item.chapter || item.title || item.text || (item.asset_id ? imageryName(item.asset_id) : id);
}

function eventRow(event) {
  const data = event.data || {};
  const role = roles[data.agent] || (data.sender ? [roles[data.sender], roles[data.receiver || data.role]].filter(Boolean).join(" → ") : "");
  const title = [event.title || eventTitles[event.type] || event.type, role, data.tool || data.goal || data.detail].filter(Boolean).join(" · ");
  const details = node("details");
  details.append(node("summary", title), node("pre", JSON.stringify(data, null, 2)));
  const entry = node("li");
  entry.append(details);
  $("events").append(entry);
  $("events").scrollTop = $("events").scrollHeight;
  $("trace-count").textContent = "(" + $("events").children.length + ")";
  if (data.agent && ["plan", "retrieval", "tool_result", "worker_result", "draft", "verification"].includes(event.type)) {
    roleHistory.set(data.agent, {event, data, details});
    const marker = roleNodes.get(data.agent);
    if (marker) marker.disabled = false;
  }
  updateEvidenceFlow(event, data, details);
  updateRoleFlow(event, data);
  if (event.type !== "finish" && !event.replayed) showStatus(title);
}

const evidenceStages = {
  plan: "plan", delegate: "plan", retrieval: "retrieval", experience: "retrieval",
  tools_discovered: "tools", tool_call: "tools", tool_result: "tools", visual_inputs: "tools", crop_observed: "tools",
  verification: "review", repair: "review", tool_failed: "review",
};

function updateEvidenceFlow(event, data, details) {
  const stage = evidenceStages[event.type];
  if (!stage && event.type !== "handoff") return;
  if (stage) {
    stageHistory.set(stage, {event, data, details});
    $("rag-stages").querySelector(`[data-stage="${stage}"]`).disabled = false;
  }
  displayEvent(event, data, details);
}

function displayEvent(event, data, details) {
  const stage = evidenceStages[event.type];
  if (stage) {
    for (const marker of $("rag-stages").querySelectorAll("button")) {
      if (marker.dataset.stage === stage) marker.setAttribute("aria-current", "step");
      else marker.removeAttribute("aria-current");
    }
  }
  const note = event.detail || data.note || data.summary || data.goal;
  if (note) $("handoff-line").textContent = note;
  currentTrace = details;
  $("inspect-event").hidden = false;
  const role = roles[data.agent] || [roles[data.sender], roles[data.receiver || data.role]].filter(Boolean).join(" → ");
  const type = event.title || eventTitles[event.type];
  const query = data.query || data.args?.query || data.args?.q || data.params?.query || data.parameters?.query;
  const modes = [["dense", "稠密"], ["spatial", "空间"], ["temporal", "时间"], ["graph", "图谱"], ["visual", "图文"]]
    .filter(([key]) => data.mode?.[key]).map(([, label]) => label);
  const ids = [...new Set([...(data.evidence_ids || []), ...(data.evidence_id ? [data.evidence_id] : []), ...(data.input_ids || [])])];
  const panel = $("event-evidence");
  panel.replaceChildren(node("strong", [role, type].filter(Boolean).join(" · ")));
  if (typeof query === "string" && query) panel.append(node("p", "查询词　" + query));
  if (modes.length) panel.append(node("p", "检索条件　" + modes.join("、")));
  if (data.tool) panel.append(node("code", data.tool));
  const edgeCount = data.edge_count || data.edges?.length;
  if (edgeCount) panel.append(node("p", `图谱返回 ${edgeCount} 条关联`));
  const upstream = [...new Set((data.input_ids || []).map(id => roles[caseEvidence[id]?.agent]).filter(Boolean))];
  if (upstream.length) panel.append(node("p", "接收来自" + upstream.join("、") + "的证据"));
  if (ids.length) panel.append(node("p", `关联 ${ids.length} 条证据`));
  if (typeof data.measurement?.mean === "number" && data.measurement.unit === "degrees") {
    const measured = data.measurement;
    panel.append(node("p", `平均坡度 ${measured.mean.toFixed(4)}° · 有效像元 ${measured.valid_pixels.toLocaleString("zh-CN")} · ${measured.analysis_crs}`));
  }
  for (const id of ids.slice(0, 3)) {
    const item = caseEvidence[id];
    const relation = data.edges?.find(edge => edge.from === id && edge.relation === "contains");
    const sentence = /:s-\d+$/.test(id) ? id : relation?.to;
    if (item || sentence) {
      const link = node("button", item ? evidenceLabel(item, id) : id, "reference");
      link.type = "button";
      link.addEventListener("click", () => {
        if (!$("replay-pause").hidden) setReplayPaused(true);
        if (item) showEvidence(item);
        else openSentence(sentence);
      });
      panel.append(link);
    } else {
      panel.append(node("code", id));
    }
  }
  panel.hidden = false;
}

$("rag-stages").addEventListener("click", event => {
  const entry = stageHistory.get(event.target.dataset.stage);
  if (!entry) return;
  if (!$("replay-pause").hidden) setReplayPaused(true);
  displayEvent(entry.event, entry.data, entry.details);
});
$("inspect-event").addEventListener("click", () => {
  if (!currentTrace) return;
  if (!$("replay-pause").hidden) setReplayPaused(true);
  $("trace").open = true;
  currentTrace.open = true;
  currentTrace.scrollIntoView({behavior: "smooth", block: "center"});
});

function flowStatus(label, state) {
  const status = $("flow-state");
  status.textContent = label;
  status.dataset.state = state;
}

function markRole(role, state) {
  const label = roles[role];
  const marker = roleNodes.get(role);
  if (!marker) return;
  marker.dataset.state = state;
  marker.title = label + " · " + roleStatusLabels[state];
  marker.setAttribute("aria-label", marker.title);
  marker.querySelector(".role-status").textContent = roleStatusLabels[state];
}

function updateRoleFlow(event, data) {
  const role = data.agent || event.agent;
  if (event.type === "plan") {
    markRole("coordinate", "done");
    for (const task of data.tasks || []) markRole(task.role, "queued");
  } else if (["delegate", "tool_call", "model_usage", "visual_inputs", "retrieval"].includes(event.type)) {
    markRole(role, "active");
  } else if (["worker_result", "crop_observed", "draft"].includes(event.type) || (event.replayed && ["tool_result", "finish"].includes(event.type))) {
    markRole(role, "done");
  } else if (event.type === "verification") {
    markRole("verifier", data.comments?.length ? "error" : "done");
  } else if (event.type === "stage_failed" || (event.replayed && event.type === "tool_failed")) {
    markRole(role, "error");
  }
  if (event.type === "handoff" || event.type === "repair") {
    const sender = roles[data.sender] || "";
    const receiver = roles[data.receiver || data.role] || "";
    $("handoff-line").textContent = [sender && receiver ? sender + " → " + receiver : sender || receiver, data.goal || event.detail].filter(Boolean).join(" · ");
    markRole(data.receiver || data.role, "queued");
  } else if (event.detail || data.note || data.summary) {
    $("handoff-line").textContent = event.detail || data.note || data.summary;
  }
  if (data.asset_id && ["tool_result", "visual_inputs"].includes(event.type)) {
    showImagery(data.asset_id, imageryName(data.asset_id));
  }
}

function resetFlow() {
  for (const [role, marker] of roleNodes) {
    markRole(role, "idle");
    marker.disabled = true;
  }
  $("events").replaceChildren();
  $("trace-count").textContent = "";
  $("report").replaceChildren();
  $("imagery-preview").hidden = true;
  $("replay-progress").hidden = true;
  $("replay-pause").hidden = true;
  setReplayPaused(false);
  $("event-evidence").hidden = true;
  $("inspect-event").hidden = true;
  $("rag-stages").querySelector("[aria-current]")?.removeAttribute("aria-current");
  $("rag-stages").querySelectorAll("button").forEach(button => { button.disabled = true; });
  stageHistory.clear();
  roleHistory.clear();
  currentTrace = null;
  caseEvidence = {};
  $("handoff-line").textContent = "等待实际任务接力。";
}

function setBusy(busy, mode) {
  analysisRunning = busy;
  $("start").disabled = busy || demoOnly;
  for (const button of replayButtons) button.disabled = busy;
  $("cancel").hidden = !busy;
  $("cancel").textContent = mode === "replay" ? "结束回放" : "取消";
}

function setReplayPaused(paused) {
  replayPaused = paused;
  const control = $("replay-pause");
  control.textContent = paused ? "继续回放" : "暂停回放";
  control.setAttribute("aria-pressed", String(paused));
  if (!paused && resumeReplay) {
    resumeReplay();
    resumeReplay = null;
  }
}

$("replay-pause").addEventListener("click", () => setReplayPaused(!replayPaused));

async function replayCase(caseId) {
  if (analysisRunning) return;
  const token = ++replayToken;
  task = null;
  setBusy(true, "replay");
  resetFlow();
  flowStatus("实测回放", "replay");
  $("trace").open = false;
  showStatus("正在载入本地实测记录…");
  try {
    const replays = await api("/web/demo-replays.json");
    const recorded = replays[caseId];
    if (!recorded?.steps?.length || !recorded.report) throw new Error("该案例的实测记录暂不可用。");
    if (token !== replayToken) return;
    caseEvidence = recorded.report.evidence;
    clearMapScene();
    selectedArea = Array.isArray(recorded.region) && recorded.region.length === 4 ? recorded.region : null;
    featured = uniqueFeatures(recorded.report.locations.features, true);
    if (selectedArea) {
      fitRegion(selectedArea);
      showResearchScene(recorded.title);
    } else {
      fit(featured);
    }
    $("map-evidence").replaceChildren(node("h3", recorded.title), node("p", recorded.description));
    $("handoff-line").textContent = recorded.description || recorded.title;
    $("replay-progress").hidden = false;
    $("replay-pause").hidden = false;
    $("replay-meter").max = recorded.steps.length;
    $("replay-meter").value = 0;
    $("replay-step").textContent = `0 / ${recorded.steps.length}`;
    for (const [index, step] of recorded.steps.entries()) {
      await new Promise(resolve => setTimeout(resolve, 1120));
      while (replayPaused && token === replayToken) await new Promise(resolve => { resumeReplay = resolve; });
      if (token !== replayToken) return;
      eventRow({...step, replayed:true, type:step.type || "worker_result", data:{agent:step.agent, detail:step.detail, ...step.data}});
      $("run-status").textContent = step.title || eventTitles[step.type];
      $("replay-meter").value = index + 1;
      $("replay-step").textContent = `${index + 1} / ${recorded.steps.length}`;
    }
    render(recorded.report);
    const partial = Boolean(recorded.partial || !recorded.report.report.claims?.length);
    flowStatus(partial ? "部分实测证据" : "回放完成", partial ? "partial" : "completed");
    showStatus(partial ? "回放完成 · 可查看已有证据" : "实测回放完成");
  } catch (error) {
    if (token !== replayToken) return;
    flowStatus("回放不可用", "failed");
    showStatus(error.message, true);
  } finally {
    if (token === replayToken) {
      $("replay-pause").hidden = true;
      setBusy(false);
    }
  }
}

for (const button of replayButtons) {
  button.addEventListener("click", () => replayCase(button.dataset.replay));
}
$("upload").addEventListener("change", () => {
  $("attachment-name").textContent = $("upload").files[0]?.name || "";
});

function uploadBase64(file) {
  if (!file) return Promise.resolve(null);
  if (file.size > 6_000_000) return Promise.reject(new Error("图片需小于 6 MB。"));
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

$("run-form").addEventListener("submit", async event => {
  event.preventDefault();
  const prompt = $("prompt").value.trim();
  if (!prompt || analysisRunning) return;
  stopPlayback();
  setBusy(true, "live");
  resetFlow();
  flowStatus("正在运行", "running");
  markRole("coordinate", "active");
  $("trace").open = false;
  showStatus("排队等待本地模型…");
  try {
    const request = {prompt, bbox: selectedArea || null, image_base64: await uploadBase64($("upload").files[0])};
    task = await api("/api/runs", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(request)});
    const runId = task.id;
    stream = new EventSource("/api/runs/" + runId + "/events");
    stream.onmessage = async update => {
      const event = JSON.parse(update.data);
      eventRow(event);
      if (event.type !== "finish") return;
      stream.close();
      try {
        const run = await api("/api/runs/" + runId);
        if (run.status === "completed" || run.status === "partial") {
          flowStatus(run.status === "partial" ? "部分证据" : "分析完成", run.status);
          showStatus((run.status === "partial" ? "已收集部分证据 · " : "分析完成 · ") + run.result.model);
          render(run.result);
        } else {
          flowStatus(run.status === "cancelled" ? "已取消" : "分析中断", run.status);
          showStatus(run.result?.detail || run.status, run.status === "failed");
        }
      } catch (error) {
        flowStatus("连接中断", "failed");
        showStatus(error.message, true);
      } finally {
        setBusy(false);
      }
    };
    stream.onerror = () => showStatus("连接中断，正在重连…");
  } catch (error) {
    setBusy(false);
    flowStatus("分析中断", "failed");
    showStatus(error.message, true);
  }
});

$("cancel").addEventListener("click", async () => {
  if ($("flow-state").dataset.state === "replay") {
    replayToken++;
    setReplayPaused(false);
    $("replay-pause").hidden = true;
    setBusy(false);
    flowStatus("已停止回放", "cancelled");
    showStatus("");
    return;
  }
  if (!task) return;
  try {
    await api("/api/runs/" + task.id + "/cancel", {method:"POST"});
    showStatus("正在取消…");
  } catch (error) {
    showStatus(error.message, true);
  }
});

function initialize() {
  for (const [role, label] of Object.entries(roles)) {
    const roleNode = node("button", null, "role-node");
    roleNode.type = "button";
    roleNode.disabled = true;
    roleNode.dataset.role = role;
    const copy = node("span", null, "role-copy");
    copy.append(node("strong", label), node("small", "", "role-status"));
    roleNode.append(node("span", roleIcons[role], "role-icon"), copy);
    roleNode.addEventListener("click", () => {
      const entry = roleHistory.get(role);
      if (!entry) return;
      if (!$("replay-pause").hidden) setReplayPaused(true);
      displayEvent(entry.event, entry.data, entry.details);
    });
    $("role-flow").append(roleNode);
    roleNodes.set(role, roleNode);
    markRole(role, "idle");
  }
  if (typeof BASEMAP !== "undefined") {
    for (const [key, fill, stroke] of [["land","#34524a","#77958a"],["lakes","#153f4a","#6d978e"],["rivers","none","#5e8d84"]]) {
      if (typeof BASEMAP[key] === "string") $("terrain").append(shape("path", {d:BASEMAP[key], fill, stroke, "stroke-width":1.2, "fill-rule":"evenodd", "vector-effect":"non-scaling-stroke"}));
    }
  }
  api("/api/map").then(value => {
    atlas = value;
    atlas.byId = new Map(atlas.candidates.features.map(item => [item.id, item]));
    const curatedById = new Map(atlas.curated.features.map(item => [item.id, item]));
    if (typeof CHAPTERS !== "undefined" && typeof ROUTES !== "undefined") {
      overviewStops = CHAPTERS.slice(1).map(chapter => ({
        ...chapter,
        color: chapter.color || "#f0d2a1",
        points: atlas.curated.features.filter(feature => feature.properties.phaseId === chapter.id),
        routes: ROUTES.filter(route => route.phase === chapter.id).map(route => ({
          ...route,
          color: chapter.color,
          points: route.stops.map(id => curatedById.get(id)).filter(Boolean),
        })),
      }));
      for (const [index, chapter] of overviewStops.entries()) {
        const button = node("button", null, "journey-stop");
        button.type = "button";
        button.append(node("span", chapter.stamp), node("strong", chapter.tab));
        button.addEventListener("click", () => {
          clearMapScene();
          featured = [];
          selectedArea = null;
          $("day").value = index + 1;
          displayScene();
        });
        $("journey-stops").append(button);
      }
    }
    for (const phase of atlas.playback.phases) {
      const option = node("option", phase.name);
      option.value = phase.id;
      $("phase").append(option);
    }
    syncControls();
    draw();
  }).catch(error => {$("map-evidence").textContent = error.message;});
  api("/api/chapters").then(chapters => {
    for (const chapter of chapters) {
      const option = node("option", chapter.title || chapter.chapter);
      option.value = chapter.chapterId;
      $("chapter").append(option);
    }
  }).catch(error => {$("reading").textContent = error.message;});
  api("/api/health").then(status => {
    demoOnly = Boolean(status.demo_only);
    $("start").disabled = analysisRunning || demoOnly;
    if (demoOnly) {
      $("health").textContent = "演示模式 · 未接入模型 · 可播放路线、查原文和查看实测回放";
    } else {
      $("health").textContent = status.model_available ? "本地模型就绪 · " + status.model + (status.adapter_ready ? " · 4B adapter 可加载" : "") : "史料与地图可用 · 启动本地模型后运行分析";
    }
  }).catch(() => {$("health").textContent = "本地服务连接失败";});
  new ResizeObserver(draw).observe(svg);
}

initialize();
