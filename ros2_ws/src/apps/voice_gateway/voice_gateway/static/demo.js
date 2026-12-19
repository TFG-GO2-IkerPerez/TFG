const stageOrder = ["audio", "asr", "intent", "safety", "confirm", "runtime"];
const pipelineSteps = Array.from(document.querySelectorAll(".pipeline-step"));
const modeOptionButtons = Array.from(document.querySelectorAll("[data-mode-option]"));
const healthValue = document.getElementById("demo-health");
const asrValue = document.getElementById("demo-asr");
const modeValue = document.getElementById("demo-mode");
const micValue = document.getElementById("mic-value");
const profileValue = document.getElementById("profile-value");
const operationalState = document.getElementById("operational-state");
const operationalStateValue = document.getElementById("operational-state-value");
const operationalStateDetail = document.getElementById("operational-state-detail");
const refreshButton = document.getElementById("refresh-button");
const abortButton = document.getElementById("abort-button");
const hardStopButton = document.getElementById("hard-stop-button");
const hardStopExample = document.getElementById("hard-stop-example");
const presentationModeButton = document.getElementById("presentation-mode-button");
const recordButton = document.getElementById("record-button");
const recordingStatus = document.getElementById("recording-status");
const asrNotice = document.getElementById("asr-notice");
const textForm = document.getElementById("text-form");
const textField = document.getElementById("text-command");
const executeButton = document.getElementById("execute-button");
const clearButton = document.getElementById("clear-button");
const transcriptValue = document.getElementById("transcript-value");
const intentValue = document.getElementById("intent-value");
const paramsValue = document.getElementById("params-value");
const safetyValue = document.getElementById("safety-value");
const dialogueResponseValue = document.getElementById("dialogue-response-value");
const dialogueStateValue = document.getElementById("dialogue-state-value");
const semanticFrameValue = document.getElementById("semantic-frame-value");
const dialogueSafetyLockValue = document.getElementById("dialogue-safety-lock-value");
const dialogueOptionsValue = document.getElementById("dialogue-options-value");
const assistantSpeechToggle = document.getElementById("assistant-speech-toggle");
const assistantSpeechButton = document.getElementById("assistant-speech-button");
const assistantSpeechStatus = document.getElementById("assistant-speech-status");
const executionStatus = document.getElementById("execution-status");
const payloadValue = document.getElementById("payload-value");
const outcomeBadge = document.getElementById("outcome-badge");
const activityList = document.getElementById("activity-list");
const environmentList = document.getElementById("environment-list");
const labPlanList = document.getElementById("lab-plan-list");
const labDayBriefList = document.getElementById("lab-day-brief-list");
const labVoiceCheatsheetList = document.getElementById("lab-voice-cheatsheet-list");
const labKitList = document.getElementById("lab-kit-list");
const labSessionList = document.getElementById("lab-session-list");
const assistantCapabilitiesList = document.getElementById("assistant-capabilities-list");
const projectFramingList = document.getElementById("project-framing-list");
const dialoguePlaybooksList = document.getElementById("dialogue-playbooks-list");
const runtimeContractList = document.getElementById("runtime-contract-list");
const simulationBaselineList = document.getElementById("simulation-baseline-list");
const operatorLauncherList = document.getElementById("operator-launcher-list");
const liveActionCard = document.getElementById("live-action-card");
const liveActionPhase = document.getElementById("live-action-phase");
const liveActionSummary = document.getElementById("live-action-summary");
const liveActionGoal = document.getElementById("live-action-goal");
const liveActionElapsed = document.getElementById("live-action-elapsed");
const liveActionSuggestions = document.getElementById("live-action-suggestions");
const duplexIndicator = document.getElementById("duplex-indicator");
const duplexLabel = document.getElementById("duplex-label");
const commandTimelineCard = document.getElementById("command-timeline-card");
const commandTimelineList = document.getElementById("command-timeline");
const commandTimelineClear = document.getElementById("command-timeline-clear");
const actionAvailabilityList = document.getElementById("action-availability-list");
const exampleButtons = Array.from(document.querySelectorAll("[data-command]"));

let mediaRecorder = null;
let audioChunks = [];
let busy = false;
let previewPayload = null;
let dialoguePreviewPayload = null;
let microphoneTranscriptionEnabled = true;
const dialogueSessionId = `demo-${Date.now().toString(36)}`;
let pendingHardwareConfirmation = null;
let hardwareConfirmationExpiryTimer = null;
const executeButtonLabel = executeButton.textContent;
const clearButtonLabel = clearButton.textContent;
let lastSpokenResponse = "";
let lastPiperSpeechText = "";
let assistantSpeechEnabled = localStorage.getItem("tfgAssistantSpeechEnabled") !== "false";
let serverTtsStatus = null;
let currentServerAudio = null;
let speechGeneration = 0;
let activeTtsAbortController = null;
let recognitionGeneration = 0;
let activeAsrAbortController = null;
let presentationModeEnabled = localStorage.getItem("tfgPresentationMode") === "true";
let selectedModeOption = localStorage.getItem("tfgSelectedModeOption") || "";
let runtimeActionInProgress = null;
let runtimeCancellationPending = null;
let runtimeEventsSource = null;
let pendingCandidateText = "";
let lastExecutedCommandText = "";

const longRunningActionNames = new Set([
  "move_forward",
  "move_backward",
  "turn_left",
  "turn_right",
  "go_to_pose",
  "return_home",
  "go_to_charging_station",
  "patrol_route",
  "patrol_hazardous_zones",
  "explore_environment",
  "approach_marker",
  "inspect_marker",
  "inspect_hazard_zone",
  "find_visual_target",
  "pick_marker_object",
  "emergency_abort_to_safe_zone",
]);

const actionSpeechLabels = {
  move_forward: "avance acotado",
  move_backward: "retroceso acotado",
  turn_left: "giro a la izquierda",
  turn_right: "giro a la derecha",
  go_to_pose: "navegacion al destino",
  return_home: "regreso al origen",
  go_to_charging_station: "navegacion a la zona de carga",
  patrol_route: "patrulla",
  patrol_hazardous_zones: "patrulla de zonas de riesgo",
  explore_environment: "exploracion del entorno",
  approach_marker: "aproximacion al marcador",
  inspect_marker: "inspeccion del marcador",
  inspect_hazard_zone: "inspeccion de zona de riesgo",
  find_visual_target: "busqueda visual simulada",
  pick_marker_object: "recogida mock del objeto",
  take_snapshot: "captura de imagen",
  arm_ready: "preparacion simulada del brazo",
  arm_stow: "repliegue simulado del brazo",
  gripper_open: "apertura simulada de pinza",
  gripper_close: "cierre simulado de pinza",
  stop: "parada",
  report_status: "consulta de estado",
};

const preferredMimeTypes = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/ogg;codecs=opus",
  "audio/ogg",
];

const operationalStateLabels = {
  ready: "LISTO",
  listening: "ESCUCHANDO",
  interpreting: "INTERPRETANDO",
  awaiting_confirmation: "ESPERANDO CONFIRMACION",
  executing: "EJECUTANDO",
  blocked: "BLOQUEADO",
  emergency: "EMERGENCIA",
};

const operationalStateDetails = {
  ready: "Gateway preparado. Puedes hablar o previsualizar una orden escrita.",
  listening: "Capturando audio local. Suelta el boton para interpretar la orden.",
  interpreting: "Procesando texto, intencion, contexto conversacional y politica de seguridad.",
  awaiting_confirmation: "Revisa la propuesta. No se enviara ninguna orden al runtime hasta confirmar.",
  executing: "Orden validada. El runtime esta procesando la accion acotada.",
  blocked: "La accion no se puede ejecutar. Revisa el motivo de seguridad o el error mostrado.",
  emergency: "Parada extrema activa. Se ha enviado STOP directo y no se iniciara una ruta nueva.",
};

const activityToneLabels = {
  received: "recibida",
  executed: "ejecutada",
  confirm: "confirmar",
  blocked: "bloqueada",
  error: "error",
};

function selectRecorderMimeType() {
  if (!window.MediaRecorder?.isTypeSupported) {
    return "";
  }
  return preferredMimeTypes.find((type) => MediaRecorder.isTypeSupported(type)) || "";
}

function extensionForMimeType(mimeType) {
  if (mimeType.includes("ogg")) {
    return "ogg";
  }
  if (mimeType.includes("wav")) {
    return "wav";
  }
  return "webm";
}

function formatToken(value) {
  return value ? String(value).replace(/_/g, " ") : "-";
}

async function parseJsonResponse(response) {
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload.detail;
    if (detail && typeof detail === "object") {
      const error = new Error(
        detail.reason || detail.code || `HTTP ${response.status}`
      );
      error.detail = detail;
      throw error;
    }
    throw new Error(detail || payload.error || `HTTP ${response.status}`);
  }
  return payload;
}

function setBusy(nextBusy) {
  busy = nextBusy;
  recordButton.disabled = nextBusy || !microphoneTranscriptionEnabled;
  abortButton.disabled = false;
  if (hardStopButton) {
    hardStopButton.disabled = false;
  }
  const dialogueReady = Boolean(
    dialoguePreviewPayload?.execution_ready
    && dialoguePreviewPayload?.candidate_command_text
    && !dialoguePreviewPayload?.blocked
  );
  executeButton.disabled = nextBusy || !previewPayload || !dialogueReady;
}

function normalizeCommandText(text) {
  return String(text || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^\w\s.-]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

const PRIORITY_WHILE_RUNNING_PHRASES = [
  "stop",
  "detente",
  "deten",
  "emergencia",
  "aborta",
  "abort",
  "estado",
  "status",
  "cancela",
  "cancel",
  "interrumpe",
  "interrumpir",
  "cambia",
  "cambio",
  "nuevo objetivo",
  "otra tarea",
];

function containsWholePhrase(normalized, phrase) {
  const escaped = phrase.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`(^|\\s)${escaped}($|\\s)`).test(normalized);
}

function requestsStopWithPara(normalized) {
  // "para" imperativo (STOP) vs preposicional ("gira para la derecha").
  const directional = new Set([
    "adelante", "delante", "atras", "detras", "alla", "alli", "arriba", "abajo",
  ]);
  const articleTargets = new Set(["derecha", "izquierda", "frente"]);
  const tokens = normalized.split(" ");
  return tokens.some((token, index) => {
    if (token !== "para") {
      return false;
    }
    const follower = tokens[index + 1] || "";
    const second = tokens[index + 2] || "";
    if (directional.has(follower)) {
      return false;
    }
    if ((follower === "la" || follower === "el") && articleTargets.has(second)) {
      return false;
    }
    return true;
  });
}

function isPriorityWhileRunning(text) {
  const normalized = normalizeCommandText(text);
  if (!normalized) {
    return false;
  }
  if (requestsStopWithPara(normalized)) {
    return true;
  }
  return PRIORITY_WHILE_RUNNING_PHRASES.some((phrase) =>
    containsWholePhrase(normalized, phrase)
  );
}

function runtimeGuardMs(action) {
  if (["move_forward", "move_backward", "turn_left", "turn_right"].includes(action)) {
    return 15000;
  }
  if (
    [
      "go_to_pose",
      "return_home",
      "go_to_charging_station",
      "approach_marker",
      "inspect_marker",
      "inspect_hazard_zone",
      "find_visual_target",
      "pick_marker_object",
      "emergency_abort_to_safe_zone",
    ].includes(action)
  ) {
    return 90000;
  }
  if (["patrol_route", "patrol_hazardous_zones", "explore_environment"].includes(action)) {
    return 180000;
  }
  return 30000;
}

function runtimeActionLabel(action) {
  return actionSpeechLabels[action] || formatToken(action || "accion");
}

function runtimeIdentity(value) {
  const identity = String(value || "").trim();
  return identity && identity !== "none" ? identity : "";
}

function runtimeEventIdentifiers(...sources) {
  const read = (keys) => {
    for (const source of sources) {
      if (!source || typeof source !== "object") {
        continue;
      }
      for (const key of keys) {
        const identity = runtimeIdentity(source[key]);
        if (identity) {
          return identity;
        }
      }
    }
    return "";
  };
  return {
    actionId: read(["action_id", "actionId"]),
    commandId: read(["command_id", "commandId"]),
  };
}

