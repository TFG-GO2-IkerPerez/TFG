const HISTORY_KEY = "tfg_voice_gateway_history";
const MAX_HISTORY_ITEMS = 6;

const healthValue = document.getElementById("health-value");
const transcriberValue = document.getElementById("transcriber-value");
const channelValue = document.getElementById("channel-value");
const taskStateValue = document.getElementById("task-state-value");
const statusDetail = document.getElementById("status-detail");
const resultTranscript = document.getElementById("result-transcript");
const resultAction = document.getElementById("result-action");
const resultSafety = document.getElementById("result-safety");
const resultExecution = document.getElementById("result-execution");
const resultBadge = document.getElementById("result-badge");
const resultOutput = document.getElementById("result-output");
const refreshStatusButton = document.getElementById("refresh-status");
const tabControlButton = document.getElementById("tab-control");
const tabActivityButton = document.getElementById("tab-activity");
const controlTabPanel = document.getElementById("control-tab-panel");
const activityTabPanel = document.getElementById("activity-tab-panel");
const quickModeOpenButton = document.getElementById("quick-mode-open");
const quickModeCloseButton = document.getElementById("quick-mode-close");
const quickModeSheet = document.getElementById("quick-mode-sheet");
const sheetBackdrop = document.getElementById("sheet-backdrop");
const toggleTextPanelButton = document.getElementById("toggle-text-panel");
const dockQuickModeButton = document.getElementById("dock-quick-mode");
const dockTextButton = document.getElementById("dock-text");
const textPanel = document.getElementById("text-panel");
const voicePanel = document.getElementById("voice-panel");
const quickCategoryBaseButton = document.getElementById("quick-category-base");
const quickCategoryArmButton = document.getElementById("quick-category-arm");
const quickCategorySystemButton = document.getElementById("quick-category-system");
const quickCategoryBasePanel = document.getElementById("quick-category-panel-base");
const quickCategoryArmPanel = document.getElementById("quick-category-panel-arm");
const quickCategorySystemPanel = document.getElementById("quick-category-panel-system");
const textCommandForm = document.getElementById("text-command-form");
const textCommandField = document.getElementById("text-command");
const sendTextButton = document.getElementById("send-text-button");
const recordButton = document.getElementById("record-button");
const recordingStatus = document.getElementById("recording-status");
const autoConfirmCheckbox = document.getElementById("auto-confirm");
const historyList = document.getElementById("history-list");
const clearHistoryButton = document.getElementById("clear-history");
const activityFeedList = document.getElementById("activity-feed-list");
const refreshActivityFeedButton = document.getElementById("refresh-activity-feed");
const quickActionButtons = Array.from(document.querySelectorAll("[data-quick-command]"));

let mediaRecorder = null;
let audioChunks = [];
let requestInFlight = false;
let textPanelOpen = false;
let quickModeOpen = false;
let activeTab = "control";
let activeQuickCategory = "base";
let commandHistory = loadHistory();
let pendingHardwareConfirmation = null;
let hardwareConfirmationExpiryTimer = null;
const sendTextButtonLabel = sendTextButton.textContent;
const hardwareCancelButton = document.createElement("button");
hardwareCancelButton.type = "button";
hardwareCancelButton.className = "outlined-button";
hardwareCancelButton.textContent = "Cancelar hardware";
hardwareCancelButton.hidden = true;
sendTextButton.insertAdjacentElement("afterend", hardwareCancelButton);

function loadHistory() {
  try {
    const raw = window.localStorage.getItem(HISTORY_KEY);
    if (!raw) {
      return [];
    }
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((item) => typeof item === "string") : [];
  } catch {
    return [];
  }
}

function saveHistory() {
  window.localStorage.setItem(HISTORY_KEY, JSON.stringify(commandHistory));
}

function pushHistory(commandText) {
  const clean = commandText.trim();
  if (!clean) {
    return;
  }

  commandHistory = [clean, ...commandHistory.filter((item) => item !== clean)].slice(0, MAX_HISTORY_ITEMS);
  saveHistory();
  renderHistory();
}

