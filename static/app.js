const fileInput = document.querySelector("#file-input");
const dropZone = document.querySelector("#drop-zone");
const filePanel = document.querySelector("#file-panel");
const fileName = document.querySelector("#file-name");
const fileSize = document.querySelector("#file-size");
const compressButton = document.querySelector("#compress-button");
const downloadButton = document.querySelector("#download-button");
const downloadLabel = document.querySelector("#download-label");
const saveMessage = document.querySelector("#save-message");
const desktopMode = new URLSearchParams(window.location.search).get("desktop") === "1";

const views = {
  idle: document.querySelector("#idle-view"),
  progress: document.querySelector("#progress-view"),
  result: document.querySelector("#result-view"),
  error: document.querySelector("#error-view"),
};

const presetRules = {
  clear: { ratio: 0.36, maxBytes: 20_000_000 },
  balanced: { ratio: 0.18 },
  extreme: { ratio: 0.07, maxBytes: 1_950_000 },
};

const presetLabels = {
  clear: "清晰压缩",
  balanced: "均衡压缩",
  extreme: "极致压缩",
};

let selectedFile = null;
let selectedPreset = "clear";
let pollTimer = null;
let completedJobId = null;

function defaultDownloadLabel() {
  return desktopMode ? "选择保存位置" : "下载压缩后的 PDF";
}

function getDesktopApi() {
  const api = window.pywebview?.api;
  return typeof api?.save_pdf === "function" ? api : null;
}

function waitForDesktopApi(timeoutMs = 5000) {
  const availableApi = getDesktopApi();
  if (availableApi) return Promise.resolve(availableApi);

  return new Promise((resolve, reject) => {
    const startedAt = Date.now();
    let timerId = null;
    let settled = false;

    const finish = (api, error) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timerId);
      window.removeEventListener("pywebviewready", check);
      if (api) resolve(api);
      else reject(error);
    };

    const check = () => {
      const api = getDesktopApi();
      if (api) return finish(api);
      if (Date.now() - startedAt >= timeoutMs) {
        return finish(null, new Error("桌面保存组件尚未准备好。"));
      }
      window.clearTimeout(timerId);
      timerId = window.setTimeout(check, 50);
    };

    window.addEventListener("pywebviewready", check);
    check();
  });
}

if (desktopMode) {
  document.documentElement.dataset.desktop = "true";
  document.querySelector(".brand").href = "/?desktop=1";
}

function showView(name) {
  Object.entries(views).forEach(([key, element]) => {
    element.classList.toggle("active", key === name);
  });
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1000) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes;
  let index = -1;
  do {
    value /= 1000;
    index += 1;
  } while (value >= 1000 && index < units.length - 1);
  return `${value.toFixed(value >= 100 ? 0 : value >= 10 ? 1 : 2)} ${units[index]}`;
}

function estimatedBytes(size, preset) {
  const rule = presetRules[preset];
  let target = Math.max(120_000, Math.round(size * rule.ratio));
  if (rule.maxBytes) target = Math.min(target, rule.maxBytes);
  return Math.min(size, target);
}

function formatTarget(bytes, preset) {
  const prefix = bytes === presetRules[preset].maxBytes ? "≤" : "约";
  return `${prefix} ${formatBytes(bytes)}`;
}

function updateEstimates() {
  if (!selectedFile) return;
  for (const preset of ["clear", "balanced"]) {
    const target = estimatedBytes(selectedFile.size, preset);
    document.querySelector(`#estimate-${preset}`).textContent = formatTarget(target, preset);
  }
  const extreme = estimatedBytes(selectedFile.size, "extreme");
  document.querySelector("#estimate-extreme").textContent = selectedFile.size > 1_950_000
    ? `≤ ${formatBytes(1_950_000)}`
    : `约 ${formatBytes(extreme)}`;
}

function chooseFile(event) {
  event?.stopPropagation();
  fileInput.click();
}

function setSelectedFile(file) {
  if (!file) return;
  const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
  if (!isPdf) return showError("请选择扩展名为 .pdf 的文件。");
  if (file.size > 1_000_000_000) return showError("文件超过 1GB，请先拆分后再处理。");

  selectedFile = file;
  fileName.textContent = file.name;
  fileSize.textContent = formatBytes(file.size);
  dropZone.hidden = true;
  filePanel.hidden = false;
  updateEstimates();
}

function resetApp() {
  clearTimeout(pollTimer);
  selectedFile = null;
  selectedPreset = "clear";
  completedJobId = null;
  fileInput.value = "";
  dropZone.hidden = false;
  filePanel.hidden = true;
  document.querySelector('input[value="clear"]').checked = true;
  document.querySelectorAll("[data-preset-card]").forEach((card) => {
    card.classList.toggle("selected", card.dataset.presetCard === "clear");
  });
  downloadLabel.textContent = defaultDownloadLabel();
  downloadButton.classList.remove("busy");
  saveMessage.hidden = true;
  saveMessage.classList.remove("error");
  showView("idle");
}

function setProgress(value, message, detail = "请保持页面打开") {
  const rounded = Math.max(0, Math.min(100, Math.round(value)));
  document.querySelector("#progress-value").textContent = rounded;
  document.querySelector("#progress-bar").style.width = `${rounded}%`;
  document.querySelector("#progress-message").textContent = message;
  document.querySelector("#progress-detail").textContent = detail;
}

function showError(message) {
  clearTimeout(pollTimer);
  document.querySelector("#error-message").textContent = message || "发生未知错误，请重试。";
  showView("error");
}