function buildRuntimeActionTracking(action, ...identitySources) {
  const identifiers = runtimeEventIdentifiers(...identitySources);
  return {
    action,
    actionId: identifiers.actionId,
    commandId: identifiers.commandId,
    label: runtimeActionLabel(action),
    startedAt: Date.now(),
    guardUntil: Date.now() + runtimeGuardMs(action),
  };
}

function runtimeEventConflictsWithTrackedAction(state) {
  const trackedAction = runtimeActionInProgress || runtimeCancellationPending;
  if (!trackedAction) {
    return false;
  }
  const identifiers = runtimeEventIdentifiers(state);
  return Boolean(
    (identifiers.actionId
      && trackedAction.actionId
      && identifiers.actionId !== trackedAction.actionId)
    || (identifiers.commandId
      && trackedAction.commandId
      && identifiers.commandId !== trackedAction.commandId)
  );
}

function terminalEventMatchesTrackedAction(state) {
  const trackedAction = runtimeActionInProgress || runtimeCancellationPending;
  if (!trackedAction) {
    return false;
  }
  const identifiers = runtimeEventIdentifiers(state);
  const eventHasIdentity = Boolean(identifiers.actionId || identifiers.commandId);
  if (!eventHasIdentity) {
    // Legacy action_state payloads had no IDs, so retain their phase-only behavior.
    return true;
  }
  if (runtimeEventConflictsWithTrackedAction(state)) {
    return false;
  }
  const identityMatches = Boolean(
    (identifiers.actionId
      && trackedAction.actionId
      && identifiers.actionId === trackedAction.actionId)
    || (identifiers.commandId
      && trackedAction.commandId
      && identifiers.commandId === trackedAction.commandId)
  );
  if (!identityMatches) {
    return false;
  }
  const eventAction = String(state.action || "");
  const phase = String(state.phase || "");
  if (
    eventAction === "stop"
    && ["canceled", "emergency_stopped"].includes(phase)
  ) {
    // A priority stop settles the interrupted action under its original IDs.
    return true;
  }
  return !(
    eventAction
    && eventAction !== "none"
    && trackedAction.action
    && eventAction !== trackedAction.action
  );
}

function rememberRuntimeCancellationRequest() {
  if (!runtimeActionInProgress) {
    return false;
  }
  runtimeCancellationPending = { ...runtimeActionInProgress };
  return true;
}

function beginRuntimeAction(payload) {
  const action = payload.command?.action || "";
  if (!payload.outcome?.executed || !actionNeedsRuntimeCompletion(action)) {
    return;
  }
  runtimeActionInProgress = buildRuntimeActionTracking(
    action,
    payload,
    payload.command,
    payload.runtime_feedback
  );
  setBusy(false);
}

function clearRuntimeAction(reason = "manual") {
  const hadAction = Boolean(runtimeActionInProgress);
  runtimeActionInProgress = null;
  runtimeCancellationPending = null;
  setBusy(false);
  if (reason === "manual" && hadAction) {
    recordingStatus.textContent = "Accion marcada como revisada. Ya puedes enviar la siguiente orden.";
  }
}

function expireRuntimeActionIfNeeded() {
  if (!runtimeActionInProgress) {
    return false;
  }
  if (Date.now() <= runtimeActionInProgress.guardUntil) {
    return false;
  }
  const label = runtimeActionInProgress.label || "accion en curso";
  runtimeActionInProgress = null;
  runtimeCancellationPending = null;
  setBusy(false);
  recordingStatus.textContent = `Guard de ${label} liberado por tiempo. Si el resultado visual no es correcto, usa parada o reenvia la orden.`;
  executionStatus.textContent = "La UI vuelve a aceptar ordenes. El estado real debe confirmarse visualmente en Gazebo/RViz.";
  setOperationalState("ready", "Guard temporal finalizado. Puedes enviar otra orden o consultar estado.");
  return true;
}

function blockIfRuntimeActionInProgress(text, channel = "orden") {
  expireRuntimeActionIfNeeded();
  if (!runtimeActionInProgress || isPriorityWhileRunning(text)) {
    return false;
  }
  const label = runtimeActionInProgress.label || "accion en curso";
  const remainingSeconds = Math.max(
    0,
    Math.ceil((runtimeActionInProgress.guardUntil - Date.now()) / 1000)
  );
  updateOutcomeBadge("confirm", "espera");
  setOperationalState(
    "executing",
    `Hay una tarea en curso (${label}). Espera a verla terminar en Gazebo/RViz o usa parada, estado o interrumpe.`
  );
  recordingStatus.textContent = `Bloqueada ${channel}: ${label} sigue en curso (~${remainingSeconds}s de guard). Di "estado", "para" o "interrumpe y ..." para priorizar.`;
  pendingCandidateText = String(text || "").trim();
  pushCommandTimeline(pendingCandidateText, "pendiente", `Runtime ocupado con ${label}; se reofertara al terminar.`);
  executionStatus.textContent = `No envio otra orden normal para no cancelar la tarea activa: ${label}. Guardo tu orden y te la ofrezco al terminar.`;
  executeButton.disabled = true;
  return true;
}

const BUSY_RUNTIME_PHASES = new Set([
  "accepted", "dispatching", "navigating", "dwell", "preempting",
]);
const TERMINAL_RUNTIME_PHASES = new Set([
  "completed", "failed", "blocked", "canceled", "emergency_stopped", "idle",
]);

const runtimePhaseMessages = {
  completed: (label) => `He terminado: ${label}. Puedes enviar la siguiente orden.`,
  failed: (label) => `La accion ${label} ha fallado segun el runtime ROS. Revisa el estado antes de continuar.`,
  blocked: (label) => `La accion ${label} quedo bloqueada por seguridad.`,
  canceled: (label) => `La accion ${label} fue cancelada.`,
  emergency_stopped: () => "Parada de emergencia confirmada por el runtime.",
  idle: (label) => `Runtime libre de nuevo tras ${label}.`,
};

const SUGGESTION_PHRASES = {
  report_status: "robot, estado",
  stop: "robot para",
  emergency_abort_to_safe_zone: "robot, aborta emergencia a zona segura",
  take_snapshot: "robot, captura camara externa",
  go_to_safe_zone: "robot, ve a la zona segura",
  return_home: "robot, vuelve al origen",
  ask_goal: "robot, ve a la zona de inspeccion",
};

let liveActionStartedAt = null;
let liveActionTicker = null;
let lastPreviewedText = "";
let lastPreviewAt = 0;
const commandTimeline = [];

const DUPLEX_LABELS = {
  ready: "Listo para escuchar",
  listening: "Escuchando",
  speaking: "Robot hablando",
};

function setDuplexState(state) {
  if (!duplexIndicator) {
    return;
  }
  duplexIndicator.dataset.duplex = state;
  duplexLabel.textContent = DUPLEX_LABELS[state] || DUPLEX_LABELS.ready;
}

const TIMELINE_STATUS_LABELS = {
  ejecutando: "Ejecutando",
  pendiente: "Pendiente",
  completada: "Completada",
  fallida: "Fallida",
  bloqueada: "Bloqueada",
  rechazada: "Rechazada",
  cancelada: "Cancelada",
  emergencia: "Emergencia",
};

function renderCommandTimeline() {
  if (!commandTimelineList) {
    return;
  }
  commandTimelineCard.hidden = commandTimeline.length === 0;
  commandTimelineList.replaceChildren();
  commandTimeline.forEach((entry) => {
    const item = document.createElement("li");
    item.dataset.status = entry.status;
    const status = document.createElement("span");
    status.className = "timeline-status";
    status.textContent = TIMELINE_STATUS_LABELS[entry.status] || entry.status;
    const body = document.createElement("span");
    body.className = "timeline-text";
    body.textContent = entry.text;
    if (entry.reason) {
      const reason = document.createElement("span");
      reason.className = "timeline-reason";
      reason.textContent = entry.reason;
      body.appendChild(reason);
    }
    item.append(status, body);
    commandTimelineList.appendChild(item);
  });
}

function pushCommandTimeline(text, status, reason = "") {
  commandTimeline.unshift({
    text: String(text || "").trim() || "(sin texto)",
    status,
    reason: String(reason || ""),
    local: true,
  });
  if (commandTimeline.length > 10) {
    commandTimeline.pop();
  }
  renderCommandTimeline();
}

const SERVER_QUEUE_STATE_MAP = {
  executing: "ejecutando",
  completed: "completada",
  failed: "fallida",
  blocked: "bloqueada",
  canceled: "cancelada",
  emergency_cleared: "emergencia",
  rejected_runtime_busy: "rechazada",
  queued_after_busy: "pendiente",
  previewed: "pendiente",
  awaiting_confirmation: "pendiente",
};

async function refreshServerQueue() {
  const response = await fetch("/api/hri/queue");
  const payload = await parseJsonResponse(response);
  const locals = commandTimeline.filter((entry) => entry.local);
  commandTimeline.length = 0;
  locals.slice(0, 3).forEach((entry) => commandTimeline.push(entry));
  (payload.entries || []).slice(0, 7).forEach((entry) => {
    commandTimeline.push({
      text: String(entry.text || ""),
      status: SERVER_QUEUE_STATE_MAP[String(entry.state)] || String(entry.state),
      reason: String(entry.reason || ""),
      local: false,
    });
  });
  renderCommandTimeline();
}

function settleRunningTimelineEntry(status, reason = "") {
  const running = commandTimeline.find((entry) => entry.status === "ejecutando");
  if (!running) {
    return;
  }
  running.status = status;
  running.reason = String(reason || "");
  renderCommandTimeline();
}

function settlePendingTimelineEntry(reason) {
  const pending = commandTimeline.find((entry) => entry.status === "pendiente");
  if (!pending) {
    return;
  }
  pending.reason = String(reason || "");
  renderCommandTimeline();
}

if (commandTimelineClear) {
  commandTimelineClear.addEventListener("click", () => {
    commandTimeline.length = 0;
    renderCommandTimeline();
  });
}

function ensureLiveActionTicker() {
  if (liveActionTicker) {
    return;
  }
  liveActionTicker = window.setInterval(() => {
    if (!liveActionStartedAt || !liveActionCard || liveActionCard.hidden) {
      return;
    }
    const seconds = Math.max(0, Math.round((Date.now() - liveActionStartedAt) / 1000));
    liveActionElapsed.textContent = `${seconds} s`;
  }, 1000);
}

function renderLiveActionSuggestions(names) {
  if (!liveActionSuggestions) {
    return;
  }
  liveActionSuggestions.replaceChildren();
  (names || []).slice(0, 4).forEach((name) => {
    const phrase = SUGGESTION_PHRASES[String(name)];
    if (!phrase) {
      return;
    }
    const chip = document.createElement("button");
    chip.type = "button";
    chip.textContent = phrase;
    chip.addEventListener("click", () => {
      textField.value = phrase;
      textField.focus();
      recordingStatus.textContent = `Sugerencia cargada: "${phrase}". Previsualiza y confirma para enviarla.`;
    });
    liveActionSuggestions.appendChild(chip);
  });
}

function updateLiveActionCard(state, phase, label, { terminal = false } = {}) {
  if (!liveActionCard) {
    return;
  }
  if (phase === "idle") {
    liveActionCard.hidden = true;
    liveActionStartedAt = null;
    return;
  }
  liveActionCard.hidden = false;
  liveActionCard.dataset.phase = phase;
  liveActionPhase.textContent = `${formatToken(phase)} · ${label}`;
  liveActionSummary.textContent = String(state.message || "-");
  const goal = state.goal_label ? String(state.goal_label) : "-";
  liveActionGoal.textContent = `destino: ${goal}`;
  renderLiveActionSuggestions(state.suggested_next_actions);
  if (terminal) {
    if (liveActionStartedAt) {
      const seconds = Math.max(0, Math.round((Date.now() - liveActionStartedAt) / 1000));
      liveActionElapsed.textContent = `${seconds} s (final)`;
    }
    liveActionStartedAt = null;
    return;
  }
  if (!liveActionStartedAt) {
    liveActionStartedAt = Date.now();
    liveActionElapsed.textContent = "0 s";
  }
  ensureLiveActionTicker();
}

function restorePendingCandidateIfAny() {
  if (!pendingCandidateText) {
    return;
  }
  textField.value = pendingCandidateText;
  recordingStatus.textContent = `Orden pendiente recuperada: "${pendingCandidateText}". Previsualiza y confirma para ejecutarla.`;
  settlePendingTimelineEntry("Recuperada en la caja de texto; previsualiza y confirma para ejecutarla.");
  pendingCandidateText = "";
}