function renderHistory() {
  historyList.replaceChildren();

  if (commandHistory.length === 0) {
    const empty = document.createElement("p");
    empty.className = "history-empty";
    empty.textContent = "Todavia no hay comandos guardados.";
    historyList.appendChild(empty);
    return;
  }

  commandHistory.forEach((item) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "history-chip";
    button.textContent = item;
    button.addEventListener("click", async () => {
      textCommandField.value = item;
      await handleTextCommand(item, "web_history");
    });
    historyList.appendChild(button);
  });
}

function renderActivityFeed(items) {
  activityFeedList.replaceChildren();

  if (!Array.isArray(items) || items.length === 0) {
    const empty = document.createElement("p");
    empty.className = "history-empty";
    empty.textContent = "Todavia no hay actividad registrada.";
    activityFeedList.appendChild(empty);
    return;
  }

  items.forEach((item) => {
    const article = document.createElement("article");
    article.className = "activity-item";

    const header = document.createElement("div");
    header.className = "activity-item-header";

    const title = document.createElement("strong");
    const transcript = item?.transcription?.transcript || item?.error || "Sin transcript.";
    title.textContent = transcript;

    const meta = document.createElement("span");
    const source = item?.source || item?.input_type || "evento";
    const backend = item?.transcription?.backend || item?.input_type || "-";
    meta.textContent = `${source} | ${backend}`;

    header.appendChild(title);
    header.appendChild(meta);

    const footer = document.createElement("div");
    footer.className = "activity-item-footer";

    const timestamp = document.createElement("span");
    const rawTimestamp = item?.timestamp_utc ? new Date(item.timestamp_utc) : null;
    timestamp.textContent = rawTimestamp && !Number.isNaN(rawTimestamp.getTime())
      ? rawTimestamp.toLocaleString("es-ES")
      : "Sin fecha";
    footer.appendChild(timestamp);

    if (item?.audio_url) {
      const link = document.createElement("a");
      link.href = item.audio_url;
      link.textContent = "Audio";
      link.className = "activity-link";
      link.target = "_blank";
      link.rel = "noreferrer";
      footer.appendChild(link);
    }

    const payloadLink = document.createElement("a");
    payloadLink.href = item?.event_url || "#";
    payloadLink.textContent = "Payload";
    payloadLink.className = "activity-link";
    payloadLink.target = "_blank";
    payloadLink.rel = "noreferrer";
    footer.appendChild(payloadLink);

    article.appendChild(header);
    article.appendChild(footer);
    activityFeedList.appendChild(article);
  });
}

function formatToken(value) {
  if (!value) {
    return "-";
  }
  return String(value).replace(/_/g, " ");
}

function setInteractiveState(isBusy) {
  requestInFlight = isBusy;
  refreshStatusButton.disabled = isBusy;
  sendTextButton.disabled = isBusy;
  recordButton.disabled = isBusy;
  quickActionButtons.forEach((button) => {
    button.disabled = isBusy;
  });
}

function hardwareConfirmationFromPayload(payload) {
  const confirmation = payload?.hardware_confirmation;
  return confirmation && typeof confirmation === "object" ? confirmation : null;
}

function resetHardwareConfirmation(message = "") {
  if (hardwareConfirmationExpiryTimer) {
    window.clearTimeout(hardwareConfirmationExpiryTimer);
    hardwareConfirmationExpiryTimer = null;
  }
  pendingHardwareConfirmation = null;
  sendTextButton.textContent = sendTextButtonLabel;
  sendTextButton.removeAttribute("data-hardware-confirmation");
  hardwareCancelButton.hidden = true;
  autoConfirmCheckbox.disabled = false;
  if (message) {
    recordingStatus.textContent = message;
  }
}

function activeHardwareConfirmation(text) {
  if (!pendingHardwareConfirmation) {
    return null;
  }
  if (String(text || "").trim() !== pendingHardwareConfirmation.text) {
    resetHardwareConfirmation();
    return null;
  }
  return pendingHardwareConfirmation;
}