function showResult(job) {
  const result = job.result;
  completedJobId = job.job_id;
  document.querySelector("#before-size").textContent = formatBytes(result.original_size);
  document.querySelector("#after-size").textContent = formatBytes(result.output_size);
  document.querySelector("#result-preset").textContent = presetLabels[result.preset] || result.quality_label;
  document.querySelector("#page-count").textContent = `${result.page_count} 页`;
  document.querySelector("#saved-percent").textContent = `节省 ${result.saved_percent}%`;
  const warning = document.querySelector("#result-warning");
  warning.hidden = !result.warning;
  warning.textContent = result.warning || "";
  if (desktopMode) {
    downloadButton.href = "#";
    downloadButton.removeAttribute("download");
  } else {
    downloadButton.href = job.download_url;
    downloadButton.setAttribute("download", "");
  }
  downloadLabel.textContent = defaultDownloadLabel();
  saveMessage.hidden = true;
  saveMessage.classList.remove("error");
  showView("result");
}

async function saveFromDesktop(event) {
  if (!desktopMode) return;

  event.preventDefault();
  if (!completedJobId) return;
  if (downloadButton.classList.contains("busy")) return;
  downloadButton.classList.add("busy");
  downloadLabel.textContent = "正在打开保存窗口…";
  saveMessage.hidden = true;
  try {
    const desktopApi = await waitForDesktopApi();
    const result = await desktopApi.save_pdf(completedJobId);
    if (result.ok) {
      downloadLabel.textContent = "保存到其他位置";
      saveMessage.textContent = result.path
        ? `已保存到：${result.path}`
        : `已保存：${result.filename}`;
      saveMessage.classList.remove("error");
      saveMessage.hidden = false;
    } else if (result.cancelled) {
      downloadLabel.textContent = defaultDownloadLabel();
    } else {
      downloadLabel.textContent = "重新选择保存位置";
      saveMessage.textContent = result.error || "保存失败，请重试。";
      saveMessage.classList.add("error");
      saveMessage.hidden = false;
    }
  } catch (error) {
    downloadLabel.textContent = "重新选择保存位置";
    const reason = error instanceof Error ? error.message.trim() : "";
    saveMessage.textContent = reason
      ? `无法打开系统保存窗口：${reason}`
      : "无法打开系统保存窗口，请重启应用后重试。";
    saveMessage.classList.add("error");
    saveMessage.hidden = false;
  } finally {
    downloadButton.classList.remove("busy");
  }
}

async function pollJob(jobId) {
  try {
    const response = await fetch(`/api/jobs/${jobId}`, { cache: "no-store" });
    const job = await response.json();
    if (!response.ok) throw new Error(job.error || "无法获取压缩进度。");
    if (job.status === "done") {
      setProgress(100, "压缩完成，正在准备下载…");
      window.setTimeout(() => showResult(job), 180);
      return;
    }
    if (job.status === "error") return showError(job.error);
    setProgress(job.progress, job.message, `${presetLabels[job.preset]} · 目标 ${formatTarget(job.target_size, job.preset)}`);
    pollTimer = window.setTimeout(() => pollJob(jobId), 450);
  } catch (error) {
    showError(error.message || "连接本地压缩服务失败。");
  }
}

function startCompression() {
  if (!selectedFile) return;
  showView("progress");
  setProgress(0, "正在读取 PDF…", `${formatBytes(selectedFile.size)} · ${presetLabels[selectedPreset]}`);
  const request = new XMLHttpRequest();
  request.open("POST", `/api/jobs?filename=${encodeURIComponent(selectedFile.name)}&preset=${selectedPreset}`);
  request.setRequestHeader("Content-Type", "application/pdf");
  request.upload.addEventListener("progress", (event) => {
    if (!event.lengthComputable) return;
    setProgress(
      Math.min(6, (event.loaded / event.total) * 6),
      "正在读取 PDF…",
      `${formatBytes(event.loaded)} / ${formatBytes(event.total)}`,
    );
  });
  request.addEventListener("load", () => {
    let payload;
    try { payload = JSON.parse(request.responseText); }
    catch { return showError("本地服务返回了无法识别的结果。"); }
    if (request.status < 200 || request.status >= 300) return showError(payload.error || "上传失败。");
    pollJob(payload.job_id);
  });
  request.addEventListener("error", () => showError("无法连接本地压缩服务。"));
  request.send(selectedFile);
}

dropZone.addEventListener("click", chooseFile);
document.querySelector("#choose-button").addEventListener("click", chooseFile);
dropZone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    chooseFile(event);
  }
});
fileInput.addEventListener("change", () => setSelectedFile(fileInput.files[0]));
document.querySelector("#remove-file").addEventListener("click", resetApp);
compressButton.addEventListener("click", startCompression);
downloadButton.addEventListener("click", saveFromDesktop);
document.querySelector("#another-button").addEventListener("click", resetApp);
document.querySelector("#retry-button").addEventListener("click", () => { resetApp(); fileInput.click(); });

document.querySelectorAll('input[name="preset"]').forEach((input) => {
  input.addEventListener("change", () => {
    selectedPreset = input.value;
    document.querySelectorAll("[data-preset-card]").forEach((card) => {
      card.classList.toggle("selected", card.dataset.presetCard === selectedPreset);
    });
  });
});

["dragenter", "dragover"].forEach((name) => dropZone.addEventListener(name, (event) => {
  event.preventDefault();
  dropZone.classList.add("dragover");
}));
["dragleave", "drop"].forEach((name) => dropZone.addEventListener(name, (event) => {
  event.preventDefault();
  dropZone.classList.remove("dragover");
}));
dropZone.addEventListener("drop", (event) => setSelectedFile(event.dataTransfer.files[0]));