function handleRuntimeStateEvent(state) {
  if (!state || !state.available) {
    return;
  }
  const phase = String(state.phase || "");
  const action = String(state.action || "");
  if (BUSY_RUNTIME_PHASES.has(phase)) {
    const label = runtimeActionLabel(action);
    if (
      !runtimeActionInProgress
      || runtimeActionInProgress.action !== action
      || runtimeEventConflictsWithTrackedAction(state)
    ) {
      runtimeActionInProgress = buildRuntimeActionTracking(action, state);
      liveActionStartedAt = Date.now();
    } else {
      runtimeActionInProgress.guardUntil = Date.now() + runtimeGuardMs(action);
      const identifiers = runtimeEventIdentifiers(state);
      runtimeActionInProgress.actionId ||= identifiers.actionId;
      runtimeActionInProgress.commandId ||= identifiers.commandId;
    }
    setOperationalState("executing", `Estado ROS real: ${label} en fase ${formatToken(phase)}.`);
    updateLiveActionCard(state, phase, label);
    return;
  }
  if (!TERMINAL_RUNTIME_PHASES.has(phase)) {
    return;
  }
  if (!terminalEventMatchesTrackedAction(state)) {
    return;
  }
  const trackedAction = runtimeActionInProgress || runtimeCancellationPending;
  const label = trackedAction?.label || runtimeActionLabel(action);
  runtimeActionInProgress = null;
  runtimeCancellationPending = null;
  setBusy(false);
  const buildMessage = runtimePhaseMessages[phase]
    || ((fallbackLabel) => `Estado runtime: ${formatToken(phase)} (${fallbackLabel}).`);
  const message = buildMessage(label);
  executionStatus.textContent = `${message} Confirmado por estado ROS real, no por temporizador.`;
  setOperationalState(phase === "emergency_stopped" ? "emergency" : "ready", message);
  updateLiveActionCard(state, phase, label, { terminal: true });
  refreshServerQueue().catch(() => {});
  if (["completed", "failed", "blocked", "canceled", "emergency_stopped"].includes(phase)) {
    speakAssistantResponse(message).catch(() => {});
  }
  restorePendingCandidateIfAny();
}

function connectRuntimeEvents() {
  if (!window.EventSource || runtimeEventsSource) {
    return;
  }
  try {
    runtimeEventsSource = new EventSource("/api/runtime/events");
  } catch {
    runtimeEventsSource = null;
    return;
  }
  runtimeEventsSource.onmessage = (event) => {
    let payload = null;
    try {
      payload = JSON.parse(event.data || "{}");
    } catch {
      return;
    }
    handleRuntimeStateEvent(payload?.state || null);
  };
  runtimeEventsSource.onerror = () => {
    runtimeEventsSource?.close();
    runtimeEventsSource = null;
    window.setTimeout(connectRuntimeEvents, 5000);
  };
}

async function refreshRuntimePolicy() {
  const response = await fetch("/api/runtime/policy");
  const payload = await parseJsonResponse(response);
  (payload.long_running_actions || []).forEach((action) => {
    longRunningActionNames.add(String(action));
  });
  (payload.busy_phases || []).forEach((phase) => {
    BUSY_RUNTIME_PHASES.add(String(phase));
  });
  (payload.terminal_phases || []).forEach((phase) => {
    TERMINAL_RUNTIME_PHASES.add(String(phase));
  });
}

function setStage(stage) {
  pipelineSteps.forEach((step) => {
    step.classList.toggle("is-active", step.dataset.stage === stage);
  });
}

function setOperationalState(state, detail = "") {
  if (!operationalState || !operationalStateValue || !operationalStateDetail) {
    return;
  }
  const normalizedState = operationalStateLabels[state] ? state : "ready";
  operationalState.dataset.state = normalizedState;
  operationalStateValue.textContent = operationalStateLabels[normalizedState];
  operationalStateDetail.textContent = detail || operationalStateDetails[normalizedState];
}

function setPresentationMode(enabled) {
  presentationModeEnabled = enabled;
  document.body.classList.toggle("presentation-mode", enabled);
  localStorage.setItem("tfgPresentationMode", String(enabled));
  if (presentationModeButton) {
    presentationModeButton.textContent = enabled ? "Vista completa" : "Modo exposicion";
    presentationModeButton.setAttribute("aria-pressed", String(enabled));
  }
}

function normalizeModeName(value) {
  const raw = String(value || "SIMULATION").toUpperCase();
  if (raw === "HARDWARE") {
    return "HARDWARE_SAFE_LAB";
  }
  return raw;
}

function profileKeyForModeName(value) {
  const normalized = normalizeModeName(value);
  if (normalized === "SIMULATION") {
    return "simulation";
  }
  if (normalized === "HARDWARE_SAFE_LAB") {
    return "lab_safe";
  }
  if (normalized === "HARDWARE_MICRO_LAB") {
    return "lab_micro";
  }
  if (normalized === "HARDWARE_MAPPED_LAB") {
    return "lab_mapped";
  }
  if (normalized === "HARDWARE_ARM_LAB") {
    return "lab_arm";
  }
  if (normalized === "HARDWARE_FULL_LAB") {
    return "lab_full";
  }
  return "simulation";
}

function updateModeSelector(runtimeProfile) {
  const normalizedRuntime = normalizeModeName(runtimeProfile);
  modeOptionButtons.forEach((button) => {
    const option = normalizeModeName(button.dataset.modeOption);
    button.classList.toggle("is-runtime", option === normalizedRuntime);
    button.classList.toggle("is-selected", option === selectedModeOption);
    const label = button.querySelector("strong")?.textContent || option;
    if (option === normalizedRuntime) {
      button.setAttribute("aria-label", `${label}, perfil runtime activo`);
    } else {
      button.setAttribute("aria-label", `${label}, filtro visual`);
    }
  });
}

function speechSynthesisAvailable() {
  return "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
}

function updateSpeechStatus(message) {
  if (assistantSpeechStatus) {
    assistantSpeechStatus.textContent = message;
  }
}

async function copyTextToClipboard(text) {
  const clean = String(text || "").trim();
  if (!clean) {
    return false;
  }
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(clean);
    return true;
  }
  textField.value = clean;
  textField.focus();
  textField.select();
  return false;
}

async function refreshTtsStatus() {
  try {
    const response = await fetch("/api/tts/status");
    serverTtsStatus = await parseJsonResponse(response);
    if (serverTtsStatus.backend === "piper" && serverTtsStatus.available) {
      updateSpeechStatus("Piper local preparado.");
    } else if (serverTtsStatus.backend === "piper") {
      updateSpeechStatus("Piper no disponible. Voz automatica omitida para evitar voces no controladas.");
    } else if (serverTtsStatus.backend === "disabled") {
      updateSpeechStatus("TTS desactivado por configuracion.");
    } else {
      updateSpeechStatus("TTS navegador detectado, pero no se usa automaticamente.");
    }
  } catch (error) {
    serverTtsStatus = null;
    updateSpeechStatus(`Estado TTS no disponible: ${error.message}`);
  }
}

function stopCurrentAudio() {
  if (currentServerAudio) {
    currentServerAudio.pause();
    currentServerAudio.currentTime = 0;
    currentServerAudio = null;
  }
  lastPiperSpeechText = "";
  if (speechSynthesisAvailable()) {
    window.speechSynthesis.cancel();
  }
  setDuplexState(mediaRecorder?.state === "recording" ? "listening" : "ready");
}

function microphoneIsRecording() {
  return mediaRecorder?.state === "recording";
}

function recognitionIsActive() {
  return Boolean(activeAsrAbortController);
}

function cancelPendingRecognition() {
  recognitionGeneration += 1;
  activeAsrAbortController?.abort();
  activeAsrAbortController = null;
  return recognitionGeneration;
}

function cancelPendingAssistantSpeech() {
  speechGeneration += 1;
  activeTtsAbortController?.abort();
  activeTtsAbortController = null;
  stopCurrentAudio();
  return speechGeneration;
}

function canStartAssistantSpeech(generation) {
  return generation === speechGeneration && !microphoneIsRecording() && !recognitionIsActive();
}

async function speakAssistantResponse(text, options = {}) {
  const clean = String(text || "").trim();
  const force = Boolean(options.force);
  lastSpokenResponse = clean || lastSpokenResponse;
  if (!clean) {
    updateSpeechStatus("Sin respuesta para reproducir.");
    return;
  }
  if (!assistantSpeechEnabled && !force) {
    updateSpeechStatus("Voz del asistente desactivada.");
    return;
  }
  if (!force && clean === lastPiperSpeechText) {
    return;
  }
  const generation = cancelPendingAssistantSpeech();
  lastPiperSpeechText = clean;
  if (!canStartAssistantSpeech(generation)) {
    lastPiperSpeechText = "";
    updateSpeechStatus("Voz del asistente omitida mientras el microfono esta activo.");
    return;
  }
  if (!serverTtsStatus) {
    await refreshTtsStatus();
  }
  if (!canStartAssistantSpeech(generation)) {
    if (lastPiperSpeechText === clean) {
      lastPiperSpeechText = "";
    }
    return;
  }
  if (serverTtsStatus?.backend === "piper" && serverTtsStatus.available) {
    const controller = new AbortController();
    activeTtsAbortController = controller;
    try {
      updateSpeechStatus("Sintetizando con Piper local...");
      const response = await fetch("/api/tts/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: clean }),
        signal: controller.signal,
      });
      const payload = await parseJsonResponse(response);
      if (payload.audio_url && canStartAssistantSpeech(generation)) {
        const audio = new Audio(payload.audio_url);
        currentServerAudio = audio;
        audio.onplay = () => {
          if (currentServerAudio !== audio) {
            audio.pause();
            return;
          }
          updateSpeechStatus("Hablando con Piper local...");
          setDuplexState("speaking");
        };
        audio.onended = () => {
          if (currentServerAudio !== audio) {
            return;
          }
          currentServerAudio = null;
          if (lastPiperSpeechText === clean) {
            lastPiperSpeechText = "";
          }
          updateSpeechStatus("Respuesta Piper finalizada.");
          setDuplexState(mediaRecorder?.state === "recording" ? "listening" : "ready");
        };
        audio.onerror = () => {
          if (currentServerAudio !== audio) {
            return;
          }
          currentServerAudio = null;
          if (lastPiperSpeechText === clean) {
            lastPiperSpeechText = "";
          }
          updateSpeechStatus("Fallo reproduciendo Piper. No se activa voz del navegador.");
          setDuplexState(mediaRecorder?.state === "recording" ? "listening" : "ready");
        };
        if (canStartAssistantSpeech(generation)) {
          await audio.play();
          return;
        }
        if (currentServerAudio === audio) {
          currentServerAudio = null;
        }
        if (lastPiperSpeechText === clean) {
          lastPiperSpeechText = "";
        }
      }
    } catch (error) {
      if (lastPiperSpeechText === clean) {
        lastPiperSpeechText = "";
      }
      if (error?.name === "AbortError" || !canStartAssistantSpeech(generation)) {
        return;
      }
      updateSpeechStatus(`Piper no disponible: ${error.message}. Voz automatica omitida.`);
      return;
    } finally {
      if (activeTtsAbortController === controller) {
        activeTtsAbortController = null;
      }
    }
  }
  if (lastPiperSpeechText === clean) {
    lastPiperSpeechText = "";
  }
  updateSpeechStatus("Piper local no disponible. No se usa voz del navegador automaticamente.");
}

function initializeSpeechControls() {
  if (assistantSpeechToggle) {
    assistantSpeechToggle.checked = assistantSpeechEnabled;
    assistantSpeechToggle.addEventListener("change", () => {
      assistantSpeechEnabled = assistantSpeechToggle.checked;
      localStorage.setItem("tfgAssistantSpeechEnabled", String(assistantSpeechEnabled));
      if (!assistantSpeechEnabled) {
        cancelPendingAssistantSpeech();
      }
      updateSpeechStatus(
        assistantSpeechEnabled ? "Voz del asistente activada." : "Voz del asistente desactivada."
      );
    });
  }
  if (assistantSpeechButton) {
    assistantSpeechButton.addEventListener("click", () => {
      speakAssistantResponse(lastSpokenResponse || dialogueResponseValue?.textContent, { force: true });
    });
  }
  refreshTtsStatus().catch(() => {
    updateSpeechStatus("Estado TTS no disponible. Revisa Piper local.");
  });
}