function renderHardwareConfirmation(confirmation, text, source) {
  if (!confirmation) {
    return false;
  }
  const challengeId = String(confirmation.challenge_id || "").trim();
  const browserRequestToken = String(confirmation.browser_request_token || "").trim();
  const status = String(confirmation.status || "pending").toLowerCase();
  const expiresInSeconds = Number(confirmation.expires_in_seconds);
  const confirmationCount = Math.max(0, Number(confirmation.confirmation_count) || 0);
  const requiredConfirmations = Math.max(1, Number(confirmation.required_confirmations) || 1);
  const remainingConfirmations = Math.max(0, Number(confirmation.remaining_confirmations) || 0);
  if (!challengeId || !browserRequestToken || confirmation.authorized || ["expired", "canceled", "invalidated", "consumed"].includes(status)) {
    const message = status === "expired"
      ? "La confirmacion de hardware ha caducado. Envia la orden de nuevo."
      : "La confirmacion de hardware ya no esta disponible. Envia la orden de nuevo.";
    resetHardwareConfirmation(message);
    return false;
  }

  pendingHardwareConfirmation = {
    challengeId,
    browserRequestToken,
    text: String(text || "").trim(),
    source,
  };
  if (hardwareConfirmationExpiryTimer) {
    window.clearTimeout(hardwareConfirmationExpiryTimer);
  }
  if (Number.isFinite(expiresInSeconds) && expiresInSeconds > 0) {
    hardwareConfirmationExpiryTimer = window.setTimeout(() => {
      resetHardwareConfirmation("La confirmacion de hardware ha caducado. No se ha enviado ninguna orden.");
    }, Math.max(100, Math.ceil(expiresInSeconds * 1000)));
  }

  const nextStep = Math.min(requiredConfirmations, confirmationCount + 1);
  const expiry = Number.isFinite(expiresInSeconds) && expiresInSeconds > 0
    ? ` Caduca en ${Math.ceil(expiresInSeconds)} s.`
    : "";
  const message = `Hardware: paso ${confirmationCount} de ${requiredConfirmations} registrado; quedan ${remainingConfirmations}. Pulsa Confirmar paso ${nextStep} de ${requiredConfirmations}.${expiry}`;
  textCommandField.value = pendingHardwareConfirmation.text;
  sendTextButton.textContent = `Confirmar paso ${nextStep} de ${requiredConfirmations}`;
  sendTextButton.dataset.hardwareConfirmation = "pending";
  hardwareCancelButton.hidden = false;
  autoConfirmCheckbox.disabled = true;
  recordingStatus.textContent = message;
  resultSafety.textContent = "Confirmacion manual de hardware requerida.";
  resultExecution.textContent = "Orden retenida: no se ha enviado al hardware.";
  resultOutput.textContent = `${message}\nOrden retenida: ${pendingHardwareConfirmation.text}`;
  return true;
}

function setQuickModeOpen(nextOpen) {
  quickModeOpen = nextOpen;
  quickModeSheet.hidden = !nextOpen;
  sheetBackdrop.hidden = !nextOpen;
  quickModeSheet.setAttribute("aria-hidden", String(!nextOpen));
  document.body.classList.toggle("sheet-open", nextOpen);

  if (nextOpen) {
    setQuickCategory(activeQuickCategory);
  }
}

function setActiveTab(nextTab) {
  activeTab = nextTab;
  const isControl = nextTab === "control";

  tabControlButton.classList.toggle("is-active", isControl);
  tabControlButton.setAttribute("aria-selected", String(isControl));
  tabActivityButton.classList.toggle("is-active", !isControl);
  tabActivityButton.setAttribute("aria-selected", String(!isControl));
  controlTabPanel.hidden = !isControl;
  activityTabPanel.hidden = isControl;
}

function setQuickCategory(nextCategory) {
  activeQuickCategory = nextCategory;
  const isBase = nextCategory === "base";
  const isArm = nextCategory === "arm";
  const isSystem = nextCategory === "system";

  quickCategoryBaseButton.classList.toggle("is-active", isBase);
  quickCategoryBaseButton.setAttribute("aria-selected", String(isBase));
  quickCategoryArmButton.classList.toggle("is-active", isArm);
  quickCategoryArmButton.setAttribute("aria-selected", String(isArm));
  quickCategorySystemButton.classList.toggle("is-active", isSystem);
  quickCategorySystemButton.setAttribute("aria-selected", String(isSystem));

  quickCategoryBasePanel.hidden = !isBase;
  quickCategoryArmPanel.hidden = !isArm;
  quickCategorySystemPanel.hidden = !isSystem;
}