async function animatePipeline(untilStage = "confirm") {
  for (const stage of stageOrder) {
    setStage(stage);
    await new Promise((resolve) => window.setTimeout(resolve, 100));
    if (stage === untilStage) {
      break;
    }
  }
  setStage("");
}

async function refreshHeader() {
  const [healthResponse, statusResponse] = await Promise.all([
    fetch("/api/health"),
    fetch("/api/status"),
  ]);
  const health = await parseJsonResponse(healthResponse);
  const status = await parseJsonResponse(statusResponse);
  healthValue.textContent = `Gateway ${health.status}`;
  asrValue.textContent = `ASR ${health.transcriber}`;
  modeValue.textContent = `${health.target_mode || "SIMULATION"} | ${status.mode === "ros_service_proxy" ? "ROS" : "runtime local"}`;
  if (profileValue) {
    profileValue.textContent = `Perfil ${health.deployment_profile || "SIMULATION"}`;
  }
  updateModeSelector(health.deployment_profile || health.target_mode || "SIMULATION");
  executeButton.textContent = health.target_mode === "HARDWARE"
    ? "Confirmar en modo laboratorio seguro"
    : "Confirmar y ejecutar en simulacion";
  microphoneTranscriptionEnabled = health.transcriber !== "mock";
  recordButton.disabled = busy || !microphoneTranscriptionEnabled;
  if (!microphoneTranscriptionEnabled) {
    micValue.textContent = "Micro desactivado en mock";
    asrNotice.hidden = false;
    asrNotice.textContent = "Modo tecnico mock activo: la grabacion no se transcribe y generaria una accion no reconocida. Cierra la demo y abre V2 00 Lanzar demo Voz real.";
  } else {
    asrNotice.hidden = true;
    asrNotice.textContent = "";
  }
}

async function refreshRuntimeContract() {
  if (!runtimeContractList) {
    return;
  }
  const response = await fetch("/api/runtime-contract");
  const payload = await parseJsonResponse(response);
  runtimeContractList.replaceChildren();

  const summary = document.createElement("article");
  summary.className = "lab-plan-item lab-plan-current";
  summary.innerHTML = `
    <span>${payload.deployment_profile || "SIMULATION"}</span>
    <strong>${payload.runtime_strategy || "runtime"}</strong>
    <small>Transporte Go2: ${payload.safety_boundary?.command_transport || "audit_log"} · movimiento real: ${payload.real_motion_enabled ? "habilitado" : "desactivado"}</small>
  `;
  runtimeContractList.appendChild(summary);

  const interfaces = payload.interfaces || {};
  [
    ["hardware_safe_lab", "Seguro real"],
    ["hardware_micro_lab", "Micro-movimiento"],
    ["hardware_mapped_lab", "Navegacion real"],
    ["hardware_arm_lab", "D1 solo simulado (alias)"],
  ].forEach(([key, label]) => {
    const value = interfaces[key];
    if (!value) {
      return;
    }
    const item = document.createElement("article");
    item.className = "lab-plan-item";
    const status = value.status || value.runtime || "documentado";
    const required = (value.required_before_enable || []).slice(0, 3).join(" · ");
    item.innerHTML = `
      <span>${label}</span>
      <strong>${status}</strong>
      <small>${required || value.policy || "Perfil disponible en contrato."}</small>
    `;
    runtimeContractList.appendChild(item);
  });
}

async function refreshSimulationBaseline() {
  if (!simulationBaselineList) {
    return;
  }
  const response = await fetch("/api/simulation-baseline");
  const payload = await parseJsonResponse(response);
  simulationBaselineList.replaceChildren();

  const summary = payload.summary || {};
  const current = payload.current || {};
  const header = document.createElement("article");
  header.className = "baseline-item baseline-current";
  header.innerHTML = `
    <span>${payload.status || "baseline"} | ${payload.version || "sin version"}</span>
    <strong>${payload.scope || "Simulacion HRI sin robot real"}</strong>
    <small>${payload.purpose || "Contrato estable para regresion."}</small>
    <div class="baseline-metrics">
      <span>${summary.runtime_components || 0} stack</span>
      <span>${summary.scenarios || 0} escenarios</span>
      <span>${summary.regression_steps || 0} smokes</span>
      <span>${current.deployment_profile || "SIMULATION"}</span>
    </div>
  `;
  simulationBaselineList.appendChild(header);

  const stack = document.createElement("section");
  stack.className = "baseline-section";
  const stackTitle = document.createElement("h3");
  stackTitle.textContent = "Stack congelado";
  stack.appendChild(stackTitle);
  (payload.runtime_stack || []).slice(0, 5).forEach((component) => {
    const item = document.createElement("article");
    item.className = "baseline-item";
    item.innerHTML = `
      <span>${component.id || "componente"}</span>
      <strong>${component.label || component.id || "Componente"}</strong>
      <small>${component.contract || "Contrato no descrito."}</small>
      <code>${component.evidence || "sin evidencia"}</code>
    `;
    stack.appendChild(item);
  });
  simulationBaselineList.appendChild(stack);

  const regression = document.createElement("section");
  regression.className = "baseline-section";
  const regressionTitle = document.createElement("h3");
  regressionTitle.textContent = "Checklist rapida de regresion";
  regression.appendChild(regressionTitle);
  (payload.quick_regression || []).slice(0, 6).forEach((step) => {
    const item = document.createElement("article");
    item.className = "baseline-item";
    item.innerHTML = `
      <span>${step.id || "step"}</span>
      <strong>${step.label || step.id || "Validacion"}</strong>
      <small>${step.expected || "Debe pasar sin robot real."}</small>
      <code>${step.command || "sin comando"}</code>
    `;
    regression.appendChild(item);
  });
  simulationBaselineList.appendChild(regression);

  const invariants = document.createElement("article");
  invariants.className = "baseline-item baseline-safety";
  invariants.innerHTML = `
    <span>invariantes</span>
    <strong>Seguridad por encima de inteligencia</strong>
    <small>${(payload.safety_invariants || []).slice(0, 4).join(" | ")}</small>
  `;
  simulationBaselineList.appendChild(invariants);
}


async function refreshAssistantCapabilities() {
  if (!assistantCapabilitiesList) {
    return;
  }
  const response = await fetch("/api/assistant-capabilities");
  const payload = await parseJsonResponse(response);
  assistantCapabilitiesList.replaceChildren();

  const header = document.createElement("article");
  header.className = "capability-item capability-current";
  header.innerHTML = `
    <span>${payload.deployment_profile || "SIMULATION"}</span>
    <strong>Grafo cerrado: ${payload.operation_model?.ros_execution_gate || "SafetySupervisor"}</strong>
    <small>${payload.operation_model?.execution_rule || "El orquestador cerrado propone; ROS ejecuta tras seguridad."}</small>
  `;
  assistantCapabilitiesList.appendChild(header);

  (payload.groups || []).forEach((group) => {
    const actions = (group.actions || []).map((item) => item.action).join(", ");
    const item = document.createElement("article");
    item.className = "capability-item";
    item.innerHTML = `
      <span>${group.id || "grupo"}</span>
      <strong>${group.label || "Capacidad"}</strong>
      <small>${group.purpose || ""}</small>
      <small>Acciones: ${actions || "sin acciones"}</small>
    `;
    assistantCapabilitiesList.appendChild(item);
  });

  const objects = Object.entries(payload.objects || {}).slice(0, 8);
  if (objects.length) {
    const objectItem = document.createElement("article");
    objectItem.className = "capability-item";
    objectItem.innerHTML = `
      <span>objetos</span>
      <strong>${objects.map(([, item]) => item.label || "objeto").join(" | ")}</strong>
      <small>Cada clase tiene acciones permitidas y bloqueadas por affordance.</small>
    `;
    assistantCapabilitiesList.appendChild(objectItem);
  }
}

function appendAvailabilityActions(container, title, actions, bucket) {
  const safeActions = (actions || []).slice(0, 5);
  if (!safeActions.length) {
    return;
  }
  const titleRow = document.createElement("article");
  titleRow.className = "availability-action";
  titleRow.dataset.bucket = bucket;
  titleRow.innerHTML = `
    <span>${formatToken(bucket)}</span>
    <strong>${title}</strong>
    <small>${safeActions.length} acciones visibles de este grupo.</small>
  `;
  container.appendChild(titleRow);

  safeActions.forEach((action) => {
    const guidance = action.operator_guidance || {};
    const requirements = Array.isArray(guidance.requirements)
      ? guidance.requirements.slice(0, 3)
      : [];
    const item = document.createElement("article");
    item.className = "availability-action";
    item.dataset.bucket = bucket;
    item.innerHTML = `
      <span>${action.target || "accion"} | ${action.safety || "safety"}</span>
      <strong>${action.action}</strong>
      <small>${action.reason || "Sin razon documentada."}</small>
      <small class="availability-next-step">${guidance.next_step || "Revisar contrato antes de ejecutar."}</small>
      <div class="availability-guidance">
        <span>${guidance.risk_level || "documented"}</span>
        <span>${guidance.operator_prompt || action.example || "robot, estado"}</span>
      </div>
      <div class="availability-requirements">
        ${requirements.map((requirement) => `<span>${requirement}</span>`).join("") || "<span>sin requisito adicional</span>"}
      </div>
    `;
    container.appendChild(item);
  });
}

async function refreshActionAvailability() {
  if (!actionAvailabilityList) {
    return;
  }
  const response = await fetch("/api/action-availability");
  const payload = await parseJsonResponse(response);
  const current = payload.current || {};
  const selectedProfileKey = profileKeyForModeName(selectedModeOption || current.deployment_profile);
  const selectedProfile = (payload.profiles || {})[selectedProfileKey] || payload.current_profile || {};
  const selectedBuckets = selectedProfile.actions_by_bucket || {};
  actionAvailabilityList.replaceChildren();

  const summary = selectedProfile.summary || {};
  const currentCard = document.createElement("article");
  currentCard.className = "availability-current";
  currentCard.innerHTML = `
    <span>Viendo ${selectedProfileKey} | runtime ${current.deployment_profile || "SIMULATION"}</span>
    <strong>${summary.available || 0} disponibles, ${summary.gated || 0} con gate, ${summary.blocked || 0} bloqueadas</strong>
    <small>El filtro no cambia el runtime. Flags reales: movimiento ${current.real_motion_enabled ? "ON" : "OFF"} · navegacion ${current.real_navigation_enabled ? "ON" : "OFF"} · D1 exclusivamente en simulacion</small>
  `;
  actionAvailabilityList.appendChild(currentCard);

  const profileGrid = document.createElement("section");
  profileGrid.className = "availability-profile-grid";
  Object.entries(payload.profiles || {}).forEach(([profileKey, profile]) => {
    const item = document.createElement("article");
    item.className = "availability-profile";
    item.dataset.selected = String(profileKey === selectedProfileKey);
    const profileSummary = profile.summary || {};
    item.innerHTML = `
      <span>${profileKey}</span>
      <strong>${profile.label || profileKey}</strong>
      <div class="availability-metrics">
        <span>A ${profileSummary.available || 0}</span>
        <span>G ${profileSummary.gated || 0}</span>
        <span>P ${profileSummary.pending || 0}</span>
        <span>B ${profileSummary.blocked || 0}</span>
        <span>D ${profileSummary.documented || 0}</span>
      </div>
    `;
    profileGrid.appendChild(item);
  });
  actionAvailabilityList.appendChild(profileGrid);

  const actionList = document.createElement("section");
  actionList.className = "availability-actions";
  appendAvailabilityActions(actionList, "Disponibles en este perfil", selectedBuckets.available, "available");
  appendAvailabilityActions(actionList, "Habilitables con gate explicito", selectedBuckets.gated, "gated");
  appendAvailabilityActions(actionList, "Bloqueadas por perfil", selectedBuckets.blocked, "blocked");
  actionAvailabilityList.appendChild(actionList);
}