function setTextPanelOpen(nextOpen) {
  textPanelOpen = nextOpen;
  textPanel.hidden = !nextOpen;
  textPanel.classList.toggle("is-collapsed", !nextOpen);
  toggleTextPanelButton.setAttribute("aria-expanded", String(nextOpen));
  toggleTextPanelButton.textContent = nextOpen ? "Ocultar texto" : "Texto";
  if (nextOpen) {
    textPanel.scrollIntoView({ behavior: "smooth", block: "start" });
    window.setTimeout(() => {
      textCommandField.focus();
    }, 180);
  }
}

function focusVoicePanel() {
  voicePanel.scrollIntoView({ behavior: "smooth", block: "start" });
  window.setTimeout(() => {
    recordButton.focus();
  }, 180);
}

function summarizeHardware(hardware) {
  if (!hardware) {
    return "Sin snapshot local.";
  }

  const baseState = hardware.base_state || {};
  const armState = hardware.arm_state || {};
  const parts = [];

  if (typeof baseState.x_m === "number") {
    parts.push(`x ${baseState.x_m.toFixed(2)} m`);
  }
  if (typeof baseState.heading_deg === "number") {
    parts.push(`rumbo ${baseState.heading_deg.toFixed(0)} grad`);
  }
  if (typeof armState.pose === "string") {
    parts.push(`brazo ${armState.pose}`);
  }
  if (typeof armState.gripper_open === "boolean") {
    parts.push(armState.gripper_open ? "pinza abierta" : "pinza cerrada");
  }

  return parts.join(" | ") || "Runtime local listo.";
}

function summarizeExecution(outcome) {
  if (!outcome) {
    return "Sin resultado disponible.";
  }

  if (outcome.executed && outcome.execution) {
    return summarizeHardware({
      base_state: outcome.execution.base_state,
      arm_state: outcome.execution.arm_state,
    });
  }

  if (outcome.requires_confirmation) {
    return "Pendiente de confirmacion antes de ejecutar.";
  }

  if (outcome.executed) {
    return "Ejecutado por el runtime actual.";
  }

  if (outcome.message) {
    return outcome.message;
  }

  return "Sin ejecucion.";
}

function deriveBadge(outcome) {
  if (!outcome) {
    return { tone: "idle", label: "Sin actividad" };
  }

  if (outcome.executed) {
    return { tone: "ok", label: "Ejecutado" };
  }

  if (outcome.requires_confirmation) {
    return { tone: "confirm", label: "Confirmacion" };
  }

  if (outcome.accepted === false) {
    return { tone: "blocked", label: "Bloqueado" };
  }

  return { tone: "idle", label: "Recibido" };
}

async function parseJsonResponse(response) {
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || payload.error || `HTTP ${response.status}`);
  }
  return payload;
}

function renderError(message) {
  setActiveTab("activity");
  resultBadge.dataset.tone = "blocked";
  resultBadge.textContent = "Error";
  resultTranscript.textContent = "No se pudo completar la peticion.";
  resultAction.textContent = "-";
  resultSafety.textContent = message;
  resultExecution.textContent = "Sin cambios aplicados.";
  resultOutput.textContent = JSON.stringify({ error: message }, null, 2);
}

async function refreshStatus() {
  const [healthResponse, statusResponse] = await Promise.all([
    fetch("/api/health"),
    fetch("/api/status"),
  ]);

  const health = await parseJsonResponse(healthResponse);
  const status = await parseJsonResponse(statusResponse);

  healthValue.textContent = health.status;
  transcriberValue.textContent = health.transcriber;
  channelValue.textContent = status.mode === "ros_service_proxy" ? "ROS service" : "mock runtime";
  taskStateValue.textContent = status.state || (status.mode === "ros_service_proxy" ? "proxy" : "idle");
  statusDetail.textContent = status.mode === "ros_service_proxy"
    ? `Proxy activo hacia ${status.service_name}.`
    : summarizeHardware(status.hardware);
}

async function refreshActivityFeed() {
  const response = await fetch("/api/activity/recent?limit=8");
  const payload = await parseJsonResponse(response);
  renderActivityFeed(payload.items || []);
}