async function refreshProjectFraming() {
  if (!projectFramingList) {
    return;
  }
  const response = await fetch("/api/project-framing");
  const payload = await parseJsonResponse(response);
  projectFramingList.replaceChildren();

  const header = document.createElement("article");
  header.className = "lab-plan-item lab-plan-current";
  header.innerHTML = `
    <span>${payload.version || "project-framing"}</span>
    <strong>${payload.title || "Asistente HRI"}</strong>
    <small>${payload.current_focus || ""}</small>
  `;
  projectFramingList.appendChild(header);

  const thesis = document.createElement("article");
  thesis.className = "lab-plan-item";
  thesis.innerHTML = `
    <span>Frontera tecnica</span>
    <strong>Ningun LLM controla ROS</strong>
    <small>${payload.technical_thesis || ""}</small>
  `;
  projectFramingList.appendChild(thesis);

  const argument = document.createElement("article");
  argument.className = "lab-plan-item";
  argument.innerHTML = `
    <span>Argumentario</span>
    <strong>${(payload.review_argument || payload.supervisor_argument || []).slice(0, 2).join(" | ")}</strong>
    <small>Arquitectura: ${(payload.architecture || []).join(" -> ")}</small>
  `;
  projectFramingList.appendChild(argument);
}

async function refreshLabPlan() {
  if (!labPlanList) {
    return;
  }
  const response = await fetch("/api/lab-plan");
  const payload = await parseJsonResponse(response);
  labPlanList.replaceChildren();

  const current = document.createElement("article");
  current.className = "lab-plan-item lab-plan-current";
  current.innerHTML = `
    <span>Perfil activo</span>
    <strong>${payload.current?.deployment_profile || "SIMULATION"}</strong>
    <small>${payload.physical_area?.name || "zona_micro_pruebas"} | ${payload.physical_area?.geofence_rule || ""}</small>
  `;
  labPlanList.appendChild(current);

  (payload.phases || []).forEach((phase) => {
    const item = document.createElement("article");
    item.className = "lab-plan-item";
    const enabled = phase.enabled_by_default ? "activo por defecto" : "pendiente";
    item.innerHTML = `
      <span>${phase.id} | ${enabled}</span>
      <strong>${phase.label}</strong>
      <small>${Array.isArray(phase.allowed) ? `Permitido: ${phase.allowed.join(", ")}` : phase.blocked || "Ver condiciones de entrada"}</small>
    `;
    labPlanList.appendChild(item);
  });

  const markerRow = document.createElement("article");
  markerRow.className = "lab-plan-item";
  const markerLabels = (payload.markers || [])
    .map((marker) => `${marker.id}: ${marker.physical_label}`)
    .join(" | ");
  markerRow.innerHTML = `
    <span>Marcadores fisicos</span>
    <strong>${markerLabels || "pendientes"}</strong>
    <small>Imprimir grandes, verticales y sin pedir aproximacion autonoma hasta calibrar TF/camara.</small>
  `;
  labPlanList.appendChild(markerRow);
}

async function refreshLabDayBrief() {
  if (!labDayBriefList) {
    return;
  }
  const response = await fetch("/api/lab-day-brief");
  const payload = await parseJsonResponse(response);
  labDayBriefList.replaceChildren();

  const header = document.createElement("article");
  header.className = "lab-plan-item lab-plan-current";
  header.innerHTML = `
    <span>${payload.current?.deployment_profile || "SIMULATION"} | ${payload.version || "brief"}</span>
    <strong>${payload.title || "Sesion laboratorio"}</strong>
    <small>${payload.principle || ""}</small>
  `;
  labDayBriefList.appendChild(header);

  const commands = payload.launch_commands || {};
  const commandItem = document.createElement("article");
  commandItem.className = "lab-plan-item";
  commandItem.innerHTML = `
    <span>Lanzamiento recomendado</span>
    <strong>${commands.before_robot || "./scripts/go2_lab_day.sh prepare"}</strong>
    <small>Con robot: ${commands.full_safe_session || "./scripts/go2_lab_day.sh session --interface enp2s0 --backend whisper"}</small>
    <small>Parada: ${commands.stop || "./scripts/go2_lab_day.sh stop"}</small>
  `;
  labDayBriefList.appendChild(commandItem);

  (payload.presentation_flow || []).slice(0, 4).forEach((step) => {
    const item = document.createElement("article");
    item.className = "lab-plan-item";
    item.innerHTML = `
      <span>${step.id || "paso"}</span>
      <strong>${step.say || "Explicar fase"}</strong>
      <small>Mostrar: ${step.show || "panel /demo"}</small>
      <small>Exito: ${step.success || "fase comprendida"}</small>
    `;
    labDayBriefList.appendChild(item);
  });
}

async function refreshLabVoiceCheatsheet() {
  if (!labVoiceCheatsheetList) {
    return;
  }
  const response = await fetch("/api/lab-voice-cheatsheet");
  const payload = await parseJsonResponse(response);
  labVoiceCheatsheetList.replaceChildren();

  const groups = [
    ["Seguro ahora", payload.hardware_safe_now || []],
    ["Reconocido pero bloqueado", payload.hardware_recognized_but_blocked || []],
    ["Solo simulacion", payload.simulation_only || []],
    ["Dialogo objetos", payload.object_dialogue || []],
  ];

  groups.forEach(([label, phrases]) => {
    const item = document.createElement("article");
    item.className = "lab-plan-item";
    const preview = phrases
      .slice(0, 4)
      .map((entry) => entry.phrase || entry.intent || entry.expected)
      .join(" | ");
    item.innerHTML = `
      <span>${payload.current?.deployment_profile || "SIMULATION"}</span>
      <strong>${label}</strong>
      <small>${preview || "sin frases"}</small>
    `;
    labVoiceCheatsheetList.appendChild(item);
  });
}

async function refreshLabInteractionKit() {
  if (!labKitList) {
    return;
  }
  const response = await fetch("/api/lab-interaction-kit");
  const payload = await parseJsonResponse(response);
  labKitList.replaceChildren();

  const current = document.createElement("article");
  current.className = "lab-plan-item lab-plan-current";
  current.innerHTML = `
    <span>${payload.current?.deployment_profile || "SIMULATION"}</span>
    <strong>Objetos portables para HRI real</strong>
    <small>${payload.purpose || "Kit fisico controlado para laboratorio de robotica."}</small>
  `;
  labKitList.appendChild(current);

  (payload.items || []).slice(0, 7).forEach((kitItem) => {
    const item = document.createElement("article");
    item.className = "lab-plan-item";
    const examples = (kitItem.voice_examples || []).slice(0, 2).join(" | ");
    const blocked = (kitItem.blocked || []).slice(0, 3).join(", ");
    item.innerHTML = `
      <span>${kitItem.recommended_phase || "lab_readonly"} | ${kitItem.hri_class}</span>
      <strong>${kitItem.physical_item || kitItem.id}</strong>
      <small>${kitItem.why || ""}</small>
      <small>Voz: ${examples || "sin ejemplos"}</small>
      <small>Bloqueado: ${blocked || "segun SafetySupervisor"}</small>
    `;
    labKitList.appendChild(item);
  });
}

async function refreshLabSessionChecklist() {
  if (!labSessionList) {
    return;
  }
  const response = await fetch("/api/lab-session-checklist");
  const payload = await parseJsonResponse(response);
  labSessionList.replaceChildren();

  const current = document.createElement("article");
  current.className = "lab-plan-item lab-plan-current";
  current.innerHTML = `
    <span>${payload.current?.deployment_profile || "SIMULATION"} | ${payload.required_profile || "HARDWARE_SAFE_LAB"}</span>
    <strong>Regla de abort</strong>
    <small>${payload.abort_rule || "si algo falla, parar y no avanzar de fase"}</small>
  `;
  labSessionList.appendChild(current);

  (payload.stages || []).forEach((stage) => {
    const item = document.createElement("article");
    item.className = "lab-plan-item";
    const checks = (stage.checks || []).slice(0, 3).join(" | ");
    const voice = (stage.voice || stage.commands || []).slice(0, 3).join(" | ");
    item.innerHTML = `
      <span>${stage.id} | ${stage.gate || "fase guiada"}</span>
      <strong>${stage.label || stage.id}</strong>
      <small>Checks: ${checks || "ver documento"}</small>
      <small>Uso: ${voice || "sin comandos de voz"}</small>
      <small>Salida: ${stage.pass_condition || "no avanzar si falla"}</small>
    `;
    labSessionList.appendChild(item);
  });
}

async function refreshEnvironment() {
  if (!environmentList) {
    return;
  }
  const response = await fetch("/api/environment");
  const payload = await parseJsonResponse(response);
  const zones = payload.known_zones || [];
  environmentList.replaceChildren();
  if (!zones.length) {
    const empty = document.createElement("p");
    empty.className = "status-line";
    empty.textContent = "Sin zonas registradas.";
    environmentList.appendChild(empty);
    return;
  }
  zones.slice(0, 8).forEach((zone) => {
    const article = document.createElement("article");
    article.className = "environment-item";
    const title = document.createElement("strong");
    title.textContent = zone.label || zone.name;
    const meta = document.createElement("span");
    const validated = zone.validated ? "validada" : "pendiente";
    meta.textContent = `${zone.kind || "zona"} | ${validated} | (${zone.x_m}, ${zone.y_m})`;
    article.appendChild(meta);
    article.appendChild(title);
    environmentList.appendChild(article);
  });
}

async function refreshDialoguePlaybooks() {
  if (!dialoguePlaybooksList) {
    return;
  }
  const response = await fetch("/api/dialogue-playbooks");
  const payload = await parseJsonResponse(response);
  const scenarios = payload.scenarios || [];
  dialoguePlaybooksList.replaceChildren();
  if (!scenarios.length) {
    const empty = document.createElement("p");
    empty.className = "status-line";
    empty.textContent = "Sin playbooks HRI cargados.";
    dialoguePlaybooksList.appendChild(empty);
    return;
  }

  scenarios.slice(0, 10).forEach((scenario) => {
    const firstTurn = scenario.turns?.[0]?.text || "";
    const article = document.createElement("article");
    article.className = "playbook-item";
    article.innerHTML = `
      <span>${scenario.profile || "SIMULATION"} | ${scenario.turns?.length || 0} turno(s)</span>
      <strong>${formatToken(scenario.id || "playbook")}</strong>
      <small>${firstTurn || "Sin frase inicial"}</small>
    `;
    if (firstTurn) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Probar primera frase";
      button.addEventListener("click", async () => {
        textField.value = firstTurn;
        await previewText(firstTurn);
      });
      article.appendChild(button);
    }
    dialoguePlaybooksList.appendChild(article);
  });
}

async function refreshOperatorLaunchers() {
  if (!operatorLauncherList) {
    return;
  }
  const response = await fetch("/api/operator-launchers");
  const payload = await parseJsonResponse(response);
  const groups = payload.groups || [];
  operatorLauncherList.replaceChildren();

  const policy = document.createElement("article");
  policy.className = "launcher-policy";
  policy.innerHTML = `
    <strong>${payload.current?.deployment_profile || "SIMULATION"} | navegador seguro</strong>
    <span>${payload.browser_execution_policy || "La consola muestra comandos, pero no ejecuta shell local."}</span>
  `;
  operatorLauncherList.appendChild(policy);

  groups.forEach((group) => {
    const section = document.createElement("section");
    section.className = "launcher-group";
    const title = document.createElement("h3");
    title.textContent = group.label || formatToken(group.id);
    section.appendChild(title);

    (group.items || []).forEach((item) => {
      const card = document.createElement("article");
      card.className = "launcher-card";
      card.dataset.mode = item.mode || "OFFLINE";

      const meta = document.createElement("span");
      meta.textContent = `${item.mode || "OFFLINE"} | ${item.safety || "documentado"}`;

      const label = document.createElement("strong");
      label.textContent = item.label || item.id || "Lanzador";

      const purpose = document.createElement("small");
      purpose.textContent = item.purpose || "Sin descripcion.";

      const command = document.createElement("code");
      command.textContent = item.command || item.desktop || "sin comando";

      const actions = document.createElement("div");
      actions.className = "launcher-actions";

      const copyButton = document.createElement("button");
      copyButton.type = "button";
      copyButton.textContent = "Copiar";
      copyButton.addEventListener("click", async () => {
        try {
          const copied = await copyTextToClipboard(item.command || item.desktop || "");
          recordingStatus.textContent = copied
            ? `Copiado: ${item.label || item.id}`
            : `Comando cargado en el cuadro de texto: ${item.label || item.id}`;
        } catch (error) {
          recordingStatus.textContent = `No se pudo copiar: ${error.message}`;
        }
      });
      actions.appendChild(copyButton);

      if (String(item.command || "").trim().toLowerCase().startsWith("robot")) {
        const useButton = document.createElement("button");
        useButton.type = "button";
        useButton.textContent = "Previsualizar voz";
        useButton.addEventListener("click", async () => {
          textField.value = item.command;
          await previewText(item.command);
        });
        actions.appendChild(useButton);
      }

      if (item.desktop) {
        const desktop = document.createElement("span");
        desktop.className = "launcher-desktop";
        desktop.textContent = item.desktop;
        card.appendChild(desktop);
      }

      card.appendChild(meta);
      card.appendChild(label);
      card.appendChild(purpose);
      card.appendChild(command);
      card.appendChild(actions);
      section.appendChild(card);
    });
    operatorLauncherList.appendChild(section);
  });
}

function updateOutcomeBadge(kind, label) {
  outcomeBadge.textContent = label;
  outcomeBadge.dataset.tone = kind;
}

function hardwareConfirmationFromPayload(payload) {
  const confirmation = payload?.hardware_confirmation;
  return confirmation && typeof confirmation === "object" ? confirmation : null;
}

function resetHardwareConfirmation(message = "", options = {}) {
  if (hardwareConfirmationExpiryTimer) {
    window.clearTimeout(hardwareConfirmationExpiryTimer);
    hardwareConfirmationExpiryTimer = null;
  }
  pendingHardwareConfirmation = null;
  executeButton.textContent = executeButtonLabel;
  clearButton.textContent = clearButtonLabel;
  if (options.disableExecute) {
    executeButton.disabled = true;
  }
  if (message) {
    recordingStatus.textContent = message;
  }
}

function activeHardwareConfirmation(commandText) {
  if (!pendingHardwareConfirmation) {
    return null;
  }
  if (
    pendingHardwareConfirmation.sessionId !== dialogueSessionId
    || pendingHardwareConfirmation.commandText !== commandText
  ) {
    resetHardwareConfirmation();
    return null;
  }
  return pendingHardwareConfirmation;
}

function renderHardwareConfirmation(confirmation, commandText) {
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
      ? "La confirmacion de hardware ha caducado. Previsualiza la orden de nuevo."
      : "La confirmacion de hardware ya no esta disponible. Previsualiza la orden de nuevo.";
    resetHardwareConfirmation(message, { disableExecute: true });
    executionStatus.textContent = message;
    return false;
  }

  pendingHardwareConfirmation = {
    challengeId,
    browserRequestToken,
    commandText,
    sessionId: dialogueSessionId,
  };
  if (hardwareConfirmationExpiryTimer) {
    window.clearTimeout(hardwareConfirmationExpiryTimer);
  }
  if (Number.isFinite(expiresInSeconds) && expiresInSeconds > 0) {
    hardwareConfirmationExpiryTimer = window.setTimeout(() => {
      const message = "La confirmacion de hardware ha caducado. No se ha enviado ninguna orden.";
      resetHardwareConfirmation(message, { disableExecute: true });
      executionStatus.textContent = message;
    }, Math.max(100, Math.ceil(expiresInSeconds * 1000)));
  }

  const nextStep = Math.min(requiredConfirmations, confirmationCount + 1);
  const expiry = Number.isFinite(expiresInSeconds) && expiresInSeconds > 0
    ? ` Caduca en ${Math.ceil(expiresInSeconds)} s.`
    : "";
  const message = `Hardware: paso ${confirmationCount} de ${requiredConfirmations} registrado; quedan ${remainingConfirmations}. Pulsa Confirmar paso ${nextStep} de ${requiredConfirmations}.${expiry}`;
  executeButton.textContent = `Confirmar paso ${nextStep} de ${requiredConfirmations}`;
  clearButton.textContent = "Cancelar confirmacion";
  executeButton.disabled = false;
  updateOutcomeBadge("confirm", "hardware");
  setOperationalState("awaiting_confirmation", "La orden sigue retenida hasta una nueva confirmacion manual.");
  executionStatus.textContent = "Orden retenida: confirma el paso indicado manualmente.";
  recordingStatus.textContent = message;
  payloadValue.textContent = `${message}\nOrden retenida: ${commandText}`;
  return true;
}

function summarizeSafety(payload) {
  const safety = payload.safety || payload.outcome?.safety;
  if (safety?.reason) {
    return `${formatToken(safety.safety_level)} | ${safety.reason}`;
  }
  if (payload.outcome?.requires_confirmation || payload.preview?.requires_confirmation) {
    return "confirmacion humana requerida";
  }
  if (payload.outcome?.executed) {
    return "validado y ejecutado";
  }
  return "validado para previsualizacion";
}

function updatePreview(payload) {
  previewPayload = payload;
  const command = payload.command || {};
  const params = command.parameters || {};
  const transcript = payload.transcription?.transcript || command.raw_text || "";
  transcriptValue.textContent = transcript || "Sin texto reconocido.";
  intentValue.textContent = `${formatToken(command.action)} -> ${formatToken(command.target)}`;
  paramsValue.textContent = Object.keys(params).length ? JSON.stringify(params) : "sin parametros";
  safetyValue.textContent = summarizeSafety(payload);
  payloadValue.textContent = JSON.stringify(payload, null, 2);
  textField.value = transcript || textField.value;

  if (command.action === "unknown") {
    updateOutcomeBadge("unknown", "no reconocido");
    setOperationalState("blocked", "No se ha reconocido una accion valida. Corrige la frase antes de continuar.");
    executeButton.disabled = true;
  } else if (payload.safety?.allowed === false) {
    updateOutcomeBadge("blocked", "bloqueado seguridad");
    setOperationalState("blocked", summarizeSafety(payload));
    executeButton.disabled = true;
  } else if (payload.preview?.requires_confirmation) {
    updateOutcomeBadge("confirm", "requiere confirmar");
    setOperationalState("awaiting_confirmation");
    executeButton.disabled = false;
  } else {
    updateOutcomeBadge("ok", "listo");
    setOperationalState("awaiting_confirmation");
    executeButton.disabled = false;
  }
}

function updateDialogue(payload) {
  if (!dialogueResponseValue || !dialogueStateValue || !dialogueOptionsValue) {
    return;
  }
  dialogueResponseValue.textContent = payload.spoken_response || "Sin respuesta proactiva.";
  lastSpokenResponse = dialogueResponseValue.textContent;
  const formalState = payload.formal_state || payload.graph_node || "idle";
  const graphNode = payload.graph_node && payload.graph_node !== formalState ? ` / ${payload.graph_node}` : "";
  dialogueStateValue.textContent = `${formalState}${graphNode}`;
  if (semanticFrameValue) {
    const frame = payload.semantic_frame || {};
    const bits = [
      frame.intent_type ? `intencion=${formatToken(frame.intent_type)}` : null,
      frame.object_descriptor || frame.object_label
        ? `objetivo=${frame.object_descriptor || frame.object_label}` : null,
      frame.requested_action ? `accion=${formatToken(frame.requested_action)}` : null,
      frame.execution_contract ? `contrato=${formatToken(frame.execution_contract)}` : null,
      frame.motion_required ? "movimiento=si" : "movimiento=no",
      frame.contact_required ? "contacto=si" : "contacto=no",
    ].filter(Boolean);
    semanticFrameValue.textContent = bits.length ? bits.join(" | ") : "sin interpretacion";
  }
  const objectName = payload.object_descriptor || payload.object_label;
  const objectLabel = objectName ? `Objeto: ${objectName}. ` : "";
  const structuredOptions = payload.next_step_options || [];
  const options = structuredOptions.length
    ? structuredOptions.map((option) => {
      const command = option.command_text ? ` -> ${option.command_text}` : "";
      const disabled = option.enabled === false ? " [pendiente]" : "";
      return `${option.label || formatToken(option.id)}${command}${disabled}`;
    })
    : payload.suggested_replies || payload.object_allowed_actions || [];
  dialogueOptionsValue.textContent = `${objectLabel}${options.length ? options.join(" | ") : "sin sugerencias"}`;
  if (dialogueSafetyLockValue) {
    const lock = payload.safety_lock || "";
    dialogueSafetyLockValue.textContent = lock ? `activo: ${formatToken(lock)}` : "sin bloqueo activo";
    dialogueSafetyLockValue.parentElement.dataset.lock = lock ? "active" : "clear";
  }
}

function actionNeedsRuntimeCompletion(action) {
  return longRunningActionNames.has(String(action || ""));
}

function executionNarration(payload) {
  const outcome = payload.outcome || {};
  const command = payload.command || {};
  const action = command.action || "accion";
  const actionLabel = actionSpeechLabels[action] || formatToken(action);
  if (outcome.executed) {
    if (action === "stop" && (runtimeActionInProgress || runtimeCancellationPending)) {
      const trackedAction = runtimeActionInProgress || runtimeCancellationPending;
      return `Solicitud de parada enviada para ${trackedAction.label || "la tarea activa"}. Confirmare la cancelacion cuando el runtime publique su estado final.`;
    }
    if (actionNeedsRuntimeCompletion(action)) {
      return `Orden aceptada. He iniciado ${actionLabel}. Observa Gazebo y RViz hasta que el robot termine; no doy la tarea por completada en la voz hasta ver el resultado.`;
    }
    return `Accion completada: ${actionLabel}.`;
  }
  if (outcome.requires_confirmation) {
    return "La orden necesita confirmacion humana antes de ejecutarse.";
  }
  return outcome.message || "No puedo ejecutar esa orden con la politica de seguridad actual.";
}

function updateDialogueAfterExecution(payload) {
  const message = executionNarration(payload);
  lastSpokenResponse = message;
  if (dialogueResponseValue) {
    dialogueResponseValue.textContent = message;
  }
  if (dialogueOptionsValue) {
    const action = payload.command?.action || "";
    dialogueOptionsValue.textContent = action === "stop"
      && (runtimeActionInProgress || runtimeCancellationPending)
      ? "Espera el estado ROS final | estado | parada de emergencia"
      : actionNeedsRuntimeCompletion(action)
      ? "Espera el resultado visual | estado | parada de emergencia"
      : "estado | nueva tarea | repetir respuesta";
  }
}

async function previewDialogue(text) {
  const clean = text.trim();
  if (!clean) {
    return null;
  }
  const response = await fetch("/api/dialogue-turn", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      text: clean,
      session_id: dialogueSessionId,
      source: "demo_dialogue",
    }),
  });
  const payload = await parseJsonResponse(response);
  dialoguePreviewPayload = payload;
  updateDialogue(payload);
  await speakAssistantResponse(payload.spoken_response);
  return payload;
}

function applyDialogueExecutionGate(dialogue) {
  if (!dialogue || dialogue.error) {
    executeButton.disabled = true;
    updateOutcomeBadge("blocked", "sin candidato HRI");
    setOperationalState("blocked", "No se ha generado un candidato HRI ejecutable. Revisa el texto y el contexto.");
    return;
  }
  if (dialogue.blocked) {
    executeButton.disabled = true;
    updateOutcomeBadge("blocked", "bloqueo HRI");
    setOperationalState("blocked", dialogue.spoken_response || "El grafo HRI ha bloqueado la accion solicitada.");
    if (dialogue.safety_lock) {
      safetyValue.textContent = `sesion bloqueada: ${formatToken(dialogue.safety_lock)}`;
    }
    return;
  }
  if (dialogue.runtime_cancel_requested || dialogue.runtime_cancel?.requested) {
    const dispatched = dialogue.runtime_cancel?.dispatched !== false;
    const message = dialogue.spoken_response
      || "Solicitud de parada enviada. Confirmare el resultado cuando el runtime publique su estado final.";
    updateOutcomeBadge(dispatched ? "ok" : "blocked", dispatched ? "solicitud enviada" : "fallo");
    setOperationalState(dispatched ? "executing" : "blocked", message);
    executionStatus.textContent = dispatched
      ? "Solicitud de parada enviada. Espera el estado ROS final antes de continuar."
      : "No se pudo enviar la solicitud de parada.";
    executeButton.disabled = true;
    return;
  }
  if (!dialogue.execution_ready || !dialogue.candidate_command_text) {
    executeButton.disabled = true;
    updateOutcomeBadge("confirm", "solo dialogo");
    setOperationalState("ready", "Respuesta conversacional completada. No hay ninguna orden pendiente para ROS.");
    return;
  }
  setOperationalState("awaiting_confirmation");
}