function renderResult(payload) {
  const transcription = payload.transcription || {};
  const command = payload.command || {};
  const outcome = payload.outcome || {};
  const safety = outcome.safety || {};
  const hardwareConfirmation = hardwareConfirmationFromPayload(payload);
  const badge = hardwareConfirmation && !hardwareConfirmation.authorized
    ? { tone: "confirm", label: "Hardware" }
    : deriveBadge(outcome);
  const actionParts = [formatToken(command.action), formatToken(command.target)].filter((item) => item !== "-");
  const safetyParts = [];

  if (safety.safety_level) {
    safetyParts.push(formatToken(safety.safety_level));
  }
  if (safety.reason) {
    safetyParts.push(safety.reason);
  } else if (outcome.message) {
    safetyParts.push(outcome.message);
  } else if (outcome.executed) {
    safetyParts.push("Aprobado y ejecutado.");
  } else if (outcome.requires_confirmation) {
    safetyParts.push("A la espera de confirmacion.");
  } else if (outcome.accepted === false) {
    safetyParts.push("Bloqueado por politica.");
  }

  setActiveTab("activity");
  resultBadge.dataset.tone = badge.tone;
  resultBadge.textContent = badge.label;
  resultTranscript.textContent = transcription.transcript || command.raw_text || "Sin transcripcion.";
  resultAction.textContent = actionParts.join(" | ") || "Sin accion reconocida.";
  resultSafety.textContent = safetyParts.join(" | ") || "Sin observaciones.";
  resultExecution.textContent = summarizeExecution(outcome);
  resultOutput.textContent = hardwareConfirmation && !hardwareConfirmation.authorized
    ? "Confirmacion de hardware pendiente. Sigue el paso indicado."
    : JSON.stringify(payload, null, 2);
}

async function sendTextCommand(text, source, hardwareConfirmation = null) {
  const response = await fetch("/api/text-command", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(hardwareConfirmation
        ? { "X-TFG-Hardware-Token": hardwareConfirmation.browserRequestToken }
        : {}),
    },
    body: JSON.stringify({
      text,
      auto_confirm: hardwareConfirmation ? false : autoConfirmCheckbox.checked,
      source,
      ...(hardwareConfirmation
        ? {
          hardware_challenge_id: hardwareConfirmation.challengeId,
          hardware_confirm: true,
        }
        : {}),
    }),
  });

  return parseJsonResponse(response);
}

async function sendAudioCommand(blob) {
  const formData = new FormData();
  formData.append("audio", blob, "voice-command.webm");
  formData.append("auto_confirm", String(autoConfirmCheckbox.checked));

  const response = await fetch("/api/audio-command", {
    method: "POST",
    body: formData,
  });

  return parseJsonResponse(response);
}

async function handleTextCommand(text, source = "web_text") {
  if (requestInFlight) {
    return;
  }

  const clean = text.trim();
  if (!clean) {
    return;
  }

  setInteractiveState(true);
  try {
    const hardwareConfirmation = activeHardwareConfirmation(clean);
    const payload = await sendTextCommand(clean, source, hardwareConfirmation);
    pushHistory(clean);
    renderResult(payload);
    if (!renderHardwareConfirmation(hardwareConfirmationFromPayload(payload), clean, source)) {
      resetHardwareConfirmation();
    }
    await refreshStatus();
    await refreshActivityFeed();
    if (source === "web_quick_action" || source === "web_dock_action" || source === "web_history") {
      setQuickModeOpen(false);
    }
  } catch (error) {
    renderError(error.message);
  } finally {
    setInteractiveState(false);
  }
}

async function ensureRecorder() {
  if (mediaRecorder) {
    return mediaRecorder;
  }

  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  mediaRecorder = new MediaRecorder(stream);

  mediaRecorder.addEventListener("dataavailable", (event) => {
    if (event.data.size > 0) {
      audioChunks.push(event.data);
    }
  });

  mediaRecorder.addEventListener("stop", async () => {
    const blob = new Blob(audioChunks, { type: "audio/webm" });
    audioChunks = [];
    recordButton.classList.remove("is-recording");
    recordingStatus.textContent = "Audio capturado. Enviando...";

    setInteractiveState(true);
    try {
      const payload = await sendAudioCommand(blob);
      if (payload.transcription?.transcript) {
        pushHistory(payload.transcription.transcript);
      }
      renderResult(payload);
      const text = payload.transcription?.transcript || payload.command?.raw_text || "";
      if (!renderHardwareConfirmation(hardwareConfirmationFromPayload(payload), text, "web_audio")) {
        resetHardwareConfirmation();
      }
      await refreshStatus();
      await refreshActivityFeed();
      recordingStatus.textContent = "Comando procesado.";
    } catch (error) {
      renderError(error.message);
      recordingStatus.textContent = `Error enviando audio: ${error.message}`;
    } finally {
      setInteractiveState(false);
    }
  });

  return mediaRecorder;
}