function updateExecution(payload) {
  const outcome = payload.outcome || {};
  const action = payload.command?.action || "";
  payloadValue.textContent = JSON.stringify(payload, null, 2);
  if (outcome.executed) {
    if (actionNeedsRuntimeCompletion(action)) {
      beginRuntimeAction(payload);
      updateOutcomeBadge("ok", "iniciado");
      setOperationalState("executing", "Orden aceptada por el runtime. La finalizacion se confirma observando Gazebo/RViz y el estado ROS.");
      executionStatus.textContent = "Orden enviada. Espera a que Gazebo/RViz muestren el resultado antes de encadenar otra tarea.";
    } else {
      updateOutcomeBadge("ok", "ejecutado");
      if (action === "stop" && (runtimeActionInProgress || runtimeCancellationPending)) {
        const trackedAction = runtimeActionInProgress || runtimeCancellationPending;
        updateOutcomeBadge("ok", "solicitud enviada");
        setOperationalState(
          "executing",
          `Solicitud de parada enviada para ${trackedAction.label || "la tarea activa"}. Esperando el estado ROS final.`
        );
        executionStatus.textContent = "Parada solicitada. La confirmacion final llegara por SSE/action_state.";
      } else if (runtimeActionInProgress && action !== "stop") {
        setOperationalState("executing", `Consulta ejecutada. Sigue activa la tarea: ${runtimeActionInProgress.label}.`);
        executionStatus.textContent = `Consulta ejecutada. No se libera la tarea en curso: ${runtimeActionInProgress.label}.`;
      } else {
        setOperationalState("ready", "Accion instantanea completada. El sistema queda preparado para la siguiente orden.");
        executionStatus.textContent = "Ejecutado.";
      }
    }
  } else if (outcome.requires_confirmation) {
    updateOutcomeBadge("confirm", "confirmar");
    setOperationalState("awaiting_confirmation");
    executionStatus.textContent = "No ejecutado: falta confirmacion humana.";
  } else {
    updateOutcomeBadge("blocked", "bloqueado");
    setOperationalState("blocked", outcome.message || "La politica de seguridad ha rechazado la accion.");
    executionStatus.textContent = outcome.message || "No ejecutado.";
  }
}

function maybeHandleShortReply(clean) {
  const normalized = normalizeCommandText(clean);
  const confirmWords = /^(si|vale|dale|ok|okey|confirmo|confirmar|adelante|hazlo)$/;
  const cancelWords = /^(no|cancela|cancelar|dejalo|olvidalo|nada)$/;
  if (confirmWords.test(normalized)) {
    if (pendingHardwareConfirmation) {
      recordingStatus.textContent = "La confirmacion de hardware requiere pulsar el boton del paso indicado.";
      return true;
    }
    const ready = Boolean(
      dialoguePreviewPayload?.execution_ready
      && dialoguePreviewPayload?.candidate_command_text
      && !executeButton.disabled
    );
    if (ready) {
      recordingStatus.textContent = "Confirmacion por voz aceptada. Ejecutando la orden previsualizada.";
      executePreview();
    } else {
      recordingStatus.textContent = "No hay ninguna orden previsualizada que confirmar. Dime que quieres que haga.";
    }
    return true;
  }
  if (cancelWords.test(normalized) && !runtimeActionInProgress) {
    pendingCandidateText = "";
    resetHardwareConfirmation();
    discardCandidate();
    recordingStatus.textContent = "Orden descartada. Puedes pedirme otra cosa cuando quieras.";
    return true;
  }
  return false;
}

function resolveRepeatRequest(clean) {
  const normalized = normalizeCommandText(clean);
  if (!/(^|\s)(repite|repitelo|otra vez|de nuevo)($|\s)/.test(normalized)) {
    return clean;
  }
  if (!lastExecutedCommandText) {
    recordingStatus.textContent = "No hay una orden anterior que repetir todavia.";
    return clean;
  }
  recordingStatus.textContent = `Repitiendo la ultima orden: "${lastExecutedCommandText}". Revisa y confirma.`;
  textField.value = lastExecutedCommandText;
  return lastExecutedCommandText;
}

async function previewText(text) {
  let clean = text.trim();
  if (!clean || busy) {
    return;
  }
  if (pendingHardwareConfirmation && clean !== pendingHardwareConfirmation.commandText) {
    resetHardwareConfirmation();
  }
  if (maybeHandleShortReply(clean)) {
    return;
  }
  clean = resolveRepeatRequest(clean);
  if (clean === lastPreviewedText && Date.now() - lastPreviewAt < 2500) {
    recordingStatus.textContent = "Ya estoy procesando esa misma orden. Dame un segundo.";
    return;
  }
  lastPreviewedText = clean;
  lastPreviewAt = Date.now();
  if (blockIfRuntimeActionInProgress(clean, "orden escrita")) {
    return;
  }
  setBusy(true);
  setOperationalState("interpreting");
  recordingStatus.textContent = "Previsualizando comando...";
  try {
    await animatePipeline("confirm");
    const response = await fetch("/api/preview-command", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: clean, source: "demo_preview" }),
    });
    const payload = await parseJsonResponse(response);
    updatePreview(payload);
    const dialogue = await previewDialogue(clean).catch((error) => ({ error: error.message }));
    if (dialogue) {
      payloadValue.textContent = JSON.stringify({ ...payload, dialogue }, null, 2);
      applyDialogueExecutionGate(dialogue);
    }
    await refreshActivity();
    recordingStatus.textContent = dialogue?.runtime_cancel_requested
      ? (dialogue.spoken_response || "Solicitud de parada enviada; espero el estado final del runtime.")
      : "Revisa la intencion y pulsa ejecutar si es correcto.";
    if (dialogue?.runtime_cancel_requested) {
      speakAssistantResponse(lastSpokenResponse).catch(() => {});
    }
  } catch (error) {
    recordingStatus.textContent = `Error: ${error.message}`;
    updateOutcomeBadge("blocked", "error");
    setOperationalState("blocked", `No se pudo interpretar la orden: ${error.message}`);
  } finally {
    setBusy(false);
  }
}

async function previewAudio(blob) {
  if (busy) {
    return;
  }
  const generation = cancelPendingRecognition();
  cancelPendingAssistantSpeech();
  const controller = new AbortController();
  activeAsrAbortController = controller;
  const formData = new FormData();
  const extension = extensionForMimeType(blob.type || "audio/webm");
  formData.append("audio", blob, `voice-command.${extension}`);

  setBusy(true);
  setOperationalState("interpreting", "Transcribiendo audio y validando la orden antes de tocar ROS.");
  recordingStatus.textContent = `Transcribiendo audio (${Math.round(blob.size / 1024)} KB)...`;
  try {
    await animatePipeline("confirm");
    const response = await fetch("/api/audio-preview", {
      method: "POST",
      body: formData,
      signal: controller.signal,
    });
    const payload = await parseJsonResponse(response);
    if (generation !== recognitionGeneration) {
      return;
    }
    const transcript = payload.transcription?.transcript || "";
    if (maybeHandleShortReply(transcript)) {
      return;
    }
    if (blockIfRuntimeActionInProgress(transcript, "orden de voz")) {
      updatePreview(payload);
      return;
    }
    updatePreview(payload);
    const dialogue = await previewDialogue(transcript).catch((error) => ({ error: error.message }));
    if (dialogue) {
      payloadValue.textContent = JSON.stringify({ ...payload, dialogue }, null, 2);
      applyDialogueExecutionGate(dialogue);
    }
    await refreshActivity();
    recordingStatus.textContent = "Audio interpretado. Confirma antes de ejecutar.";
  } catch (error) {
    if (error?.name === "AbortError" || generation !== recognitionGeneration) {
      return;
    }
    recordingStatus.textContent = `Error audio: ${error.message}`;
    updateOutcomeBadge("blocked", "error audio");
    setOperationalState("blocked", `No se pudo procesar el audio: ${error.message}`);
  } finally {
    if (activeAsrAbortController === controller) {
      activeAsrAbortController = null;
    }
    if (generation === recognitionGeneration) {
      setBusy(false);
    }
  }
}

async function executePreview() {
  if (!previewPayload || !dialoguePreviewPayload?.candidate_command_text || busy) {
    return;
  }
  const candidateCommandText = dialoguePreviewPayload.candidate_command_text;
  const hardwareConfirmation = activeHardwareConfirmation(candidateCommandText);
  setBusy(true);
  setOperationalState("executing");
  executionStatus.textContent = "Confirmando candidato HRI y enviando orden acotada a ROS...";
  try {
    await animatePipeline("runtime");
    const response = await fetch("/api/dialogue-execute", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(hardwareConfirmation
          ? { "X-TFG-Hardware-Token": hardwareConfirmation.browserRequestToken }
          : {}),
      },
      body: JSON.stringify({
        session_id: dialogueSessionId,
        expected_command_text: candidateCommandText,
        explicit_confirm: true,
        source: "demo_dialogue_confirmed",
        ...(hardwareConfirmation
          ? {
            hardware_challenge_id: hardwareConfirmation.challengeId,
            hardware_confirm: true,
          }
          : {}),
      }),
    });
    const payload = await parseJsonResponse(response);
    const executionPayload = payload.execution || payload;
    if (renderHardwareConfirmation(hardwareConfirmationFromPayload(payload) || hardwareConfirmationFromPayload(executionPayload), candidateCommandText)) {
      return;
    }
    resetHardwareConfirmation();
    lastExecutedCommandText = candidateCommandText;
    refreshServerQueue().catch(() => {});
    updateExecution(executionPayload);
    updateDialogueAfterExecution(executionPayload);
    await speakAssistantResponse(lastSpokenResponse);
    payloadValue.textContent = JSON.stringify(payload, null, 2);
    dialoguePreviewPayload = null;
    previewPayload = null;
    executeButton.disabled = true;
    await refreshHeader();
    await refreshActivity();
    await refreshEnvironment();
  } catch (error) {
    if (error.detail?.code === "runtime_busy") {
      pendingCandidateText = candidateCommandText;
      refreshServerQueue().catch(() => {});
      executionStatus.textContent = `${error.detail.reason} Guardo tu orden y te la ofrezco al terminar.`;
      updateOutcomeBadge("confirm", "espera");
      setOperationalState("executing", "El runtime sigue ocupado; tu orden queda pendiente.");
    } else {
      executionStatus.textContent = `Error ejecucion: ${error.message}`;
      updateOutcomeBadge("blocked", "error");
      setOperationalState("blocked", `El runtime no pudo completar la ejecucion: ${error.message}`);
    }
  } finally {
    setBusy(false);
  }
}

async function executeImmediateCommand(text) {
  const priorityStop = /(?:para|stop|aborta|cancela)/i.test(text);
  if (busy && !priorityStop) {
    return;
  }
  if (priorityStop) {
    resetHardwareConfirmation();
    cancelPendingRecognition();
    cancelPendingAssistantSpeech();
  }
  if (blockIfRuntimeActionInProgress(text, "orden prioritaria")) {
    return;
  }
  setBusy(true);
  setOperationalState("executing", "Procesando una orden prioritaria validada por la politica de seguridad.");
  executionStatus.textContent = "Ejecutando orden prioritaria...";
  try {
    await animatePipeline("runtime");
    const response = await fetch("/api/text-command", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        auto_confirm: true,
        source: "demo_priority",
      }),
    });
    const payload = await parseJsonResponse(response);
    updatePreview({
      transcription: payload.transcription,
      command: payload.command,
      outcome: payload.outcome,
    });
    updateExecution(payload);
    updateDialogueAfterExecution(payload);
    await speakAssistantResponse(lastSpokenResponse);
    await refreshHeader();
    await refreshActivity();
    await refreshEnvironment();
  } catch (error) {
    executionStatus.textContent = `Error orden prioritaria: ${error.message}`;
    updateOutcomeBadge("blocked", "error");
    setOperationalState("blocked", `La orden prioritaria ha fallado: ${error.message}`);
  } finally {
    setBusy(false);
  }
}

async function executeHardStop() {
  const runtimeStopRequested = rememberRuntimeCancellationRequest();
  resetHardwareConfirmation();
  cancelPendingRecognition();
  cancelPendingAssistantSpeech();
  pendingCandidateText = "";
  pushCommandTimeline("PARADA EXTREMA", "emergencia", "Stop directo enviado al runtime.");
  executionStatus.textContent = "PARADA EXTREMA: enviando stop directo sin navegar a zona segura...";
  updateOutcomeBadge("blocked", "parando");
  setOperationalState("emergency");
  setBusy(true);
  try {
    setStage("runtime");
    const response = await fetch("/api/emergency-stop", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
    const payload = await parseJsonResponse(response);
    const cancellationSettled = runtimeStopRequested
      && !runtimeActionInProgress
      && !runtimeCancellationPending;
    if (!cancellationSettled) {
      updatePreview({
        transcription: payload.transcription,
        command: payload.command,
        outcome: payload.outcome,
      });
      updateExecution(payload);
      updateDialogueAfterExecution(payload);
      executionStatus.textContent = runtimeStopRequested
        ? "Parada extrema enviada. Espera el estado ROS final; no se inicia ruta nueva."
        : "Parada extrema enviada. No se inicia ruta nueva; revisa que /cmd_vel quede a cero.";
      await speakAssistantResponse(lastSpokenResponse || "Parada extrema enviada. Revisa visualmente que el robot queda detenido.");
      updateOutcomeBadge("blocked", "stop enviado");
      setOperationalState("emergency");
    }
    await refreshHeader();
    await refreshActivity();
    await refreshEnvironment();
  } catch (error) {
    executionStatus.textContent = `Fallo en parada extrema: ${error.message}`;
    updateOutcomeBadge("blocked", "stop fallo");
    setOperationalState("emergency", `Fallo al confirmar STOP: ${error.message}. Verifica /cmd_vel y usa el mando fisico.`);
  } finally {
    setStage("");
    setBusy(false);
  }
}

async function refreshActivity() {
  const response = await fetch("/api/activity/recent?limit=6");
  const payload = await parseJsonResponse(response);
  const items = payload.items || [];
  activityList.replaceChildren();
  if (!items.length) {
    const empty = document.createElement("p");
    empty.className = "status-line";
    empty.textContent = "Sin eventos cargados.";
    activityList.appendChild(empty);
    return;
  }
  items.slice(0, 6).forEach((item) => {
    const article = document.createElement("article");
    article.className = "activity-item";
    const outcome = item?.outcome || {};
    const executed = Boolean(outcome.executed);
    const requiresConfirmation = Boolean(outcome.requires_confirmation);
    const hasError = Boolean(item?.error);
    const blocked = !executed && !requiresConfirmation && Boolean(
      outcome.accepted === false
      || outcome?.safety?.allowed === false
      || outcome.message
      || item?.error
    );
    const tone = hasError ? "error" : executed ? "executed" : requiresConfirmation ? "confirm" : blocked ? "blocked" : "received";
    article.dataset.tone = tone;

    const header = document.createElement("div");
    header.className = "activity-item-header";

    const state = document.createElement("span");
    state.className = "activity-state";
    state.textContent = activityToneLabels[tone] || formatToken(tone);

    const timestamp = document.createElement("time");
    const rawTimestamp = item?.timestamp_utc ? new Date(item.timestamp_utc) : null;
    timestamp.dateTime = item?.timestamp_utc || "";
    timestamp.textContent = rawTimestamp && !Number.isNaN(rawTimestamp.getTime())
      ? rawTimestamp.toLocaleTimeString("es-ES")
      : "sin hora";

    header.appendChild(state);
    header.appendChild(timestamp);

    const title = document.createElement("strong");
    title.textContent = item?.transcription?.transcript || item?.error || "Evento";

    const reasonText = item?.error || outcome?.safety?.reason || outcome.message;
    const reason = document.createElement("p");
    reason.className = "activity-item-reason";
    reason.textContent = reasonText || (executed ? "Accion completada por el runtime." : "Evento registrado sin resultado final.");

    const flow = document.createElement("div");
    flow.className = "activity-item-flow";
    const flowSteps = ["recibida"];
    if (executed || requiresConfirmation) {
      flowSteps.push("validada");
    }
    if (executed) {
      flowSteps.push("ejecutada");
    } else if (requiresConfirmation) {
      flowSteps.push("esperando confirmacion");
    } else if (hasError) {
      flowSteps.push("error");
    } else if (blocked) {
      flowSteps.push("bloqueada");
    }
    flowSteps.forEach((label) => {
      const step = document.createElement("span");
      step.textContent = label;
      flow.appendChild(step);
    });

    const footer = document.createElement("div");
    footer.className = "activity-item-footer";

    const meta = document.createElement("span");
    const action = item?.command?.action || "sin accion";
    const source = item?.source || item?.input_type || "evento";
    const mode = item?.mode || "sin modo";
    const duration = Number(item?.durations?.total_seconds);
    const durationLabel = Number.isFinite(duration) ? `${duration.toFixed(3)} s` : "sin tiempo";
    meta.textContent = `${formatToken(action)} | ${formatToken(source)} | ${formatToken(mode)} | ${durationLabel}`;
    footer.appendChild(meta);

    if (item?.audio_url) {
      const audioLink = document.createElement("a");
      audioLink.href = item.audio_url;
      audioLink.textContent = "Audio";
      audioLink.target = "_blank";
      audioLink.rel = "noreferrer";
      footer.appendChild(audioLink);
    }

    if (item?.event_url) {
      const eventLink = document.createElement("a");
      eventLink.href = item.event_url;
      eventLink.textContent = "Payload";
      eventLink.target = "_blank";
      eventLink.rel = "noreferrer";
      footer.appendChild(eventLink);
    }

    article.appendChild(header);
    article.appendChild(title);
    article.appendChild(reason);
    article.appendChild(flow);
    article.appendChild(footer);
    activityList.appendChild(article);
  });
}

async function ensureRecorder() {
  if (mediaRecorder) {
    return mediaRecorder;
  }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });
  const audioTrack = stream.getAudioTracks()[0];
  micValue.textContent = audioTrack?.label ? `Micro ${audioTrack.label}` : "Micro activo";
  const mimeType = selectRecorderMimeType();
  mediaRecorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
  mediaRecorder.addEventListener("dataavailable", (event) => {
    if (event.data.size > 0) {
      audioChunks.push(event.data);
    }
  });
  mediaRecorder.addEventListener("stop", async () => {
    const type = mediaRecorder.mimeType || audioChunks[0]?.type || "audio/webm";
    const blob = new Blob(audioChunks, { type });
    audioChunks = [];
    recordButton.classList.remove("is-recording");
    await previewAudio(blob);
  });
  return mediaRecorder;
}

async function startRecording() {
  if (!microphoneTranscriptionEnabled) {
    recordingStatus.textContent = "El backend mock no transcribe el microfono. Lanza V2 00 Lanzar demo Voz real.";
    setOperationalState("blocked", "El backend mock no transcribe audio. Usa texto o arranca el perfil de voz real.");
    return;
  }
  try {
    cancelPendingRecognition();
    cancelPendingAssistantSpeech();
    updateSpeechStatus("Voz del asistente cortada para escucharte (half-duplex).");
    const recorder = await ensureRecorder();
    if (recorder.state === "inactive") {
      audioChunks = [];
      recorder.start();
      recordButton.classList.add("is-recording");
      recordingStatus.textContent = "Grabando... pulsa de nuevo para enviar.";
      setOperationalState("listening");
      setDuplexState("listening");
    }
  } catch (error) {
    recordingStatus.textContent = `No se pudo acceder al microfono: ${error.message}`;
    setOperationalState("blocked", `No se pudo abrir el microfono: ${error.message}`);
  }
}

function stopRecording() {
  if (mediaRecorder && mediaRecorder.state === "recording") {
    setOperationalState("interpreting", "Audio capturado. Preparando transcripcion y validacion segura.");
    mediaRecorder.stop();
    setDuplexState("ready");
  }
}

function discardCandidate() {
  // Descarta SOLO el candidato previsualizado. Nunca toca el guard de
  // accion ROS: cancelar una previsualizacion no cancela una navegacion.
  resetHardwareConfirmation();
  previewPayload = null;
  dialoguePreviewPayload = null;
  transcriptValue.textContent = "Sin entrada.";
  intentValue.textContent = "-";
  paramsValue.textContent = "-";
  safetyValue.textContent = "-";
  if (dialogueResponseValue) {
    dialogueResponseValue.textContent = "Esperando tarea.";
  }
  lastSpokenResponse = "";
  if (dialogueStateValue) {
    dialogueStateValue.textContent = "idle";
  }
  if (semanticFrameValue) {
    semanticFrameValue.textContent = "sin interpretacion";
  }
  if (dialogueOptionsValue) {
    dialogueOptionsValue.textContent = "-";
  }
  payloadValue.textContent = "Sin datos todavia.";
  updateOutcomeBadge("", "esperando");
  executeButton.disabled = true;
  if (runtimeActionInProgress) {
    setOperationalState(
      "executing",
      `Candidato descartado. Sigue activa la tarea: ${runtimeActionInProgress.label}.`
    );
  } else {
    executionStatus.textContent = "Cuando ejecutes, mira RViz/Gazebo: el adaptador HRI publica en Nav2 o /cmd_vel.";
    setOperationalState("ready");
  }
}

function clearPreview() {
  clearRuntimeAction("manual");
  discardCandidate();
}

textForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  await previewText(textField.value);
});

textField.addEventListener("input", () => {
  if (pendingHardwareConfirmation && textField.value.trim() !== pendingHardwareConfirmation.commandText) {
    resetHardwareConfirmation();
  }
});

executeButton.addEventListener("click", executePreview);
abortButton.addEventListener("click", () => executeImmediateCommand("robot, aborta emergencia a zona segura"));
if (hardStopButton) {
  hardStopButton.addEventListener("click", executeHardStop);
}
if (hardStopExample) {
  hardStopExample.addEventListener("click", executeHardStop);
}
if (presentationModeButton) {
  presentationModeButton.addEventListener("click", () => {
    setPresentationMode(!presentationModeEnabled);
  });
}
clearButton.addEventListener("click", clearPreview);
refreshButton.addEventListener("click", async () => {
  await refreshHeader();
  await refreshActivity();
  await refreshEnvironment();
  await refreshLabPlan();
  await refreshProjectFraming();
  await refreshLabDayBrief();
  await refreshLabVoiceCheatsheet();
  await refreshLabInteractionKit();
  await refreshLabSessionChecklist();
  await refreshRuntimeContract();
  await refreshSimulationBaseline();
  await refreshAssistantCapabilities();
  await refreshActionAvailability();
  await refreshDialoguePlaybooks();
  await refreshOperatorLaunchers();
});

exampleButtons.forEach((button) => {
  button.addEventListener("click", async () => {
    textField.value = button.dataset.command || "";
    await previewText(textField.value);
  });
});

modeOptionButtons.forEach((button) => {
  button.addEventListener("click", () => {
    selectedModeOption = normalizeModeName(button.dataset.modeOption);
    localStorage.setItem("tfgSelectedModeOption", selectedModeOption);
    updateModeSelector(profileValue?.textContent?.replace(/^Perfil\s+/, "") || selectedModeOption);
    recordingStatus.textContent = `Filtro visual ${button.querySelector("strong")?.textContent || selectedModeOption}: no cambia el runtime; usa el launcher/variables de entorno para activar perfiles reales.`;
    refreshActionAvailability().catch(() => {});
  });
});

async function toggleRecording() {
  if (mediaRecorder && mediaRecorder.state === "recording") {
    stopRecording();
  } else {
    await startRecording();
  }
}
recordButton.addEventListener("click", toggleRecording);

clearPreview();
setPresentationMode(presentationModeEnabled);
refreshHeader().catch((error) => {
  healthValue.textContent = "Gateway error";
  recordingStatus.textContent = error.message;
  setOperationalState("blocked", `Gateway no disponible: ${error.message}`);
});
refreshActivity().catch(() => {});
refreshEnvironment().catch(() => {});
refreshLabPlan().catch(() => {});
refreshProjectFraming().catch(() => {});
refreshLabDayBrief().catch(() => {});
refreshLabVoiceCheatsheet().catch(() => {});
refreshLabInteractionKit().catch(() => {});
refreshLabSessionChecklist().catch(() => {});
refreshRuntimeContract().catch(() => {});
refreshSimulationBaseline().catch(() => {});
refreshAssistantCapabilities().catch(() => {});
refreshActionAvailability().catch(() => {});
refreshDialoguePlaybooks().catch(() => {});
refreshOperatorLaunchers().catch(() => {});
refreshRuntimePolicy().catch(() => {});
refreshServerQueue().catch(() => {});
window.setInterval(() => refreshServerQueue().catch(() => {}), 12000);
connectRuntimeEvents();
initializeSpeechControls();