async function startRecording() {
  if (requestInFlight) {
    return;
  }

  try {
    const recorder = await ensureRecorder();
    if (recorder.state === "inactive") {
      audioChunks = [];
      recorder.start();
      recordButton.classList.add("is-recording");
      recordingStatus.textContent = "Grabando... suelta para enviar.";
    }
  } catch (error) {
    recordingStatus.textContent = `No se pudo acceder al microfono: ${error.message}`;
    renderError(error.message);
  }
}

function stopRecording() {
  if (mediaRecorder && mediaRecorder.state === "recording") {
    mediaRecorder.stop();
  }
}

textCommandForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  await handleTextCommand(textCommandField.value, "web_text");
});

textCommandField.addEventListener("input", () => {
  if (pendingHardwareConfirmation && textCommandField.value.trim() !== pendingHardwareConfirmation.text) {
    resetHardwareConfirmation();
  }
});

hardwareCancelButton.addEventListener("click", () => {
  resetHardwareConfirmation("Confirmacion de hardware cancelada. No se ha enviado ninguna orden.");
});

refreshStatusButton.addEventListener("click", () => {
  refreshStatus().catch((error) => {
    renderError(error.message);
  });
});

quickModeOpenButton.addEventListener("click", () => {
  setActiveTab("control");
  setQuickModeOpen(true);
});

dockQuickModeButton.addEventListener("click", () => {
  setActiveTab("control");
  setQuickModeOpen(true);
});

quickModeCloseButton.addEventListener("click", () => {
  setQuickModeOpen(false);
});

sheetBackdrop.addEventListener("click", () => {
  setQuickModeOpen(false);
});

toggleTextPanelButton.addEventListener("click", () => {
  setTextPanelOpen(!textPanelOpen);
});

dockTextButton.addEventListener("click", () => {
  setActiveTab("control");
  setTextPanelOpen(true);
});

tabControlButton.addEventListener("click", () => {
  setActiveTab("control");
});

tabActivityButton.addEventListener("click", () => {
  setActiveTab("activity");
});

quickCategoryBaseButton.addEventListener("click", () => {
  setQuickCategory("base");
});

quickCategoryArmButton.addEventListener("click", () => {
  setQuickCategory("arm");
});

quickCategorySystemButton.addEventListener("click", () => {
  setQuickCategory("system");
});

clearHistoryButton.addEventListener("click", () => {
  commandHistory = [];
  saveHistory();
  renderHistory();
});

refreshActivityFeedButton.addEventListener("click", () => {
  refreshActivityFeed().catch((error) => {
    renderError(error.message);
  });
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && pendingHardwareConfirmation) {
    resetHardwareConfirmation("Confirmacion de hardware cancelada. No se ha enviado ninguna orden.");
    return;
  }
  if (event.key === "Escape" && quickModeOpen) {
    setQuickModeOpen(false);
  }
});

quickActionButtons.forEach((button) => {
  button.addEventListener("click", async () => {
    const command = button.dataset.quickCommand;
    textCommandField.value = command;
    const source = button.closest(".bottom-dock") ? "web_dock_action" : "web_quick_action";
    await handleTextCommand(command, source);
  });
});

recordButton.addEventListener("mousedown", startRecording);
recordButton.addEventListener("mouseup", stopRecording);
recordButton.addEventListener("mouseleave", stopRecording);
recordButton.addEventListener("touchstart", async (event) => {
  event.preventDefault();
  await startRecording();
});
recordButton.addEventListener("touchend", (event) => {
  event.preventDefault();
  stopRecording();
});

renderHistory();
renderActivityFeed([]);
setActiveTab("control");
setQuickCategory("base");
setTextPanelOpen(false);
refreshStatus().catch((error) => {
  renderError(error.message);
});
refreshActivityFeed().catch(() => {
  renderActivityFeed([]);
});
