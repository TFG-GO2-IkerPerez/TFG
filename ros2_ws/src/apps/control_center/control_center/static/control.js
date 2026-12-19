const stateUrl = "/api/control/state";
const simulationSnapshotUrl = "/api/control/simulation-snapshot";
const eventList = document.getElementById("event-list");
const lastUpdate = document.getElementById("last-update");
const connectionBanner = document.getElementById("connection-banner");
const connectionBannerText = document.getElementById("connection-banner-text");
const connectionRetryButton = document.getElementById("connection-retry-button");
const modePill = document.getElementById("mode-pill");
const operationPill = document.getElementById("operation-pill");
const gatewayPill = document.getElementById("gateway-pill");
const runtimeSummary = document.getElementById("runtime-summary");
const scenarioSummary = document.getElementById("scenario-summary");
const displaySummary = document.getElementById("display-summary");
const rosSummary = document.getElementById("ros-summary");
const gpuSummary = document.getElementById("gpu-summary");
const releaseSummary = document.getElementById("release-summary");
const go2ReadinessSummary = document.getElementById("go2-readiness-summary");
const processSummary = document.getElementById("process-summary");
const refreshButton = document.getElementById("refresh-button");
const emergencyButton = document.getElementById("emergency-button");
const startSimulationButton = document.getElementById("start-simulation-button");
const simulationLaunchStatus = document.getElementById("simulation-launch-status");
const startRealButton = document.getElementById("start-real-button");
const realStartStatus = document.getElementById("real-start-status");
const stopButton = document.getElementById("stop-button");
const scenarioSelect = document.getElementById("scenario-select");
const backendSelect = document.getElementById("backend-select");
const visualizersCheck = document.getElementById("visualizers-check");
const rebuildGatewayCheck = document.getElementById("rebuild-gateway-check");
const realBackendSelect = document.getElementById("real-backend-select");
const go2Interface = document.getElementById("go2-interface");
const realVisualizersCheck = document.getElementById("real-visualizers-check");
const realPreflightCheck = document.getElementById("real-preflight-check");
const realReadonlyCheck = document.getElementById("real-readonly-check");
const textCommandForm = document.getElementById("text-command-form");
const textCommand = document.getElementById("text-command");
const textCommandHint = document.getElementById("text-command-hint");
const commandResult = document.getElementById("command-result");
const hostOutput = document.getElementById("host-output");
const resourcesOutput = document.getElementById("resources-output");
const processOutput = document.getElementById("process-output");
const logsOutput = document.getElementById("logs-output");
const testsGrid = document.getElementById("tests-grid");
const displayMessage = document.getElementById("display-message");
const exportEvidenceButton = document.getElementById("export-evidence-button");
const openLogsButton = document.getElementById("open-logs-button");
const openRosbagsButton = document.getElementById("open-rosbags-button");
const startRosbagButton = document.getElementById("start-rosbag-button");
const stopRosbagButton = document.getElementById("stop-rosbag-button");
const rosbagPresetSelect = document.getElementById("rosbag-preset-select");
const rosbagLabelInput = document.getElementById("rosbag-label-input");
const rosbagOutput = document.getElementById("rosbag-output");
const closeToolsButton = document.getElementById("close-tools-button");
const refreshResourcesButton = document.getElementById("refresh-resources-button");
const refreshDiagnosticsButton = document.getElementById("refresh-diagnostics-button");
const diagnosticsOutput = document.getElementById("diagnostics-output");
const refreshContractsButton = document.getElementById("refresh-contracts-button");
const contractsSummary = document.getElementById("contracts-summary");
const contractsOutput = document.getElementById("contracts-output");
const saveRuntimeConfigButton = document.getElementById("save-runtime-config-button");
const configRosDomain = document.getElementById("config-ros-domain");
const configRmw = document.getElementById("config-rmw");
const configLocalhost = document.getElementById("config-localhost");
const configTargetMode = document.getElementById("config-target-mode");
const configDefaultScenario = document.getElementById("config-default-scenario");
const configDefaultBackend = document.getElementById("config-default-backend");
const configGo2Interface = document.getElementById("config-go2-interface");
const runtimeConfigOutput = document.getElementById("runtime-config-output");
const armRealModeButton = document.getElementById("arm-real-mode-button");
const realModeSelect = document.getElementById("real-mode-select");
const realPresenceCheck = document.getElementById("real-presence-check");
const realMapCheck = document.getElementById("real-map-check");
const realFullCheck = document.getElementById("real-full-check");
const realModeOutput = document.getElementById("real-mode-output");
const realRuntimeProfileStatus = document.getElementById("real-runtime-profile-status");
const realPhaseStatus = document.getElementById("real-phase-status");
const realMotionPermission = document.getElementById("real-motion-permission");
const realTelemetryStatus = document.getElementById("real-telemetry-status");
const realBridgeStatus = document.getElementById("real-bridge-status");
const realCommandSetStatus = document.getElementById("real-command-set-status");
const realReleaseGateStatus = document.getElementById("real-release-gate-status");
const realApprovalStatus = document.getElementById("real-approval-status");
const realRosActionStatus = document.getElementById("real-ros-action-status");
const realBlockingGates = document.getElementById("real-blocking-gates");
const realEmergencyResult = document.getElementById("real-emergency-result");
const recordButton = document.getElementById("record-button");
const recordAvailabilityStatus = document.getElementById("record-availability-status");
const recordingStatus = document.getElementById("recording-status");
const microphoneSelect = document.getElementById("microphone-select");
const microphoneStatus = document.getElementById("microphone-status");
const robotResponse = document.getElementById("robot-response");
const assistantSpeechCheck = document.getElementById("assistant-speech-check");
const repeatResponseButton = document.getElementById("repeat-response-button");
const recordLabel = document.getElementById("record-label");
const transcriptValue = document.getElementById("transcript-value");
const intentValue = document.getElementById("intent-value");
const safetyValue = document.getElementById("safety-value");
const humanStateValue = document.getElementById("human-state-value");
const hriBlockReason = document.getElementById("hri-block-reason");
const hriBlockReasonValue = document.getElementById("hri-block-reason-value");
const candidateValue = document.getElementById("candidate-value");
const semanticCanonicalValue = document.getElementById("semantic-canonical-value");
const semanticMappingValue = document.getElementById("semantic-mapping-value");
const semanticReparseBoundaryValue = document.getElementById("semantic-reparse-boundary-value");
const semanticCanonicalPreviewButton = document.getElementById("semantic-canonical-preview-button");
const semanticCandidateActionValue = document.getElementById("semantic-candidate-action-value");
const semanticCandidateObjectValue = document.getElementById("semantic-candidate-object-value");
const semanticCandidateRiskValue = document.getElementById("semantic-candidate-risk-value");
const semanticCandidateValidationValue = document.getElementById("semantic-candidate-validation-value");
const asrBackendValue = document.getElementById("asr-backend-value");
const semanticBackendValue = document.getElementById("semantic-backend-value");
const semanticCloudValue = document.getElementById("semantic-cloud-value");
const semanticBudgetValue = document.getElementById("semantic-budget-value");
const semanticContractValue = document.getElementById("semantic-contract-value");
const semanticBoundaryValue = document.getElementById("semantic-boundary-value");
const executeCandidateButton = document.getElementById("execute-candidate-button");
const abortSafeButton = document.getElementById("abort-safe-button");
const executionStatus = document.getElementById("execution-status");
const hardwareConfirmationPanel = document.getElementById("hardware-confirmation");
const hardwareConfirmationStatus = document.getElementById("hardware-confirmation-status");
const hardwareConfirmationConfirmButton = document.getElementById("hardware-confirmation-confirm");
const hardwareConfirmationCancelButton = document.getElementById("hardware-confirmation-cancel");
const hriAlternativesPanel = document.getElementById("hri-alternatives-panel");
const hriAlternativesSummary = document.getElementById("hri-alternatives-summary");
const hriAlternativesList = document.getElementById("hri-alternatives-list");
const runtimeLockMessage = document.getElementById("runtime-lock-message");
const nextActionSummary = document.getElementById("next-action-summary");
const runtimeEventList = document.getElementById("runtime-event-list");
const missionGuideStage = document.getElementById("mission-guide-stage");
const missionGuideMessage = document.getElementById("mission-guide-message");
const missionPrimaryButton = document.getElementById("mission-primary-button");
const missionPrimaryDetail = document.getElementById("mission-primary-detail");
const missionChecklist = document.getElementById("mission-checklist");
const missionPrompts = document.getElementById("mission-prompts");
const missionVoiceHelp = document.getElementById("mission-voice-help");
const missionBlockedPrompts = document.getElementById("mission-blocked-prompts");
const queueStatus = document.getElementById("queue-status");
const runtimeActionValue = document.getElementById("runtime-action-value");
const runtimePhaseValue = document.getElementById("runtime-phase-value");
const runtimeGoalValue = document.getElementById("runtime-goal-value");
const runtimeActionIdValue = document.getElementById("runtime-action-id-value");
const runtimeCommandIdValue = document.getElementById("runtime-command-id-value");
const runtimeNextOptionsValue = document.getElementById("runtime-next-options-value");
const perceptionSummary = document.getElementById("perception-summary");
const perceptionList = document.getElementById("perception-list");
const perceptionRescanButton = document.getElementById("perception-rescan-button");
const simulationSnapshotEvidence = document.getElementById("simulation-snapshot-evidence");
const simulationSnapshotImage = document.getElementById("simulation-snapshot-image");
const simulationSnapshotStatus = document.getElementById("simulation-snapshot-status");
const simulationSnapshotLink = document.getElementById("simulation-snapshot-link");
const simulationSnapshotFront = document.getElementById("simulation-snapshot-front");
const simulationSnapshotExternal = document.getElementById("simulation-snapshot-external");
const simulationSnapshotExternalImage = document.getElementById("simulation-snapshot-external-image");
const simulationSnapshotExternalStatus = document.getElementById("simulation-snapshot-external-status");
const simulationSnapshotExternalLink = document.getElementById("simulation-snapshot-external-link");
const perceptionScanStatus = document.getElementById("perception-scan-status");
const perceptionScanProgress = document.getElementById("perception-scan-progress");
const perceptionScanProgressLabel = document.getElementById("perception-scan-progress-label");
const perceptionSourceValue = document.getElementById("perception-source-value");
const perceptionRevisionValue = document.getElementById("perception-revision-value");
const perceptionChangeValue = document.getElementById("perception-change-value");
const perceptionRescanRecommendation = document.getElementById("perception-rescan-recommendation");
const perceptionInventoryOutput = document.getElementById("perception-inventory-output");
const perceptionReadinessStatus = document.getElementById("perception-readiness-status");
const perceptionReadinessUpdated = document.getElementById("perception-readiness-updated");
const perceptionEvidenceGrid = document.getElementById("perception-evidence-grid");
const operatorObjectForm = document.getElementById("operator-object-form");
const operatorObjectClass = document.getElementById("operator-object-class");
const operatorObjectLabel = document.getElementById("operator-object-label");
const operatorObjectColor = document.getElementById("operator-object-color");
const operatorObjectAliases = document.getElementById("operator-object-aliases");
const operatorObjectPresence = document.getElementById("operator-object-presence");
const operatorObjectAdd = document.getElementById("operator-object-add");
const operatorObjectStatus = document.getElementById("operator-object-status");
const realScanSummary = document.getElementById("real-scan-summary");
const realScanReason = document.getElementById("real-scan-reason");
const realScanOutput = document.getElementById("real-scan-output");
const realScanStatus = document.getElementById("real-scan-status");
const realScanProgress = document.getElementById("real-scan-progress");
const realScanProgressLabel = document.getElementById("real-scan-progress-label");
const realScanRevisionValue = document.getElementById("real-scan-revision-value");
const realScanChangeValue = document.getElementById("real-scan-change-value");
const repeatRealScanButton = document.getElementById("repeat-real-scan-button");
const acceptRealScanButton = document.getElementById("accept-real-scan-button");
const nativeToolButtons = Array.from(document.querySelectorAll("[data-tool]"));
const modeCards = Array.from(document.querySelectorAll(".mode-card"));
const quickCommandButtons = Array.from(document.querySelectorAll("[data-command]"));

let currentState = null;
let mediaRecorder = null;
let audioChunks = [];
let hriBusy = false;
let centerOnline = false;
let clientBusy = false;
let scenarioSelectTouched = false;
let go2InterfaceTouched = false;
let realModeSelectTouched = false;
let candidateCommandText = "";
let candidateActionName = "";
let semanticCanonicalCommandText = "";
let dialogueSessionId = `control-${Date.now().toString(36)}`;
let pendingHardwareConfirmation = null;
let hardwareConfirmationExpiryTimer = null;
let lastRobotResponse = "";
let currentAudio = null;
let robotSpeaking = false;
let ttsAbortController = null;
let ttsGeneration = 0;
let lastPiperSpeechText = "";
let pttRequested = false;
let pttRequestToken = 0;
let pttPointerId = null;
let discardRecordedAudio = false;
let voiceSafetyHold = false;
let runtimeActionState = null;
let realScanAcceptanceEvidence = null;
let runtimeEventSource = null;
let lastSupervisorEvent = null;
let currentOperationalGuide = null;
let lastRuntimeSpeechKey = "";
let lastReadyAnnouncementKey = "";
const simulationSnapshotObjectUrls = { front: "", external: "" };
let simulationSnapshotRequestGeneration = 0;
let lastSnapshotActionKey = "";
const gatewayBase = "http://127.0.0.1:8000";
const audioPreviewPath = "/api/control/audio-preview";
const microphoneStorageKey = "tfg.control-center.microphone-device-id";
const realApprovalProfileByMode = {
  HARDWARE_MICRO_LAB: "micro_lab",
  HARDWARE_MAPPED_LAB: "mapped_lab",
  HARDWARE_FULL_LAB: "full_lab",
};
const busyRuntimePhases = new Set(["accepted", "dispatching", "navigating", "dwell", "preempting"]);
const terminalRuntimePhases = new Set(["completed", "failed", "blocked", "canceled", "emergency_stopped", "awaiting_choice"]);
const advancedRecoveryActions = new Set(["explore_environment"]);
const priorityActions = new Set([
  "report_status",
  "status",
  "stop",
  "emergency_stop",
  "emergency_abort_to_safe_zone",
  "cancel",
  "interrupt",
]);
const longRunningActions = new Set([
  "move_forward",
  "move_backward",
  "turn_left",
  "turn_right",
  "go_to_pose",
  "return_home",
  "approach_marker",
  "patrol_route",
  "patrol_hazardous_zones",
  "inspect_marker",
  "inspect_hazard_zone",
  "go_to_charging_station",
  "explore_environment",
  "guided_demo_route",
  "continue_guided_route",
  "push_object",
  "grasp_object",
  "press_button",
  "follow_object",
]);
const fallbackDialogueOnlyTextFragments = [
  "que ves",
  "que objetos ves",
  "que objetos hay",
  "dime que ves",
  "dime que objetos hay",
  "mira alrededor",
  "echa un vistazo",
  "echa 1 vistazo",
  "mira por la sala",
  "lista objetos",
  "inventario",
  "ayuda",
  "ayudame",
  "que puedes hacer",
  "que sabes hacer",
  "que puedo decir",
  "que puedo decirte",
  "que te puedo pedir",
  "que puedo pedirte",
  "que hago ahora",
  "que puedo hacer ahora",
  "que opciones tengo",
  "no se que hacer",
  "no se por donde empezar",
  "por donde empiezo",
  "como te uso",
  "como funciona esto",
  "dime tus opciones",
  "tus opciones",
  "opciones",
  "quiero probar la demo",
  "quiero hacer una demo",
  "quiero ver una demo",
  "probar la demo",
  "hacer una demo",
  "hazme una demo",
  "ensename una demo",
  "guiame por la demo",
  "guia la demo",
  "modo demo",
  "arranca la demo",
  "arrancar la demo",
  "empezamos",
  "vamos a empezar",
  "primer paso",
  "que hago primero",
  "por donde empiezo la simulacion",
  "por donde empezamos",
];
const preferredMimeTypes = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/ogg;codecs=opus",
  "audio/ogg",
];

function showView(name) {
  document.body.dataset.activeView = name;
  document.querySelectorAll(".mode-card").forEach((button) => {
    const selected = button.dataset.view === name;
    button.classList.toggle("is-active", selected);
    button.setAttribute("aria-pressed", String(selected));
  });
  document.querySelectorAll(".view").forEach((view) => {
    view.classList.toggle("is-visible", view.id === `${name}-view`);
  });
}

function setPill(element, text, tone = "") {
  element.textContent = text;
  if (tone) {
    element.dataset.tone = tone;
    element.dataset.state = tone === "ok" ? "success" : tone === "danger" ? "error" : "attention";
  } else {
    delete element.dataset.tone;
    delete element.dataset.state;
  }
}

function setStatusState(element, text, state = "") {
  if (!element) {
    return;
  }
  element.textContent = text;
  if (state) {
    element.dataset.state = state;
  } else {
    delete element.dataset.state;
  }
}

function normalizeCommandText(text) {
  return String(text || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function isDialogueOnlyText(text) {
  const normalized = normalizeCommandText(text);
  const contractFragments =
    currentState?.semantic_interpreter?.backend_contract?.dialogue_only_text_fragments;
  const fragments = Array.isArray(contractFragments) && contractFragments.length
    ? contractFragments
    : fallbackDialogueOnlyTextFragments;
  return fragments.some((fragment) =>
    normalized.includes(normalizeCommandText(fragment)),
  );
}

function formatJson(data) {
  return JSON.stringify(data, null, 2);
}

function evidenceFileUrl(relativePath) {
  return `/api/control/evidence/file?path=${encodeURIComponent(relativePath)}`;
}

function formatArtifactRatio(passed, total) {
  if (Number.isFinite(Number(passed)) && Number.isFinite(Number(total))) {
    return `${passed}/${total}`;
  }
  return "-";
}

function formatArtifactRate(value) {
  return Number.isFinite(Number(value)) ? Number(value).toFixed(3) : "-";
}

function renderHriUtteranceArtifactSummary(artifacts) {
  if (!artifacts || artifacts.kind !== "hri_utterance_eval" || !artifacts.summary) {
    return null;
  }
  const summary = artifacts.summary;
  const expectations = summary.expectation_summary || {};
  const semantic = expectations.by_prefix?.semantic_interpreter || {};
  const panel = document.createElement("div");
  panel.className = "artifact-summary";
  panel.textContent = [
    `Escenarios: ${formatArtifactRatio(summary.passed_scenarios, summary.total_scenarios)}`,
    `Turnos: ${summary.total_turns ?? "-"}`,
    `Expectativas: ${formatArtifactRatio(expectations.passed, expectations.total)}`,
    `SemanticInterpreter: ${formatArtifactRatio(semantic.passed, semantic.total)}`,
    `Pass rate: ${formatArtifactRate(summary.pass_rate)}`,
  ].join(" | ");
  return panel;
}

function renderArtifactSummary(artifacts) {
  return renderHriUtteranceArtifactSummary(artifacts);
}

function commandResultSummary(value) {
  if (typeof value === "string") {
    return value;
  }
  const dialogue = value?.dialogue || value?.dialogue_state || {};
  const outcome = value?.outcome || value?.execution?.outcome || {};
  return String(
    dialogue.spoken_response
      || value?.runtime_feedback?.initial_spoken_response
      || outcome.message
      || value?.message
      || "Resultado actualizado. Consulta el detalle tecnico si lo necesitas.",
  );
}

function commandResultState(value) {
  if (typeof value === "string") {
    return value.trim().toUpperCase().startsWith("ERROR:") ? "error" : "success";
  }
  const status = String(value?.status || value?.outcome?.status || value?.outcome?.phase || "").toLowerCase();
  if (value?.error || ["error", "failed", "blocked", "rejected"].includes(status)) {
    return "error";
  }
  if (["pending", "starting", "stopping", "running"].includes(status)) {
    return "loading";
  }
  return "success";
}

function renderCommandResult(value) {
  commandResult.dataset.state = commandResultState(value);
  commandResult.replaceChildren();
  const summary = document.createElement("p");
  summary.className = "command-result-summary";
  summary.textContent = commandResultSummary(value);
  commandResult.appendChild(summary);
  if (typeof value === "string") {
    return;
  }

  const details = document.createElement("details");
  details.className = "json-details command-result-json-details";
  const detailsSummary = document.createElement("summary");
  detailsSummary.textContent = "Ver datos tecnicos de la respuesta";
  const output = document.createElement("pre");
  output.className = "output-box";
  output.textContent = formatJson(value);
  details.append(detailsSummary, output);
  const artifacts = value && value.artifacts;
  const artifactSummary = renderArtifactSummary(artifacts);
  if (artifactSummary) {
    details.appendChild(artifactSummary);
  }
  const files = artifacts && artifacts.files;
  if (!files || typeof files !== "object") {
    commandResult.appendChild(details);
    return;
  }
  const title = document.createElement("div");
  title.className = "artifact-title";
  title.textContent = "Artefactos generados:";
  details.appendChild(title);
  Object.entries(files).forEach(([key, meta]) => {
    const relativePath = meta && meta.relative_path;
    if (!relativePath) {
      return;
    }
    const link = document.createElement("a");
    link.className = "artifact-link";
    link.href = evidenceFileUrl(relativePath);
    link.target = "_blank";
    link.rel = "noreferrer";
    link.textContent = `${key}: ${relativePath}`;
    details.appendChild(link);
  });
  commandResult.appendChild(details);
}

function formatToken(value) {
  if (!value) {
    return "-";
  }
  const raw = String(value).trim();
  const normalized = raw.toLowerCase();
  const labels = {
    push_object: "Empujar objeto",
    approach_object: "Acercarse al objeto",
    inspect_object: "Inspeccionar objeto",
    take_snapshot: "Hacer una foto",
    report_status: "Comprobar estado",
    go_to_pose: "Ir al destino",
    return_home: "Volver al inicio",
    guided_demo_route: "Recorrido guiado",
    continue_guided_route: "Continuar recorrido",
  };
  if (labels[normalized]) {
    return labels[normalized];
  }
  const words = normalized.replace(/^discovery_/, "").replace(/[_-]+\d+$/, "").split(/[_-]+/);
  const objectClasses = {
    ball: "pelota",
    bottle: "botella",
    box: "caja",
    cube: "cubo",
    button: "boton",
    cone: "cono",
    marker: "marcador",
  };
  const colors = {
    orange: "naranja",
    blue: "azul",
    green: "verde",
    red: "rojo",
    yellow: "amarillo",
    white: "blanco",
    black: "negro",
  };
  const objectClass = words.find((word) => objectClasses[word]);
  if (objectClass) {
    const color = words.find((word) => colors[word]);
    return `${objectClasses[objectClass]}${color ? ` ${colors[color]}` : ""}`;
  }
  return raw.replace(/_/g, " ");
}

function runtimeElapsedLabel(state) {
  const startedAt = Date.parse(String(state?.started_at || ""));
  if (!Number.isFinite(startedAt)) {
    return "";
  }
  const elapsedSeconds = Math.max(0, Math.floor((Date.now() - startedAt) / 1000));
  const minutes = Math.floor(elapsedSeconds / 60);
  const seconds = elapsedSeconds % 60;
  if (minutes <= 0) {
    return `${seconds}s`;
  }
  return `${minutes}m ${String(seconds).padStart(2, "0")}s`;
}

function runtimeSummaryLabel(state) {
  const base = `${formatToken(state.mode)} / ${formatToken(state.operation)}`;
  const elapsed = runtimeElapsedLabel(state);
  return elapsed ? `${base} · ${elapsed}` : base;
}

function simulationReadyMessage(scenario) {
  const key = String(scenario || "");
  const messages = {
    lab_semantic: "Todo esta preparado. En este laboratorio puedo recorrer las zonas, hacer fotos e interactuar con la botella, la pelota, la caja y el boton. ¿Que te apetece hacer primero?",
    lab_basic: "Todo esta preparado. Podemos empezar con algo sencillo: pedirme una foto, ir a inspeccion o volver a la zona de inicio. ¿Que quieres probar?",
    lab_interaction: "Todo esta preparado. Puedo acercarme a los objetos, fotografiarlos y mostrar sus interacciones. ¿Empezamos por la pelota, la botella, la caja o el boton?",
    lab_discovery: "Todo esta preparado. Ya puedo observar el entorno con la camara externa y contarte que objetos hay antes de acercarme a ellos. ¿Quieres que revise el inventario?",
    lab_office: "Todo esta preparado en la oficina. Puedo moverme entre el mobiliario, visitar las zonas y trabajar con los objetos del entorno. ¿Que quieres que haga?",
    lab_obstacles: "Todo esta preparado. Este escenario tiene pasillos y obstaculos para demostrar como busco una ruta y me detengo si no hay paso. ¿A donde quieres que vaya?",
    lab_stress: "Todo esta preparado para una prueba exigente. Puedo intentar una ruta dificil, volver a la zona segura o contarte mi estado. ¿Que quieres comprobar?",
  };
  return messages[key] || `Todo esta preparado en ${formatToken(key || "el escenario actual")}. Puedes pedirme una tarea, preguntarme que veo o consultar que puedo hacer. ¿Que quieres probar?`;
}

function simulationHriReady(state) {
  const gateway = state?.gateway;
  const health = gateway?.body || {};
  const semanticBackend = String(state?.semantic_interpreter?.active_backend || "");
  return (
    state?.status === "ready"
    && state?.operation === "running"
    && state?.mode === "SIMULATION"
    && gateway?.available === true
    && health.status === "ok"
    && health.asr?.available === true
    && health.semantic_interpreter?.ready === true
    && health.semantic_interpreter?.offline_usable === true
    && state?.semantic_interpreter?.available === true
    && ["rules", "rules_fallback", "local_model", "cloud_gemini"].includes(semanticBackend)
  );
}

function runtimeStateUpdatedMs(state) {
  const parsed = Date.parse(String(state?.updated_at || ""));
  return Number.isFinite(parsed) ? parsed : -1;
}

function runtimeStateFromControlState(state) {
  const polledState = state?.runtime_action?.state || null;
  const liveState = runtimeActionState || null;
  if (polledState && liveState) {
    const polledUpdated = runtimeStateUpdatedMs(polledState);
    const liveUpdated = runtimeStateUpdatedMs(liveState);
    if (liveUpdated >= 0 && (polledUpdated < 0 || liveUpdated >= polledUpdated)) {
      return liveState;
    }
    return polledState;
  }
  return polledState || liveState || {};
}

function isRuntimeBusy(state = runtimeStateFromControlState(currentState)) {
  return busyRuntimePhases.has(String(state?.phase || "idle"));
}

function isRuntimeEmergency(state = runtimeStateFromControlState(currentState)) {
  return String(state?.phase || "") === "emergency_stopped";
}

function isPriorityCommandText(text = "") {
  const clean = String(text).toLowerCase();
  return [
    "estado",
    "status",
    "para",
    "stop",
    "detente",
    "emergencia",
    "aborta",
    "abort",
    "cancela",
    "cancel",
    "interrumpe",
    "interrupt",
  ].some((token) => clean.includes(token));
}

function isPriorityAction(action = "") {
  return priorityActions.has(String(action || "").toLowerCase());
}

function isAdvancedRecoveryAction(value = "", command = "") {
  const action = String(value || "").trim().toLowerCase();
  if (advancedRecoveryActions.has(action)) {
    return true;
  }
  const normalized = normalizeCommandText(command || value);
  return /\b(?:360|barrido|gira|giro|rotacion|explora el laboratorio)\b/.test(normalized);
}

function renderTextCommandHint(text = textCommand?.value || "") {
  if (!textCommandHint) {
    return;
  }
  const clean = String(text || "").trim();
  const actionState = runtimeStateFromControlState(currentState);
  const gatewayReady = centerOnline && Boolean(currentState?.gateway?.available);
  let tone = "idle";
  const simulationMode = actionGraphMode === "SIMULATION";
  let message = simulationMode
    ? "Escribe una frase natural; las acciones seguras se inician automaticamente en simulacion."
    : "Escribe una frase natural; una accion real siempre se revisa antes de autorizarla.";
  if (!centerOnline) {
    tone = "warn";
    message = "Centro desconectado: reabre el icono V2 00 o pulsa Reintentar antes de enviar voz/texto.";
  } else if (!gatewayReady) {
    tone = "warn";
    message = "La comunicacion de voz aun no esta lista: lanza el simulador o conecta el modo seguro.";
  } else if (!clean) {
    if (isRuntimeBusy(actionState)) {
      tone = "warn";
      message = "Estoy ocupado: puedes preguntar por el estado, pedirme que pare o esperar a que termine.";
    }
  } else if (isDialogueOnlyText(clean)) {
    tone = "info";
    message = "Pregunta de ayuda/contexto: se consulta el dialogo y no se envia una accion ROS.";
  } else if (isPriorityCommandText(clean)) {
    tone = "ready";
    message = "Orden prioritaria: puede enviarse aunque haya una accion ROS en curso.";
  } else if (isRuntimeEmergency(actionState)) {
    tone = "warn";
    message = "Parada extrema activa: esta orden normal solo se revisa; prepara de nuevo antes de ejecutar.";
  } else if (isRuntimeBusy(actionState)) {
    tone = "warn";
    message = "Estoy terminando otra accion. Puedes pedir estado, parar o esperar antes de enviar la siguiente.";
  } else {
    tone = "ready";
    message = simulationMode
      ? "Orden lista: la simulacion la ejecutara automaticamente y mostrara su progreso real."
      : "Orden real: revisa lo entendido antes de iniciar su confirmacion de hardware.";
  }
  textCommandHint.textContent = message;
  textCommandHint.dataset.tone = tone;
}

function setTextCommandValue(value) {
  const clean = String(value || "");
  if (pendingHardwareConfirmation && clean.trim() !== pendingHardwareConfirmation.commandText) {
    resetHardwareConfirmation();
  }
  if (textCommand) {
    textCommand.value = clean;
    textCommand.focus();
  }
  renderTextCommandHint(clean);
}

function isLongRunningAction(action = "") {
  return longRunningActions.has(String(action || "").toLowerCase());
}

function updateRecordLabel() {
  const recording = mediaRecorder?.state === "recording" || pttRequested;
  const text = recording
    ? "Suelta para enviar"
    : robotSpeaking
      ? "Mantener para cortar voz y hablar"
      : "Mantener para hablar";
  if (recordLabel) {
    recordLabel.textContent = text;
  }
  recordButton?.setAttribute("aria-label", text);
  recordButton?.setAttribute("aria-pressed", recording ? "true" : "false");
}

function countActiveProcesses(processes) {
  const tracked = Array.isArray(processes?.tracked) ? processes.tracked.length : 0;
  const tools = processes?.tools && typeof processes.tools === "object" ? Object.keys(processes.tools).length : 0;
  return tracked + tools;
}

function resourcesSummary(resources) {
  const gpu = resources?.gpu || {};
  const devices = Array.isArray(gpu.devices) ? gpu.devices : [];
  if (!gpu.available || devices.length === 0) {
    return "GPU no disponible";
  }
  const first = devices[0] || {};
  const used = Number.isFinite(first.memory_used_mib) ? first.memory_used_mib : null;
  const total = Number.isFinite(first.memory_total_mib) ? first.memory_total_mib : null;
  const temperature = Number.isFinite(first.temperature_c) ? `${first.temperature_c}C` : "temp n/d";
  const warnings = new Set(Array.isArray(gpu.warnings) ? gpu.warnings : []);
  const health = warnings.has("gpu_vram_high")
    ? "VRAM alta"
    : warnings.has("gpu_temperature_high")
      ? "Temp alta"
      : "OK";
  if (used !== null && total !== null && total > 0) {
    return `${used}/${total} MiB · ${temperature} · ${health}`;
  }
  return `${first.name || "GPU"} · ${temperature} · ${health}`;
}

function resourcesTone(resources) {
  const gpu = resources?.gpu || {};
  if (!gpu.available) {
    return "warn";
  }
  const warnings = Array.isArray(gpu.warnings) ? gpu.warnings : [];
  return warnings.length ? "warn" : "ok";
}

function renderResourcesSummary(resources) {
  gpuSummary.textContent = resourcesSummary(resources);
  gpuSummary.dataset.tone = resourcesTone(resources);
}

function renderReleaseGateSummary(releaseGate) {
  const status = String(releaseGate?.status || "missing");
  const count = Number(releaseGate?.check_count || 0);
  const failed = Number(releaseGate?.failed_count || 0);
  if (releaseGate?.eligible === true && status === "PASS" && failed === 0) {
    const age = Number(releaseGate?.age_seconds);
    const ageLabel = Number.isFinite(age) ? ` · ${Math.max(0, Math.round(age / 60))} min` : "";
    releaseSummary.textContent = `${count ? `PASS (${count})` : "PASS"}${ageLabel}`;
    releaseSummary.dataset.tone = "ok";
    return;
  }
  if (!releaseGate?.available) {
    releaseSummary.textContent = "Sin gate";
    releaseSummary.dataset.tone = "warn";
    return;
  }
  const errors = Array.isArray(releaseGate?.validation_errors)
    ? releaseGate.validation_errors.length
    : 0;
  releaseSummary.textContent = failed
    ? `${status} (${failed} fallos)`
    : errors
      ? `${status} (${errors} bloqueos)`
      : status;
  releaseSummary.dataset.tone = "danger";
}

function renderGo2ReadinessSummary(readiness) {
  const status = String(readiness?.status || "missing");
  if (!readiness?.available) {
    go2ReadinessSummary.textContent = "Sin readiness";
    go2ReadinessSummary.dataset.tone = "warn";
    return;
  }
  const fail = Number(readiness?.fail || 0);
  const warn = Number(readiness?.warn || 0);
  if (status === "PASS" && fail === 0 && warn === 0) {
    go2ReadinessSummary.textContent = "PASS";
    go2ReadinessSummary.dataset.tone = "ok";
    return;
  }
  go2ReadinessSummary.textContent = fail
    ? `${status} (${fail} fallos)`
    : `${status} (${warn} avisos)`;
  go2ReadinessSummary.dataset.tone = fail ? "danger" : "warn";
}

function recentSupervisorEventLabel(maxAgeSeconds = 180) {
  const message = String(lastSupervisorEvent?.message || "").trim();
  if (!message) {
    return "";
  }
  const eventTime = Date.parse(String(lastSupervisorEvent?.time || ""));
  if (Number.isFinite(eventTime) && Date.now() - eventTime > maxAgeSeconds * 1000) {
    return "";
  }
  return message;
}

function setClientBusy(value, message = "") {
  clientBusy = value;
  document.body.dataset.clientBusy = String(value);
  if (message) {
    commandResult.textContent = message;
    commandResult.dataset.state = "loading";
    runtimeLockMessage.textContent = message;
  } else if (commandResult.dataset.state === "loading") {
    delete commandResult.dataset.state;
  }
  renderUiLocks(currentState);
}

function setConnectionStatus(online, error = null) {
  centerOnline = online;
  document.body.dataset.connection = online ? "online" : "offline";
  connectionBanner.hidden = online;
  connectionBanner.dataset.state = online ? "" : "error";
  if (!online) {
    const detail = error?.message || String(error || "La API local no responde.");
    connectionBannerText.textContent = `Reabre V2 00 Centro de Control o pulsa Reintentar. Detalle: ${detail}`;
    setPill(modePill, "Modo: error", "danger");
    setPill(operationPill, "Estado: desconectado", "danger");
    setPill(gatewayPill, "Gateway: desconocido", "warn");
    runtimeSummary.textContent = "Centro desconectado";
    scenarioSummary.textContent = "Sin datos";
    displaySummary.textContent = "Sin API";
    gpuSummary.textContent = "-";
    releaseSummary.textContent = "-";
    go2ReadinessSummary.textContent = "-";
    processSummary.textContent = "-";
  }
  renderUiLocks(currentState);
}

function lockButton(button, disabled, reason = "") {
  if (!button) {
    return;
  }
  button.disabled = disabled;
  button.setAttribute("aria-disabled", String(disabled));
  button.classList.toggle("is-disabled", disabled);
  if (disabled) {
    button.dataset.uiState = "disabled";
  } else if (button.dataset.uiState === "disabled") {
    delete button.dataset.uiState;
  }
  button.title = disabled ? reason : "";
}

function microphoneAvailability(state, context) {
  const locks = state?.ui_locks || {};
  const transitionReason = locks.message || "Cambio de runtime en curso.";
  if (!context.online) {
    return {
      available: false,
      code: "control_center_offline",
      message: "Voz no disponible: el Centro de Control esta desconectado.",
    };
  }
  if (locks.transitioning === true) {
    return {
      available: false,
      code: "transitioning",
      message: `Voz pausada durante la transicion: ${transitionReason}`,
    };
  }
  if (state?.gateway?.available !== true) {
    return {
      available: false,
      code: "gateway_unavailable",
      message: "Voz no disponible: el gateway HRI esta parado.",
    };
  }
  if (context.clientBusy) {
    return {
      available: false,
      code: "request_in_flight",
      message: "Voz pausada mientras termina la solicitud actual.",
    };
  }
  if (context.hriBusy) {
    return {
      available: false,
      code: "hri_busy",
      message: "Voz pausada mientras se procesa la orden anterior.",
    };
  }
  if (locks.can_use_hri !== true) {
    return {
      available: false,
      code: "hri_locked",
      message: "Voz no disponible para el estado actual del sistema.",
    };
  }
  return {
    available: true,
    code: "ready",
    message: "Voz disponible.",
  };
}

function renderUiLocks(state) {
  const locks = state?.ui_locks || {};
  const actionState = runtimeStateFromControlState(state);
  const online = centerOnline && Boolean(state);
  const transitioning = Boolean(locks.transitioning);
  const transitionReason = locks.message || "Operacion en curso.";
  const offlineReason = "Centro de Control desconectado. Reabre el icono o pulsa Reintentar.";
  const busyReason = clientBusy ? "Solicitud enviada. Esperando respuesta del Centro." : "";
  const realInterfaceReady = Boolean(go2Interface?.value.trim());
  const realReadonlyConfirmed = realReadonlyCheck?.checked === true;
  const runtimeBusy = isRuntimeBusy(actionState);
  const runtimeEmergency = isRuntimeEmergency(actionState);
  const runtimeReason = runtimeBusy
    ? "Accion ROS en curso: solo se aceptan estado, stop o interrupciones."
    : runtimeEmergency
      ? "Parada extrema activa: prepara de nuevo antes de enviar ordenes normales."
      : "";
  const reason = !online ? offlineReason : busyReason || runtimeReason || transitionReason;
  const canStartSimulation = online && !clientBusy && locks.can_start_simulation !== false;
  const canStartReal = online
    && !clientBusy
    && locks.can_start_real_safe !== false
    && realInterfaceReady
    && realReadonlyConfirmed;
  const realStartReason = !online || clientBusy || locks.can_start_real_safe === false
    ? reason
    : !realInterfaceReady
      ? "Indica y verifica presencialmente la interfaz Ethernet del Go2."
      : !realReadonlyConfirmed
        ? "Confirma que el arranque es solo lectura y no autoriza movimiento."
        : reason;
  const canStop = online && !clientBusy && locks.can_stop !== false;
  const canOpenTools = online && !clientBusy && locks.can_open_tools !== false;
  const microphone = microphoneAvailability(state, {
    online,
    clientBusy,
    hriBusy,
  });
  const canUseHri = microphone.available;
  const candidatePriority = isPriorityCommandText(candidateCommandText) || isPriorityAction(candidateActionName);
  const candidateBlockedByRuntime = (runtimeBusy || runtimeEmergency) && !candidatePriority;
  const hardwareConfirmationPending = Boolean(pendingHardwareConfirmation);
  const simulationDialogueAutoExecute = actionGraphMode === "SIMULATION";
  const canRosbag = online && !clientBusy && locks.can_start_rosbag === true;
  const selectedRealModeNeedsMotion = realModeSelect?.value !== "HARDWARE_SAFE_LAB";
  const launchedRealProfile = String(
    locks.real_runtime_profile
    || state?.real_operational_truth?.runtime_profile?.launched_profile
    || "",
  );
  const gatewayRealProfile = String(
    locks.real_gateway_profile
    || state?.real_operational_truth?.runtime_profile?.gateway_deployment_profile
    || "",
  );
  const selectedProfileMatchesRuntime = Boolean(
    realModeSelect?.value
    && launchedRealProfile === realModeSelect.value
    && gatewayRealProfile === realModeSelect.value,
  );
  const selectedApprovalProfile = realApprovalProfileByMode[realModeSelect?.value];
  const approvalProfiles = Array.isArray(state?.go2_command_set?.approval?.profiles)
    ? state.go2_command_set.approval.profiles
    : [];
  const approvalCoversSelectedMode = !selectedRealModeNeedsMotion
    || (
      state?.go2_command_set?.approval?.valid === true
      && approvalProfiles.includes(selectedApprovalProfile)
    );
  const realGateReason = !launchedRealProfile || launchedRealProfile === "IDLE"
    ? "Primero inicia el runtime Go2 seguro. La seleccion de fase no arranca procesos."
    : !selectedProfileMatchesRuntime
      ? `El perfil seleccionado no coincide con el runtime vivo (${launchedRealProfile} / ${gatewayRealProfile || "gateway sin perfil"}).`
      : !locks.release_gate_eligible
    ? "Falta release evidence HRI v2 completa, integra y fresca."
    : !locks.command_set_approval_valid
      ? "Falta aprobacion privada vigente del command-set para esta fase."
      : !approvalCoversSelectedMode
        ? "La aprobacion privada no autoriza la fase real seleccionada."
      : reason;
  const canArmSelectedRealMode = selectedProfileMatchesRuntime
    && (
      !selectedRealModeNeedsMotion
      || (locks.can_arm_real_motion === true && approvalCoversSelectedMode)
    );

  lockButton(startSimulationButton, !canStartSimulation, reason);
  lockButton(startRealButton, !canStartReal, realStartReason);
  lockButton(stopButton, !canStop, reason);
  lockButton(closeToolsButton, !canOpenTools, reason);
  lockButton(startRosbagButton, !canRosbag, reason);
  lockButton(stopRosbagButton, !online || clientBusy, reason);
  lockButton(exportEvidenceButton, !online || clientBusy || transitioning, reason);
  lockButton(saveRuntimeConfigButton, !online || clientBusy || transitioning, reason);
  lockButton(
    armRealModeButton,
    !online || clientBusy || transitioning || !canArmSelectedRealMode,
    !canArmSelectedRealMode ? realGateReason : reason,
  );
  lockButton(
    executeCandidateButton,
    hardwareConfirmationPending || !canUseHri || !candidateCommandText || candidateBlockedByRuntime,
    hardwareConfirmationPending ? "Completa o cancela la confirmacion de hardware pendiente." : reason,
  );
  executeCandidateButton.hidden = simulationDialogueAutoExecute;
  if (actionGraphEls.execute) {
    actionGraphEls.execute.hidden = simulationDialogueAutoExecute;
  }
  if (simulationDialogueAutoExecute) {
    hideActionGraphConfirm();
  }
  lockButton(abortSafeButton, !online || clientBusy || !state?.gateway?.available, reason);
  lockButton(recordButton, !canUseHri, microphone.message);
  if (recordAvailabilityStatus) {
    recordAvailabilityStatus.textContent = microphone.message;
    recordAvailabilityStatus.dataset.state = microphone.code;
  }
  quickCommandButtons.forEach((button) => {
    const priority = isPriorityCommandText(button.dataset.command || "");
    lockButton(button, !canUseHri || ((runtimeBusy || runtimeEmergency) && !priority), reason);
  });

  runtimeLockMessage.textContent = online
    ? (runtimeReason || (transitionReason === "Operacion en curso." ? "Todo listo para continuar." : transitionReason))
    : offlineReason;
  renderTextCommandHint();
  const stepSummary = recentSupervisorEventLabel();
  if (!online) {
    nextActionSummary.textContent = "Reintentar conexion";
  } else if (transitioning) {
    nextActionSummary.textContent = stepSummary
      ? `Paso: ${stepSummary}`
      : "Espera: cambio en curso";
  } else if (runtimeBusy) {
    nextActionSummary.textContent = "En marcha: estado, parar o esperar";
  } else if (runtimeEmergency) {
    nextActionSummary.textContent = "Parada activa: revisa antes de continuar";
  } else if (state.mode === "IDLE") {
    nextActionSummary.textContent = "Listo para lanzar";
  } else {
    nextActionSummary.textContent = "Robot listo";
  }

  nativeToolButtons.forEach((button) => {
    if (!button.dataset.displayDisabled) {
      lockButton(button, !canOpenTools, reason);
    }
  });
  if (currentOperationalGuide) {
    renderOperationalGuide(currentOperationalGuide);
  }
}

function formatNextActions(actions) {
  if (!Array.isArray(actions) || actions.length === 0) {
    return "-";
  }
  const spoken = Array.from(new Set(actions
    .filter((item) => !isAdvancedRecoveryAction(item))
    .map((item) => formatNextActionForSpeech(item))
    .filter(Boolean)))
    .slice(0, 3);
  if (!spoken.length) {
    return "-";
  }
  if (spoken.length === 1) {
    return spoken[0];
  }
  return `${spoken.slice(0, -1).join(", ")} o ${spoken.at(-1)}`;
}

function buildRuntimeSpokenResponse(state) {
  const planned = String(state?.spoken_response || "").trim();
  if (planned) {
    return planned;
  }
  const message = String(state?.public_message || "").trim();
  const fallback = state?.phase === "completed"
    ? "La tarea ha terminado. Estoy listo para continuar."
    : state?.phase === "blocked"
      ? "No puedo iniciar esa tarea. Dime otra opcion o pideme que mire alrededor."
      : state?.phase === "failed"
        ? "No he podido terminar la tarea. No dare por hecho el resultado; puedes elegir otra opcion."
        : state?.phase === "canceled"
          ? "La tarea queda cancelada. Estoy listo para otra indicacion."
        : state?.phase === "emergency_stopped"
          ? "He aplicado la parada de emergencia. Revisa el entorno antes de continuar."
          : state?.phase === "awaiting_choice"
            ? "El recorrido esta en pausa. Dime siguiente o cancela la demostracion."
            : "La tarea sigue en curso.";
  return message || fallback;
}

const queueList = document.getElementById("queue-list");
const queueClearButton = document.getElementById("queue-clear-button");
let lastExecutedHriText = "";
let lastHriPreviewText = "";
let lastHriPreviewAt = 0;

const HRI_SUGGESTION_ACTIONS = {
  ask_goal: { label: "Nueva tarea", phrase: "robot, ve a la zona de inspeccion", spoken: "darme otra tarea" },
  new_task: { label: "Nueva tarea", phrase: "robot, recomiendame una tarea", spoken: "pedirme una propuesta" },
  report_status: { label: "Estado", phrase: "robot, estado", spoken: "preguntarme por mi estado" },
  stop: { label: "Parar", phrase: "robot para", spoken: "pedirme que pare" },
  emergency_abort_to_safe_zone: {
    label: "Abortar seguro",
    phrase: "robot, aborta emergencia a zona segura",
    spoken: "pedirme que vuelva a la zona segura",
  },
  cancel: { label: "Cancelar", phrase: "cancela", spoken: "cancelar la tarea" },
  interrupt: { label: "Interrumpir", phrase: "robot para", spoken: "pedirme que interrumpa la tarea" },
  take_snapshot: { label: "Foto", phrase: "robot, captura camara externa", spoken: "pedirme una foto" },
  go_to_safe_zone: { label: "Zona segura", phrase: "robot, ve a la zona segura", spoken: "pedirme que vuelva a la zona segura" },
  return_home: { label: "Volver", phrase: "robot, vuelve al origen", spoken: "pedirme que vuelva a la zona segura" },
  retry_safe: {
    label: "Reintentar seguro",
    phrase: "robot, vuelve a la zona segura",
    spoken: "pedirme que vuelva a la zona segura",
  },
  safe_alternatives: {
    label: "Alternativas seguras",
    phrase: "robot, que alternativas seguras tengo",
    spoken: "preguntarme por otra opcion",
  },
  arm_ready: { label: "Preparar brazo", phrase: "robot, sube el brazo", spoken: "pedirme que prepare el brazo" },
  arm_stow: { label: "Recoger brazo", phrase: "robot, recoge el brazo", spoken: "pedirme que recoja el brazo" },
  gripper_open: { label: "Abrir pinza", phrase: "robot, abre la pinza", spoken: "pedirme que abra la pinza" },
  gripper_close: { label: "Cerrar pinza", phrase: "robot, cierra la pinza", spoken: "pedirme que cierre la pinza" },
  go_to_charging_station: {
    label: "Estacion de carga",
    phrase: "robot, ve a la estacion de carga",
    spoken: "enviarme a la estacion de carga",
  },
  inspect_hazard_zone: {
    label: "Inspeccion",
    phrase: "robot, ve a la zona de inspeccion",
    spoken: "pedirme otra inspeccion",
  },
  patrol_hazardous_zones: {
    label: "Patrulla",
    phrase: "robot, patrulla las zonas peligrosas",
    spoken: "pedirme una patrulla",
  },
  guided_demo_route: {
    label: "Ruta guiada",
    phrase: "inicia la ruta guiada de objetos",
    spoken: "iniciar el recorrido guiado",
  },
  continue_guided_route: {
    label: "Siguiente objetivo",
    phrase: "siguiente objetivo",
    spoken: "continuar con el siguiente objetivo",
  },
  push_object: {
    label: "Empujar suave",
    phrase: "robot, empuja la pelota naranja",
    spoken: "pedirme otro empujon suave",
  },
  grasp_object: {
    label: "Sujetar objeto",
    phrase: "robot, coge la botella verde",
    spoken: "pedirme que sujete otro objeto",
  },
  press_button: {
    label: "Pulsar boton",
    phrase: "robot, pulsa el boton rojo",
    spoken: "pedirme que pulse el boton",
  },
  find_visual_target: {
    label: "Buscar objeto",
    phrase: "robot, acercate a la pelota naranja",
    spoken: "pedirme que busque otro objeto",
  },
};

const PERCEPTION_OBJECT_LABELS_ES = {
  ball: { article: "la", approach: "a la", noun: "pelota", masculine: false },
  bottle: { article: "la", approach: "a la", noun: "botella", masculine: false },
  box: { article: "la", approach: "a la", noun: "caja", masculine: false },
  button: { article: "el", approach: "al", noun: "boton", masculine: true },
  cone: { article: "el", approach: "al", noun: "cono", masculine: true },
  backpack: { article: "la", approach: "a la", noun: "mochila", masculine: false },
  chair: { article: "la", approach: "a la", noun: "silla", masculine: false },
  cup: { article: "la", approach: "a la", noun: "taza", masculine: false },
  person: { article: "la", approach: "a la", noun: "persona", masculine: false },
};

const PERCEPTION_COLOR_ES = {
  red: { feminine: "roja", masculine: "rojo" },
  orange: { feminine: "naranja", masculine: "naranja" },
  yellow: { feminine: "amarilla", masculine: "amarillo" },
  green: { feminine: "verde", masculine: "verde" },
  blue: { feminine: "azul", masculine: "azul" },
  purple: { feminine: "morada", masculine: "morado" },
  black: { feminine: "negra", masculine: "negro" },
  white: { feminine: "blanca", masculine: "blanco" },
  gray: { feminine: "gris", masculine: "gris" },
};

const PERCEPTION_ORDINAL_ES = {
  feminine: ["primera", "segunda", "tercera", "cuarta", "quinta"],
  masculine: ["primer", "segundo", "tercer", "cuarto", "quinto"],
};

function resolveRuntimeSuggestion(raw) {
  const id = String(raw || "").trim();
  if (!id) {
    return null;
  }
  if (isAdvancedRecoveryAction(id)) {
    return null;
  }
  const mapped = HRI_SUGGESTION_ACTIONS[id];
  if (mapped) {
    return { id, ...mapped, clickable: true };
  }
  return {
    id,
    label: formatToken(id),
    phrase: "",
    clickable: false,
  };
}

function formatNextActionForSpeech(raw) {
  const suggestion = resolveRuntimeSuggestion(raw);
  return suggestion?.clickable ? String(suggestion.spoken || "").trim() : "";
}

function cleanPerceptionLabel(value) {
  return String(value || "").replace(/_/g, " ").trim();
}

function perceptionAffordanceLabel(value) {
  const labels = {
    approach: "Acercarse",
    find_visual_target: "Localizar",
    inspect_object: "Inspeccionar",
    take_snapshot: "Capturar imagen",
    push_object: "Empujar",
    pick_object: "Recoger",
    report_status: "Describir",
  };
  const key = String(value || "").trim().toLowerCase();
  return labels[key] || cleanPerceptionLabel(key);
}

function perceptionColorLabel(color, masculine = false) {
  const key = String(color || "").trim().toLowerCase();
  const mapped = PERCEPTION_COLOR_ES[key];
  if (!mapped) {
    return cleanPerceptionLabel(key);
  }
  return masculine ? mapped.masculine : mapped.feminine;
}

function buildPerceptionObjectModels(detections) {
  const simulationMode = currentState?.mode === "SIMULATION"
    || actionGraphMode === "SIMULATION";
  const validItems = (Array.isArray(detections) ? detections : [])
    .filter((item) => item && typeof item === "object")
    .map((item, index) => ({ item, index }));
  const totals = new Map();
  validItems.forEach(({ item }) => {
    const key = `${String(item.object_class || "")}:${String(item.color || "")}`;
    totals.set(key, (totals.get(key) || 0) + 1);
  });
  const seen = new Map();
  return validItems.map(({ item, index }) => {
    const objectClass = String(item.object_class || "").trim().toLowerCase();
    const color = String(item.color || "").trim().toLowerCase();
    const meta = PERCEPTION_OBJECT_LABELS_ES[objectClass] || {
      article: "el",
      approach: "al",
      noun: cleanPerceptionLabel(item.label || item.name || item.object_id || "objeto"),
      masculine: true,
    };
    const key = `${objectClass}:${color}`;
    const count = totals.get(key) || 0;
    const order = seen.get(key) || 0;
    seen.set(key, order + 1);
    const ordinal = count > 1
      ? PERCEPTION_ORDINAL_ES[meta.masculine ? "masculine" : "feminine"][order] || String(order + 1)
      : "";
    const colorLabel = perceptionColorLabel(color, meta.masculine);
    const target = [ordinal, meta.noun, colorLabel].filter(Boolean).join(" ");
    const queryCommand = `robot, que puedo hacer con ${meta.article} ${target}`.trim();
    const approachCommand = objectClass === "person"
      ? queryCommand
      : `robot, acercate ${meta.approach} ${target}`.trim();
    const spatial = item.spatial_validation && typeof item.spatial_validation === "object"
      ? item.spatial_validation
      : {};
    const motionReady = Object.prototype.hasOwnProperty.call(item, "motion_target_ready")
      ? Boolean(item.motion_target_ready)
      : Boolean(item.validated);
    const stale = Boolean(item.stale) || item.observed_in_current_frame === false;
    const requiresReplacement = !simulationMode
      && Boolean(item.requires_real_perception_replacement);
    const validationReason = spatial.reason
      || (!motionReady
        ? "Necesita validacion espacial antes de navegar."
        : "");
    return {
      item,
      key: String(item.object_id || item.name || item.label || index),
      label: cleanPerceptionLabel(item.label) || target,
      target,
      queryCommand,
      approachCommand,
      canApproach: objectClass !== "person"
        && motionReady
        && !stale
        && !requiresReplacement
        && !Boolean(item.ambiguous),
      validationReason: !motionReady
        ? validationReason
        : stale
          ? "Observacion obsoleta: actualiza el inventario antes de mover."
          : requiresReplacement
            ? "La evidencia simulada debe reemplazarse por percepcion real."
        : item.ambiguous
          ? "Objeto ambiguo: pide aclaracion o actualiza el inventario."
          : "",
      stale,
      requiresReplacement,
      requiresReplacementInHardware: Boolean(item.requires_real_perception_replacement),
    };
  });
}

function canUsePerceptionPrompt() {
  if (!currentState?.gateway?.available || clientBusy || hriBusy) {
    return false;
  }
  const actionState = runtimeStateFromControlState(currentState);
  return !isRuntimeBusy(actionState) && !isRuntimeEmergency(actionState);
}

function runPerceptionObjectCommand(command, { dialogueOnly = false } = {}) {
  const clean = String(command || "").trim();
  if (!clean || !canUsePerceptionPrompt()) {
    return;
  }
  setTextCommandValue(clean);
  if (dialogueOnly) {
    previewDialogueOnly(clean);
    return;
  }
  previewTextCommand(clean);
}

function renderNextChips(actions, guidedOptions = []) {
  if (!runtimeNextOptionsValue) {
    return;
  }
  runtimeNextOptionsValue.replaceChildren();
  let rendered = 0;
  const guidedByAction = new Map(
    (Array.isArray(guidedOptions) ? guidedOptions : [])
      .filter((option) => option && option.action)
      .map((option) => [String(option.action), option]),
  );
  (actions || []).filter((name) => !isAdvancedRecoveryAction(name)).slice(0, 4).forEach((name) => {
    const guided = guidedByAction.get(String(name));
    const suggestion = guided
      ? {
          id: String(guided.action),
          label: String(guided.label || formatToken(guided.action)),
          phrase: String(guided.command || ""),
          clickable: Boolean(guided.command),
        }
      : resolveRuntimeSuggestion(name);
    if (!suggestion) {
      return;
    }
    const chip = document.createElement("button");
    chip.type = "button";
    chip.textContent = suggestion.label;
    chip.title = suggestion.phrase || "Sugerencia informativa del runtime";
    if (suggestion.clickable) {
      chip.addEventListener("click", () => {
        setTextCommandValue(suggestion.phrase);
        recordingStatus.textContent = actionGraphMode === "SIMULATION"
          ? `Sugerencia lista: "${suggestion.phrase}". Pulsa Enviar o dilo en voz alta.`
          : `Sugerencia cargada: "${suggestion.phrase}". Previsualiza y confirma.`;
      });
    } else {
      chip.disabled = true;
      chip.dataset.kind = "informative";
    }
    runtimeNextOptionsValue.appendChild(chip);
    rendered += 1;
  });
  if (!rendered) {
    runtimeNextOptionsValue.textContent = "-";
  }
}

function canRunGuidePrompt(prompt) {
  if (!prompt?.command) {
    return false;
  }
  if (prompt.mode === "load") {
    return true;
  }
  const priority = Boolean(prompt.priority) || prompt.mode === "priority" || isPriorityCommandText(prompt.command);
  if (!currentState?.gateway?.available) {
    return false;
  }
  if (clientBusy || hriBusy) {
    return false;
  }
  const actionState = runtimeStateFromControlState(currentState);
  return priority || (!isRuntimeBusy(actionState) && !isRuntimeEmergency(actionState));
}

function guideButtonTitle(prompt) {
  const actionLabel = guideActionModeLabel(prompt);
  const detail = String(prompt?.detail || "").trim();
  const suffix = detail ? ` Detalle: ${detail}` : "";
  if (prompt.mode === "load") {
    return `${actionLabel}: cargar frase para usarla al arrancar el gateway.${suffix}`;
  }
  if (!currentState?.gateway?.available) {
    return "Gateway HRI parado: lanza simulacion o modo Go2 seguro.";
  }
  if (clientBusy || hriBusy) {
    return "Hay una solicitud en curso.";
  }
  const priority = Boolean(prompt.priority) || prompt.mode === "priority" || isPriorityCommandText(prompt.command);
  const actionState = runtimeStateFromControlState(currentState);
  if ((isRuntimeBusy(actionState) || isRuntimeEmergency(actionState)) && !priority) {
    return "Accion ROS en curso: solo estado, stop o interrupcion.";
  }
  return `${actionLabel}: ${prompt.command || ""}.${suffix}`;
}

function guideActionModeLabel(prompt) {
  if (prompt?.mode === "load") {
    return "Preparar texto";
  }
  if (prompt?.mode === "dialogue") {
    return "Preguntar";
  }
  if (
    prompt?.mode === "priority"
    || prompt?.priority
    || isPriorityCommandText(prompt?.command || "")
  ) {
    return "Enviar ahora";
  }
  if (actionGraphMode === "SIMULATION") {
    return "Enviar";
  }
  return "Previsualizar";
}

function guidePrimaryDetail(primary) {
  if (!primary) {
    return "Sin accion disponible.";
  }
  if (primary.type === "start_simulation") {
    return "Conserva el escenario y la voz elegidos en el lanzador principal.";
  }
  if (primary.type === "control") {
    return primary.action === "stop_runtime"
      ? "Detiene el runtime actual."
      : formatToken(primary.action || "control");
  }
  if (primary.type === "voice_command") {
    const prompt = {
      command: primary.command,
      mode: primary.mode || "preview",
      priority: primary.mode === "priority",
    };
    return `${guideActionModeLabel(prompt)}: "${primary.command || ""}".`;
  }
  return formatToken(primary.type || "accion");
}

async function runGuidePrompt(prompt) {
  const command = String(prompt?.command || "").trim();
  if (!command || isAdvancedRecoveryAction(prompt?.action || prompt?.intent, command)) {
    return;
  }
  setTextCommandValue(command);
  if (prompt.mode === "load") {
    recordingStatus.textContent = `Frase preparada: "${command}".`;
    return;
  }
  if (prompt.mode === "priority" || prompt.priority || isPriorityCommandText(command)) {
    await executeImmediateText(command, `Enviando: ${prompt.label || command}...`);
    return;
  }
  if (prompt.mode === "dialogue") {
    await previewDialogueOnly(command);
    return;
  }
  await previewTextCommand(command);
}

async function runGuidePrimary() {
  const action = currentOperationalGuide?.primary_action;
  if (!action || isAdvancedRecoveryAction(action.action || action.intent, action.command) || missionPrimaryButton?.disabled) {
    return;
  }
  if (action.type === "start_simulation") {
    showView("simulation");
    startSimulationButton?.scrollIntoView({ behavior: "smooth", block: "center" });
    startSimulationButton?.focus({ preventScroll: true });
    if (simulationLaunchStatus) {
      simulationLaunchStatus.textContent = "Revisa el escenario y la voz seleccionados, y pulsa Levantar todo.";
      delete simulationLaunchStatus.dataset.tone;
    }
    return;
  }
  if (action.type === "control" && action.action === "stop_runtime") {
    await stopRuntime();
    return;
  }
  if (action.type === "voice_command") {
    await runGuidePrompt({
      label: action.label,
      command: action.command,
      mode: action.mode || "preview",
      priority: action.mode === "priority",
    });
  }
}

function checklistTone(status) {
  if (status === "ok") {
    return "ok";
  }
  if (status === "block") {
    return "danger";
  }
  return "warn";
}

function publicChecklistItem(item) {
  const label = String(item?.label || "").trim();
  if (["Release offline", "Go2 estatico"].includes(label)) {
    return null;
  }
  const publicLabel = label === "Accion ROS" ? "Accion" : label;
  const detail = String(item?.detail || item?.status || "-").trim();
  const publicDetail = detail === "idle"
    ? "listo"
    : detail === "ready"
      ? "preparado"
      : detail;
  return { ...item, label: publicLabel || "Estado", detail: publicDetail };
}

function renderBlockedVoicePrompts(blockedPrompts) {
  if (!missionBlockedPrompts) {
    return;
  }
  missionBlockedPrompts.replaceChildren();
  const items = (Array.isArray(blockedPrompts) ? blockedPrompts : [])
    .filter((prompt) => !isAdvancedRecoveryAction(prompt?.action || prompt?.intent, prompt?.command))
    .slice(0, 6);
  missionBlockedPrompts.hidden = items.length === 0;
  if (items.length === 0) {
    return;
  }
  const title = document.createElement("strong");
  title.className = "mission-blocked-title";
  title.textContent = "Reconocido pero bloqueado";
  missionBlockedPrompts.appendChild(title);
  items.forEach((prompt) => {
    const item = document.createElement("span");
    item.className = "mission-blocked-prompt";
    item.setAttribute("role", "note");
    const label = document.createElement("strong");
    label.className = "mission-blocked-label";
    label.textContent = prompt.label || prompt.command || "Bloqueado";
    const command = document.createElement("small");
    command.className = "mission-blocked-command";
    command.textContent = prompt.command || "";
    const reason = document.createElement("small");
    reason.className = "mission-blocked-reason";
    reason.textContent = prompt.reason || prompt.detail || "Bloqueado por politica de seguridad.";
    item.title = reason.textContent;
    item.append(label, command, reason);
    missionBlockedPrompts.appendChild(item);
  });
}

function loadVoiceHelpPhrase(item) {
  const phrase = String(item?.phrase || item?.command || "").trim();
  if (!phrase || !textCommand) {
    return;
  }
  setTextCommandValue(phrase);
  recordingStatus.textContent = `Frase cargada: "${phrase}".`;
}

function renderVoiceHelpSections(sections) {
  if (!missionVoiceHelp) {
    return;
  }
  missionVoiceHelp.replaceChildren();
  const visibleSections = Array.isArray(sections)
    ? sections
      .map((section) => ({
        ...section,
        items: (Array.isArray(section.items) ? section.items : [])
          .filter((item) => !isAdvancedRecoveryAction(item?.action || item?.intent, item?.command || item?.phrase)),
      }))
      .filter((section) => section.items.length > 0)
    : [];
  missionVoiceHelp.hidden = visibleSections.length === 0;
  if (visibleSections.length === 0) {
    return;
  }
  const title = document.createElement("strong");
  title.className = "mission-help-title";
  title.textContent = "Frases de referencia";
  missionVoiceHelp.appendChild(title);
  visibleSections.forEach((section) => {
    const group = document.createElement("div");
    group.className = "mission-help-section";
    const heading = document.createElement("small");
    heading.className = "mission-help-heading";
    heading.textContent = section.title || formatToken(section.key || "voz");
    group.appendChild(heading);
    const list = document.createElement("div");
    list.className = "mission-help-list";
    section.items.slice(0, 6).forEach((item) => {
      const phrase = item.phrase || item.command || "";
      const blocked = item.status === "blocked";
      const chip = document.createElement(blocked ? "span" : "button");
      chip.className = "mission-help-chip";
      chip.dataset.status = item.status || "available";
      const label = document.createElement("strong");
      label.textContent = item.label || phrase;
      const command = document.createElement("small");
      command.textContent = phrase;
      chip.title = item.detail || phrase;
      chip.append(label, command);
      if (blocked) {
        chip.setAttribute("role", "note");
      } else {
        chip.type = "button";
        chip.addEventListener("click", () => loadVoiceHelpPhrase(item));
      }
      list.appendChild(chip);
    });
    group.appendChild(list);
    missionVoiceHelp.appendChild(group);
  });
}

function renderOperationalGuide(payload) {
  currentOperationalGuide = payload || null;
  renderSemanticInterpreterStatus(payload?.semantic_interpreter || currentState?.semantic_interpreter || null);
  if (!missionGuideStage || !missionGuideMessage || !missionPrimaryButton || !missionChecklist || !missionPrompts) {
    return;
  }
  if (!payload) {
    missionGuideStage.textContent = "Sin guia";
    missionGuideMessage.textContent = "No se pudo calcular el contexto operativo.";
    missionPrimaryButton.disabled = true;
    if (missionPrimaryDetail) {
      missionPrimaryDetail.textContent = "Sin accion disponible.";
    }
    missionChecklist.textContent = "";
    missionPrompts.textContent = "";
    renderVoiceHelpSections([]);
    renderBlockedVoicePrompts([]);
    return;
  }
  missionGuideStage.textContent = payload.title || formatToken(payload.stage);
  missionGuideMessage.textContent = payload.message || "Robot listo.";
  missionChecklist.replaceChildren();
  (payload.checklist || [])
    .map(publicChecklistItem)
    .filter(Boolean)
    .slice(0, 4)
    .forEach((item) => {
    const pill = document.createElement("span");
    pill.className = "mission-check";
    pill.dataset.tone = checklistTone(item.status);
    const label = document.createElement("strong");
    label.textContent = item.label || "Check";
    const detail = document.createElement("small");
    detail.textContent = item.detail || item.status || "-";
    pill.append(label, detail);
    missionChecklist.appendChild(pill);
  });
  missionPrompts.replaceChildren();
  (payload.voice_prompts || [])
    .filter((prompt) => !isAdvancedRecoveryAction(prompt?.action || prompt?.intent, prompt?.command))
    .slice(0, 6)
    .forEach((prompt) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "mission-prompt";
    button.dataset.priority = prompt.priority ? "true" : "false";
    const label = document.createElement("strong");
    label.className = "mission-prompt-label";
    label.textContent = prompt.label || prompt.command;
    const command = document.createElement("small");
    command.className = "mission-prompt-command";
    command.textContent = prompt.command || "";
    const mode = document.createElement("small");
    mode.className = "mission-prompt-mode";
    mode.textContent = guideActionModeLabel(prompt);
    const detail = document.createElement("small");
    detail.className = "mission-prompt-detail";
    detail.textContent = prompt.detail || "";
    button.title = guideButtonTitle(prompt);
    button.disabled = !canRunGuidePrompt(prompt);
    button.append(label, command, mode);
    if (prompt.detail) {
      button.appendChild(detail);
    }
    button.addEventListener("click", () => runGuidePrompt(prompt));
    missionPrompts.appendChild(button);
  });
  renderVoiceHelpSections(payload.voice_help_sections || []);
  renderBlockedVoicePrompts(payload.blocked_voice_prompts || []);
  const primary = isAdvancedRecoveryAction(
    payload.primary_action?.action || payload.primary_action?.intent,
    payload.primary_action?.command,
  ) ? null : payload.primary_action;
  missionPrimaryButton.hidden = Boolean(payload.primary_action && !primary);
  if (primary) {
    missionPrimaryButton.textContent = primary.type === "start_simulation"
      ? "Ir al lanzador"
      : primary.label || "Preparar";
    missionPrimaryButton.disabled = clientBusy || Boolean(currentState?.ui_locks?.transitioning);
    missionPrimaryButton.title = primary.command || primary.action || primary.type || "";
    if (missionPrimaryDetail) {
      missionPrimaryDetail.textContent = guidePrimaryDetail(primary);
    }
  } else {
    missionPrimaryButton.textContent = "Preparar";
    missionPrimaryButton.disabled = true;
    missionPrimaryButton.title = "";
    if (missionPrimaryDetail) {
      missionPrimaryDetail.textContent = "Sin accion disponible.";
    }
  }
}

function renderSemanticInterpreterStatus(status) {
  if (!semanticBackendValue || !semanticBoundaryValue || !semanticContractValue) {
    return;
  }
  if (!status || !status.available) {
    semanticBackendValue.textContent = "Gateway parado";
    if (semanticCloudValue) {
      semanticCloudValue.textContent = "Sin runtime HRI.";
      semanticCloudValue.dataset.tone = "warn";
    }
    if (semanticBudgetValue) {
      semanticBudgetValue.textContent = "Sin presupuesto activo.";
      semanticBudgetValue.dataset.tone = "warn";
    }
    semanticContractValue.textContent = "rules offline";
    semanticBoundaryValue.textContent = "El parser cerrado local sigue disponible en tests; arranca el runtime para ver el backend HRI activo.";
    semanticBoundaryValue.dataset.tone = "warn";
    return;
  }
  const active = status.active_backend || "unknown";
  const configured = status.configured_backend || "unknown";
  const releaseTier = status.release_tier || "unpromoted";
  const releaseLabel = releaseTier === "guarded_operational"
    ? "operativo protegido"
    : releaseTier === "strict_holdout"
      ? "promocion estricta"
      : "sin promocion";
  semanticBackendValue.textContent = `Activo: ${formatToken(active)} · ${releaseLabel} (config: ${formatToken(configured)})`;
  semanticBackendValue.dataset.tone = active === "rules_fallback" ? "warn" : "ok";
  const cloud = status.cloud && typeof status.cloud === "object" ? status.cloud : {};
  const localModel = status.local_model && typeof status.local_model === "object" ? status.local_model : {};
  if (semanticCloudValue) {
    const localReady = Boolean(localModel.configured && localModel.endpoint_configured && localModel.endpoint_is_loopback);
    const localBlocked = Boolean(localModel.endpoint_configured && !localModel.endpoint_is_loopback);
    const localName = localModel.model ? formatToken(localModel.model) : "modelo local";
    const localFormat = localModel.format ? formatToken(localModel.format) : "formato default";
    const localState = localModel.configured
      ? localReady
        ? `${localName} ${localFormat} configurado en loopback`
        : localModel.endpoint_configured
          ? "endpoint local no loopback"
          : "local sin endpoint"
      : "local apagado";
    const localAttempted = localModel.attempted ? " · intento local en ultimo parse" : "";
    const provider = formatToken(cloud.provider || "gemini");
    const models = Array.isArray(cloud.models) ? cloud.models.filter(Boolean) : [];
    const model = cloud.model ? formatToken(cloud.model) : "modelo sin fijar";
    const modelCount = models.length > 1 ? ` +${models.length - 1}` : "";
    const timeout = cloud.timeout_seconds ? `${cloud.timeout_seconds}s` : "timeout default";
    const keyState = cloud.api_key_configured ? "clave configurada" : "sin GEMINI_API_KEY";
    const modeState = cloud.configured ? "activado" : "apagado";
    const attempted = cloud.attempted ? " · intento API en ultimo parse" : "";
    const inFlight = cloud.request_in_flight ? " · recuperacion Gemini en curso" : "";
    const backoffSeconds = Number(cloud.backoff_remaining_seconds);
    const backoff = cloud.backoff_active
      ? ` · backoff ${Number.isFinite(backoffSeconds) ? Math.ceil(backoffSeconds) : "?"}s`
        + `${cloud.backoff_reason ? `: ${formatToken(cloud.backoff_reason)}` : ""}`
      : "";
    const cooldownSeconds = Number(cloud.cooldown_remaining_seconds);
    const cooldown = cloud.cooldown_active
      ? ` · cooldown RPM ${Number.isFinite(cooldownSeconds) ? Math.ceil(cooldownSeconds) : "?"}s`
      : "";
    semanticCloudValue.textContent = [
      `Local ${localState}${localAttempted}`,
      `${provider} ${modeState}`,
      keyState,
      `${model}${modelCount}`,
      timeout,
    ].concat([attempted, inFlight, cooldown, backoff].filter(Boolean)).join(" · ");
    semanticCloudValue.title = [
      localModel.first_before_cloud
        ? "Cadena: rules -> local_model -> Gemini -> rules_fallback"
        : "Cadena: rules -> Gemini -> rules_fallback",
      models.length ? `Modelos preparados Gemini: ${models.join(", ")}` : "",
      status.strict_promotion
        ? "Modelo promovido por holdout estricto"
        : "Modelo auxiliar: grafo y SafetySupervisor conservan la autoridad",
    ].filter(Boolean).join(" | ");
    semanticCloudValue.dataset.tone =
      localBlocked
      || (cloud.request_in_flight && !localReady)
      || (cloud.cooldown_active && !localReady)
      || (cloud.backoff_active && !localReady)
      || (cloud.configured && !cloud.api_key_configured && !localReady)
        ? "warn"
        : "ok";
  }
  if (semanticBudgetValue) {
    const budget = cloud.per_utterance_budget && typeof cloud.per_utterance_budget === "object"
      ? cloud.per_utterance_budget
      : {};
    const used = Number(budget.requests_used);
    const maximum = Number(budget.max_requests);
    const elapsed = Number(budget.elapsed_seconds);
    const totalTimeout = Number(budget.total_timeout_seconds);
    const requestLabel = Number.isFinite(used) && Number.isFinite(maximum)
      ? `${used}/${maximum} solicitudes`
      : "solicitudes n/d";
    const timeoutLabel = Number.isFinite(elapsed) && Number.isFinite(totalTimeout)
      ? `${elapsed.toFixed(1)}/${totalTimeout.toFixed(1)} s`
      : "tiempo n/d";
    const exhausted = budget.exhausted === true;
    semanticBudgetValue.textContent = [
      requestLabel,
      timeoutLabel,
      exhausted
        ? `AGOTADO: ${formatToken(budget.exhausted_reason || "sin margen")}`
        : "fallback disponible",
    ].join(" · ");
    semanticBudgetValue.dataset.tone = exhausted ? "warn" : "ok";
  }
  const contract = status.backend_contract || {};
  const supportedBackends = Array.isArray(status.supported_backends)
    ? status.supported_backends
    : contract.supported_backends;
  const supported = Array.isArray(supportedBackends) && supportedBackends.length
    ? supportedBackends.map((item) => formatToken(item)).join(", ")
    : "rules";
  const fallbackRequired = contract.fallback_required === true || Boolean(status.fallback);
  semanticContractValue.textContent = fallbackRequired
    ? `${supported} · fallback obligatorio`
    : `${supported} · fallback no declarado`;
  const fallback = status.fallback ? ` Fallback: ${status.fallback}` : "";
  const noExecution = !status.may_publish_ros && !status.may_call_task_manager;
  semanticBoundaryValue.textContent = noExecution
    ? `Solo propone JSON validado; ROS pasa por grafo, SafetySupervisor y TaskManager.${fallback}`
    : "ATENCION: el backend declara capacidad ejecutora; revisar contrato antes de usar.";
  semanticBoundaryValue.dataset.tone = noExecution ? "ok" : "danger";
}

function asrReadinessLabel(status) {
  const config = status?.config && typeof status.config === "object" ? status.config : {};
  if (status?.backend === "faster_whisper") {
    if (config.package_available === false) {
      return "paquete falta";
    }
    if (config.model_is_local_path === false && config.runtime_start_allowed === false) {
      return "modelo no local bloqueado";
    }
    if (config.model_is_local_path === true && config.model_path_exists === true) {
      return "modelo local OK";
    }
    if (config.model_is_local_path === true && config.model_path_exists === false) {
      return "ruta local no existe";
    }
  }
  if (status?.cloud_required) {
    return status.available ? "cloud configurado" : "cloud sin clave";
  }
  return status?.offline_ready ? "local" : "";
}

function renderAsrStatus(status) {
  if (!asrBackendValue) {
    return;
  }
  if (!status) {
    asrBackendValue.textContent = "Gateway parado";
    asrBackendValue.title = "Arranca el runtime para ver el backend ASR activo.";
    asrBackendValue.dataset.tone = "warn";
    return;
  }
  const backend = formatToken(status.backend || "unknown");
  const mode = formatToken(status.mode || (status.cloud_required ? "cloud" : "local"));
  const ready = status.offline_ready
    ? "offline listo"
    : status.available
      ? "revisar release"
      : "no disponible";
  const warnings = Array.isArray(status.warnings)
    ? status.warnings.filter(Boolean)
    : [];
  const readiness = asrReadinessLabel(status);
  asrBackendValue.textContent = [backend, mode, ready, readiness]
    .filter(Boolean)
    .join(" · ");
  asrBackendValue.dataset.tone = status.offline_ready
    ? "ok"
    : status.available
      ? "warn"
      : "danger";
  asrBackendValue.title = warnings.length
    ? warnings.join(" ")
    : String(status.reason || "ASR solo transcribe audio; no ejecuta ROS.");
}

async function refreshOperationalGuide() {
  try {
    const payload = await api("/api/control/operational-guide");
    renderOperationalGuide(payload);
  } catch (error) {
    renderOperationalGuide({
      stage: "unavailable",
      title: "Guia no disponible",
      message: error.message,
      checklist: [],
      voice_prompts: [],
      primary_action: null,
    });
  }
}

const QUEUE_STATE_LABELS = {
  executing: "Ejecutando",
  completed: "Completada",
  failed: "Fallida",
  blocked: "Bloqueada",
  canceled: "Cancelada",
  emergency_cleared: "Emergencia",
  rejected_runtime_busy: "Ocupado",
  queued_after_busy: "Reoferta",
  previewed: "Pendiente",
  awaiting_confirmation: "Pendiente",
};
const QUEUE_CANCELABLE_STATES = new Set([
  "previewed",
  "awaiting_confirmation",
  "rejected_runtime_busy",
  "queued_after_busy",
]);
const QUEUE_TERMINAL_STATES = new Set([
  "completed",
  "failed",
  "blocked",
  "canceled",
  "emergency_cleared",
]);

function queueEntryText(entry) {
  return String(entry?.text || "").trim();
}

function queueEntryState(entry) {
  return String(entry?.state || "");
}

function queueEntriesInState(entries, state) {
  return entries.filter((entry) => queueEntryState(entry) === state).length;
}

function renderQueueStatus(payload, entries) {
  if (!queueStatus) {
    return;
  }
  if (!payload) {
    queueStatus.textContent = "Cola HRI no disponible: arranca simulacion o modo Go2 seguro para recuperar reofertas.";
    queueStatus.dataset.tone = "warn";
    return;
  }
  const runtime = payload?.runtime_state || {};
  const runtimeAvailable = runtime.available !== false;
  const runtimeBusy = runtimeAvailable && runtime.can_accept_normal_command === false;
  const reoffered = queueEntriesInState(entries, "queued_after_busy");
  const rejected = queueEntriesInState(entries, "rejected_runtime_busy");
  if (runtimeBusy) {
    queueStatus.textContent = "Runtime ocupado: espera a que termine o usa estado, para o emergencia. Las ordenes normales no pisan la tarea activa.";
    queueStatus.dataset.tone = "warn";
    return;
  }
  if (reoffered > 0) {
    queueStatus.textContent = `${reoffered} orden${reoffered === 1 ? "" : "es"} pendiente${reoffered === 1 ? "" : "s"}: pulsa Revisar para volver a enviarla cuando el robot este libre.`;
    queueStatus.dataset.tone = "ready";
    return;
  }
  if (rejected > 0) {
    queueStatus.textContent = "Hay ordenes normales retenidas por runtime_busy; se reofertaran cuando ROS confirme estado libre.";
    queueStatus.dataset.tone = "warn";
    return;
  }
  if (!entries.length) {
    queueStatus.textContent = "Sin ordenes pendientes. Las reofertas se revisan antes de ejecutar.";
    queueStatus.dataset.tone = "idle";
    return;
  }
  queueStatus.textContent = "Ordenes recientes registradas. Las entradas pendientes se pueden revisar o cancelar desde aqui.";
  queueStatus.dataset.tone = "idle";
}

function queueEntryHint(entry) {
  const state = queueEntryState(entry);
  if (state === "queued_after_busy") {
    return "Orden pendiente: carga la frase de nuevo en la consola cuando el robot este libre.";
  }
  if (state === "rejected_runtime_busy") {
    return "Retenida porque ROS estaba ocupado; espera a completed/failed/blocked o usa estado, para o emergencia.";
  }
  if (state === "executing") {
    return "En curso: se cierra solo con action_state real; usa stop o PARADA ROJA si necesitas cortar.";
  }
  if (state === "awaiting_confirmation" || state === "previewed") {
    return "Pendiente de revision humana; no se envia a ROS hasta confirmar.";
  }
  return "";
}

function queueEntryCanReview(entry) {
  const text = queueEntryText(entry);
  if (!text || queueEntryState(entry) === "executing") {
    return false;
  }
  if (!currentState?.gateway?.available || clientBusy || hriBusy) {
    return false;
  }
  const actionState = runtimeStateFromControlState(currentState);
  return isPriorityCommandText(text)
    || (!isRuntimeBusy(actionState) && !isRuntimeEmergency(actionState));
}

function queueEntryReviewTitle(entry) {
  const text = queueEntryText(entry);
  const state = queueEntryState(entry);
  if (!text) {
    return "Entrada sin texto recuperable.";
  }
  if (!currentState?.gateway?.available) {
    return "Gateway HRI parado: lanza simulacion o modo Go2 seguro.";
  }
  if (clientBusy || hriBusy) {
    return "Hay otra solicitud HRI en curso.";
  }
  const actionState = runtimeStateFromControlState(currentState);
  if (
    (isRuntimeBusy(actionState) || isRuntimeEmergency(actionState))
    && !isPriorityCommandText(text)
  ) {
    return "Accion ROS en curso: espera o usa una orden prioritaria.";
  }
  if (state === "queued_after_busy") {
    return `Revisar reoferta sin ejecutar: ${text}`;
  }
  return `Revisar sin ejecutar: ${text}`;
}

function queueEntryCanCancel(entry) {
  return (
    QUEUE_CANCELABLE_STATES.has(String(entry?.state || ""))
    && currentState?.gateway?.available
    && !clientBusy
  );
}

function queueEntryCancelTitle(entry) {
  const state = queueEntryState(entry);
  if (state === "executing") {
    return "Una orden en ejecucion se detiene con stop o PARADA ROJA, no desde la cola.";
  }
  if (!QUEUE_CANCELABLE_STATES.has(state)) {
    return QUEUE_TERMINAL_STATES.has(state)
      ? "Entrada cerrada: usa Limpiar para retirarla."
      : "Esta entrada no admite cancelacion desde la cola.";
  }
  if (state === "queued_after_busy") {
    return "Descartar esta reoferta sin ejecutar.";
  }
  return "Cancelar esta previsualizacion pendiente.";
}

async function reviewQueueEntry(entry) {
  const text = queueEntryText(entry);
  if (!text || !queueEntryCanReview(entry)) {
    return;
  }
  setTextCommandValue(text);
  recordingStatus.textContent = `Revisando desde la cola: "${text}".`;
  if (isDialogueOnlyText(text)) {
    await previewDialogueOnly(text);
    return;
  }
  await previewTextCommand(text);
}

async function cancelQueueEntry(entry) {
  if (!queueEntryCanCancel(entry)) {
    return;
  }
  setClientBusy(true, "Cancelando entrada de cola HRI...");
  try {
    const payload = await gatewayJson("/api/hri/queue/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ entry_id: entry.entry_id }),
    });
    renderCommandResult(payload);
    recordingStatus.textContent = "Entrada de cola cancelada.";
    await refreshHriQueue();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
    recordingStatus.textContent = "No se pudo cancelar la entrada de cola.";
  } finally {
    setClientBusy(false);
  }
}

async function refreshHriQueue() {
  if (!queueList) {
    return;
  }
  if (!gatewayRuntimeAvailable()) {
    renderQueueStatus(null, []);
    return;
  }
  try {
    const payload = await gatewayJson("/api/hri/queue");
    queueList.replaceChildren();
    const entries = (payload.entries || []).slice(0, 7);
    renderQueueStatus(payload, entries);
    if (!entries.length) {
      const empty = document.createElement("li");
      empty.className = "queue-empty";
      empty.textContent = "Sin ordenes registradas.";
      queueList.appendChild(empty);
      return;
    }
    entries.forEach((entry) => {
      const item = document.createElement("li");
      item.dataset.state = String(entry.state || "");
      const state = document.createElement("span");
      state.className = "queue-state";
      state.textContent = QUEUE_STATE_LABELS[String(entry.state)] || String(entry.state);
      const body = document.createElement("span");
      body.className = "queue-body";
      const command = document.createElement("span");
      command.className = "queue-command";
      command.textContent = String(entry.text || "");
      body.appendChild(command);
      if (entry.reason) {
        const reason = document.createElement("span");
        reason.className = "queue-reason";
        reason.textContent = String(entry.reason);
        body.appendChild(reason);
      }
      const hintText = queueEntryHint(entry);
      if (hintText) {
        const hint = document.createElement("span");
        hint.className = "queue-hint";
        hint.textContent = hintText;
        body.appendChild(hint);
      }
      const actions = document.createElement("span");
      actions.className = "queue-actions";
      const reviewButton = document.createElement("button");
      reviewButton.type = "button";
      reviewButton.className = "button ghost small";
      reviewButton.textContent = "Revisar";
      reviewButton.disabled = !queueEntryCanReview(entry);
      reviewButton.title = queueEntryReviewTitle(entry);
      reviewButton.setAttribute(
        "aria-label",
        `Revisar orden: ${queueEntryText(entry) || "sin texto"}`,
      );
      reviewButton.addEventListener("click", () => reviewQueueEntry(entry));
      actions.appendChild(reviewButton);

      const cancelButton = document.createElement("button");
      cancelButton.type = "button";
      cancelButton.className = "button secondary small";
      cancelButton.textContent = "Cancelar";
      cancelButton.disabled = !queueEntryCanCancel(entry);
      cancelButton.title = queueEntryCancelTitle(entry);
      cancelButton.setAttribute("aria-label", `Cancelar entrada ${entry.entry_id || ""}`);
      cancelButton.addEventListener("click", () => cancelQueueEntry(entry));
      actions.appendChild(cancelButton);

      item.append(state, body, actions);
      queueList.appendChild(item);
    });
  } catch {
    renderQueueStatus(null, []);
    /* gateway apagado: la cola se rellenara cuando vuelva */
  }
}

if (queueClearButton) {
  queueClearButton.addEventListener("click", async () => {
    try {
      await gatewayJson("/api/hri/queue/clear", { method: "POST" });
    } catch {
      /* sin gateway no hay nada que limpiar */
    }
    refreshHriQueue();
  });
}
window.setInterval(() => refreshHriQueue(), 12000);

function normalizeHriText(text) {
  return String(text || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function maybeHandleShortReply(text) {
  const normalized = normalizeHriText(text);
  if (/^(si|vale|dale|ok|okey|confirmo|confirmar|adelante|hazlo)$/.test(normalized)) {
    if (candidateCommandText && !executeCandidateButton.disabled) {
      recordingStatus.textContent = "Confirmacion por voz aceptada. Ejecutando.";
      executeCandidate();
      return true;
    }
    // El servidor conserva el contexto conversacional y puede resolver un
    // "si" tras una aclaracion aunque el navegador no tenga candidato local.
    return false;
  }
  if (/^(no|cancela|cancelar|dejalo|olvidalo|nada)$/.test(normalized)) {
    resetCandidate();
    recordingStatus.textContent = "Orden descartada. Pideme otra cosa cuando quieras.";
    return Boolean(candidateCommandText);
  }
  if (/(^|\s)(repite|repitelo|otra vez|de nuevo)($|\s)/.test(normalized)) {
    if (lastExecutedHriText) {
      setTextCommandValue(lastExecutedHriText);
      recordingStatus.textContent = `Repitiendo la ultima orden: "${lastExecutedHriText}". Revisa y enviala.`;
    } else {
      recordingStatus.textContent = "No hay una orden anterior que repetir todavia.";
    }
    return true;
  }
  return false;
}

function renderRuntimeAction(state, options = {}) {
  const normalized = state && typeof state === "object" ? state : {};
  runtimeActionState = normalized;
  const phase = String(normalized.phase || "idle");
  const available = options.available !== false;
  runtimeActionValue.textContent = !available
    ? "Sin telemetria ROS"
    : normalized.action && normalized.action !== "none"
    ? formatToken(normalized.action)
    : "Sin accion";
  runtimePhaseValue.textContent = available ? formatToken(phase) : "no confirmado";
  runtimeActionValue.dataset.tone = available ? "ok" : "warn";
  runtimePhaseValue.dataset.tone = available ? "ok" : "warn";
  runtimeGoalValue.textContent = formatToken(normalized.goal_label || normalized.target);
  if (humanStateValue && hriBlockReason?.hidden) {
    const humanState = !available
      ? "Esperando conexion con el robot"
      : isRuntimeEmergency(normalized)
        ? "Atencion: parada aplicada"
        : isRuntimeBusy(normalized)
          ? "El robot esta ocupado; puedes pedir estado o parar"
          : phase === "awaiting_choice"
            ? "Espero tu siguiente indicacion"
            : "Listo para escuchar";
    humanStateValue.textContent = humanState;
    humanStateValue.dataset.tone = !available || phase === "emergency_stopped"
      ? "warn"
      : "ok";
  }
  runtimeActionIdValue.textContent = normalized.action_id || "-";
  runtimeCommandIdValue.textContent = normalized.command_id || normalized.extra?.command_id || "-";
  renderNextChips(
    normalized.suggested_next_actions,
    normalized.extra?.guided_options,
  );
  if (normalized.message && !clientBusy) {
    runtimeLockMessage.textContent = normalized.message;
  }
  if (available && terminalRuntimePhases.has(phase)) {
    const terminalStatus = {
      completed: "Accion completada. Puedes pedirme la siguiente tarea.",
      failed: "La accion no ha terminado bien. Puedes probar otra opcion.",
      blocked: "No he podido iniciar esa accion. Puedes elegir otra opcion.",
      canceled: "Accion cancelada. Estoy listo para otra tarea.",
      emergency_stopped: "Parada extrema aplicada.",
      awaiting_choice: "He llegado al punto indicado. Dime que quieres hacer.",
    };
    executionStatus.textContent = terminalStatus[phase] || "Estado actualizado.";
  }
  if (
    available
    && phase === "completed"
    && String(normalized.action || "") === "take_snapshot"
  ) {
    const snapshotActionKey = String(
      normalized.action_id
      || normalized.command_id
      || normalized.updated_at
      || "latest",
    );
    if (snapshotActionKey !== lastSnapshotActionKey) {
      lastSnapshotActionKey = snapshotActionKey;
      refreshSimulationSnapshot();
    }
  }
  const narratesExplorationArrival = phase === "dwell"
    && String(normalized.action || "") === "explore_environment";
  if ((terminalRuntimePhases.has(phase) || narratesExplorationArrival) && options.fromEvent) {
    const speechKey = `${normalized.action_id || "none"}:${phase}:${normalized.updated_at || ""}`;
    if (speechKey !== lastRuntimeSpeechKey) {
      lastRuntimeSpeechKey = speechKey;
      setRobotResponse(buildRuntimeSpokenResponse(normalized), { speak: true });
    }
  }
  syncActionGraph(normalized);
  renderUiLocks(currentState);
}

function renderRealOperationalTruth(truth) {
  if (!realRuntimeProfileStatus || !realPhaseStatus || !realMotionPermission || !realTelemetryStatus || !realBridgeStatus || !realCommandSetStatus || !realReleaseGateStatus || !realApprovalStatus || !realRosActionStatus || !realBlockingGates) {
    return;
  }
  const configured = truth?.configured_phase || {};
  const runtimeProfile = truth?.runtime_profile || {};
  const rosAction = truth?.ros_action || {};
  const telemetry = truth?.telemetry || {};
  const motionPermitted = truth?.motion_permitted === true;
  const launchedProfile = runtimeProfile.launched_profile || "Sin proceso";
  const gatewayProfile = runtimeProfile.gateway_deployment_profile || "gateway pendiente";
  realRuntimeProfileStatus.textContent = `${formatToken(launchedProfile)} · ${formatToken(gatewayProfile)}`;
  realRuntimeProfileStatus.dataset.tone = runtimeProfile.matches_configured_phase ? "ok" : "warn";
  realPhaseStatus.textContent = configured.label
    ? `${configured.label} · ${configured.configured && runtimeProfile.matches_configured_phase ? "verificada" : "sin verificar"}`
    : "Sin fase verificada";
  realPhaseStatus.dataset.tone = configured.configured && runtimeProfile.matches_configured_phase ? "ok" : "warn";
  realMotionPermission.textContent = motionPermitted ? "PERMITIDO POR GATES" : "BLOQUEADO: sin confirmacion ROS";
  realMotionPermission.dataset.tone = motionPermitted ? "ok" : "danger";
  realTelemetryStatus.textContent = telemetry.status === "not_exposed"
    ? "Gates de movimiento no expuestos"
    : formatToken(telemetry.status || "sin confirmar");
  realTelemetryStatus.dataset.tone = telemetry.motion_gate_available ? "ok" : "warn";
  const bridgeState = telemetry.bridge_state || {};
  const bridgeLastCommand = telemetry.bridge_last_command || {};
  realBridgeStatus.textContent = telemetry.bridge_available
    ? `${formatToken(bridgeState.backend || "desconocido")} · ${formatToken(bridgeLastCommand.state || bridgeState.state || "vivo")}`
    : "Sin estado fresco";
  realBridgeStatus.dataset.tone = telemetry.bridge_available ? "ok" : "warn";
  realCommandSetStatus.textContent = telemetry.command_set_verified
    ? `${telemetry.command_set_id || "vendor"} · verificado`
    : `${telemetry.command_set_id || "vendor"} · PENDIENTE`;
  realCommandSetStatus.dataset.tone = telemetry.command_set_verified ? "ok" : "danger";
  realReleaseGateStatus.textContent = telemetry.release_gate_eligible
    ? "v2 completa · integra · fresca"
    : "BLOQUEADA";
  realReleaseGateStatus.dataset.tone = telemetry.release_gate_eligible ? "ok" : "danger";
  const approval = telemetry.command_set_approval || {};
  realApprovalStatus.textContent = approval.valid
    ? `${approval.approval_id || "aprobada"} · solo lectura · vence ${approval.expires_at || "sin fecha"}`
    : approval.configured
      ? `INVALIDA · ${formatToken(approval.status || "rechazada")}`
      : "NO CONFIGURADA";
  realApprovalStatus.dataset.tone = approval.valid ? "ok" : "danger";
  realRosActionStatus.textContent = rosAction.available
    ? `${formatToken(rosAction.action)} · ${formatToken(rosAction.phase)} · action ${rosAction.action_id || "-"} · command ${rosAction.command_id || "-"}`
    : "Sin estado ROS confirmado";
  realRosActionStatus.dataset.tone = rosAction.available ? "ok" : "warn";
  realBlockingGates.replaceChildren();
  const gates = Array.isArray(truth?.blocking_gates) ? truth.blocking_gates : [];
  gates.forEach((item) => {
    const entry = document.createElement("li");
    entry.textContent = item?.reason || String(item || "Gate bloqueante sin detalle.");
    realBlockingGates.appendChild(entry);
  });
  if (gates.length === 0) {
    const entry = document.createElement("li");
    entry.textContent = motionPermitted
      ? "Todos los gates requeridos estan confirmados."
      : "No hay un permiso de movimiento confirmado por ROS.";
    realBlockingGates.appendChild(entry);
  }
}

function syncRealControlsFromState(state) {
  const configuredInterface = String(
    state?.interface
    || state?.runtime_config?.go2_interface
    || "",
  ).trim();
  if (go2Interface && !go2InterfaceTouched && configuredInterface) {
    go2Interface.value = configuredInterface;
    go2Interface.setAttribute("aria-invalid", "false");
  }

  const observedProfile = String(
    state?.real_operational_truth?.runtime_profile?.gateway_deployment_profile
    || state?.launched_profile
    || "",
  );
  if (
    realModeSelect
    && !realModeSelectTouched
    && observedProfile.startsWith("HARDWARE")
    && Array.from(realModeSelect.options).some((option) => option.value === observedProfile)
  ) {
    setSelectValue(realModeSelect, observedProfile);
  }
}

function renderRealStartStatus(state) {
  if (!realStartStatus) {
    return;
  }
  const mode = String(state?.mode || "IDLE");
  const operation = String(state?.operation || "idle");
  const status = String(state?.status || "ready");
  const gatewayAvailable = state?.gateway?.available === true;
  const runtimeProfile = state?.real_operational_truth?.runtime_profile || {};
  const launchedProfile = String(runtimeProfile.launched_profile || state?.launched_profile || "IDLE");
  const gatewayProfile = String(runtimeProfile.gateway_deployment_profile || "");
  const interfaceName = String(state?.interface || state?.runtime_config?.go2_interface || "").trim();

  if (mode.startsWith("HARDWARE") && operation === "starting") {
    setStatusState(
      realStartStatus,
      `Arrancando ${formatToken(launchedProfile)}${interfaceName ? ` por ${interfaceName}` : ""}...`,
      "loading",
    );
    return;
  }
  if (mode.startsWith("HARDWARE") && (status === "error" || status === "blocked" || operation === "error")) {
    setStatusState(
      realStartStatus,
      `El runtime Go2 no esta listo: ${state?.last_error || "revisa el ultimo evento de arranque."}`,
      "error",
    );
    return;
  }
  if (mode.startsWith("HARDWARE") && operation === "running") {
    if (gatewayAvailable && gatewayProfile === launchedProfile) {
      const readOnly = launchedProfile === "HARDWARE_SAFE_LAB";
      setStatusState(
        realStartStatus,
        `${formatToken(launchedProfile)} listo${interfaceName ? ` por ${interfaceName}` : ""}. ${readOnly ? "Solo lectura; movimiento bloqueado." : "Perfil vivo pendiente de todos los gates ROS."}`,
        "success",
      );
    } else {
      setStatusState(
        realStartStatus,
        `Proceso Go2 activo, pero el gateway aun no confirma ${formatToken(launchedProfile)}.`,
        "attention",
      );
    }
    return;
  }
  if (mode === "IDLE" && state?.last_error) {
    setStatusState(realStartStatus, `Ultimo arranque: ${state.last_error}`, "error");
    return;
  }
  setStatusState(
    realStartStatus,
    interfaceName
      ? `Interfaz ${interfaceName} preparada. Falta iniciar y confirmar solo lectura.`
      : "Indica la interfaz Ethernet y confirma el arranque de solo lectura.",
    interfaceName ? "attention" : "",
  );
}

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

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detailRaw = payload.detail;
    const message = typeof detailRaw === "object"
      ? (detailRaw.reason || detailRaw.code || `HTTP ${response.status}`)
      : detailRaw;
    const error = new Error(message || payload.error || `HTTP ${response.status}`);
    if (detailRaw && typeof detailRaw === "object") {
      error.detail = detailRaw;
    }
    throw error;
  }
  return payload;
}

function parsePpmSnapshot(buffer) {
  const bytes = new Uint8Array(buffer);
  let offset = 0;
  const isWhitespace = (value) => (
    value === 9 || value === 10 || value === 13 || value === 32
  );
  const skipHeaderSeparators = () => {
    while (offset < bytes.length) {
      if (isWhitespace(bytes[offset])) {
        offset += 1;
        continue;
      }
      if (bytes[offset] === 35) {
        while (offset < bytes.length && bytes[offset] !== 10) {
          offset += 1;
        }
        continue;
      }
      break;
    }
  };
  const nextToken = () => {
    skipHeaderSeparators();
    const start = offset;
    while (
      offset < bytes.length
      && !isWhitespace(bytes[offset])
      && bytes[offset] !== 35
    ) {
      offset += 1;
    }
    if (start === offset) {
      throw new Error("Cabecera PPM incompleta.");
    }
    let token = "";
    for (let index = start; index < offset; index += 1) {
      token += String.fromCharCode(bytes[index]);
    }
    return token;
  };

  if (nextToken() !== "P6") {
    throw new Error("Formato de fotografia no compatible.");
  }
  const widthToken = nextToken();
  const heightToken = nextToken();
  const maxValueToken = nextToken();
  if (!/^[1-9]\d*$/.test(widthToken) || !/^[1-9]\d*$/.test(heightToken)) {
    throw new Error("Dimensiones PPM invalidas.");
  }
  const width = Number(widthToken);
  const height = Number(heightToken);
  if (maxValueToken !== "255" || width > 4096 || height > 4096) {
    throw new Error("Fotografia PPM fuera de limites.");
  }
  if (offset >= bytes.length || !isWhitespace(bytes[offset])) {
    throw new Error("Separador PPM ausente.");
  }
  if (bytes[offset] === 13 && bytes[offset + 1] === 10) {
    offset += 2;
  } else {
    offset += 1;
  }
  const expectedLength = width * height * 3;
  if (
    expectedLength > 16 * 1024 * 1024
    || bytes.length - offset !== expectedLength
  ) {
    throw new Error("Raster PPM incompleto.");
  }
  return {
    width,
    height,
    pixels: bytes.slice(offset),
  };
}

function simulationSnapshotView(camera) {
  if (camera === "external") {
    return {
      container: simulationSnapshotExternal,
      image: simulationSnapshotExternalImage,
      status: simulationSnapshotExternalStatus,
      link: simulationSnapshotExternalLink,
    };
  }
  return {
    container: simulationSnapshotFront,
    image: simulationSnapshotImage,
    status: simulationSnapshotStatus,
    link: simulationSnapshotLink,
  };
}

function clearSimulationSnapshotPreview(camera) {
  const view = simulationSnapshotView(camera);
  if (simulationSnapshotObjectUrls[camera]) {
    URL.revokeObjectURL(simulationSnapshotObjectUrls[camera]);
    simulationSnapshotObjectUrls[camera] = "";
  }
  view.image.removeAttribute("src");
  view.image.hidden = true;
}

function hideSimulationSnapshot(camera) {
  const view = simulationSnapshotView(camera);
  clearSimulationSnapshotPreview(camera);
  view.container.hidden = true;
}

function showSimulationSnapshotLinkOnly(camera) {
  const view = simulationSnapshotView(camera);
  clearSimulationSnapshotPreview(camera);
  view.status.textContent = "Fotografia disponible para descargar.";
  view.container.hidden = false;
}

async function renderSimulationSnapshot(buffer, generation, camera) {
  const view = simulationSnapshotView(camera);
  const snapshot = parsePpmSnapshot(buffer);
  const canvas = document.createElement("canvas");
  canvas.width = snapshot.width;
  canvas.height = snapshot.height;
  const context = canvas.getContext("2d", { alpha: false });
  if (!context) {
    throw new Error("Vista previa no disponible.");
  }
  const imageData = context.createImageData(snapshot.width, snapshot.height);
  for (let source = 0, target = 0; source < snapshot.pixels.length; source += 3) {
    imageData.data[target] = snapshot.pixels[source];
    imageData.data[target + 1] = snapshot.pixels[source + 1];
    imageData.data[target + 2] = snapshot.pixels[source + 2];
    imageData.data[target + 3] = 255;
    target += 4;
  }
  context.putImageData(imageData, 0, 0);
  const preview = await new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) {
        resolve(blob);
      } else {
        reject(new Error("No se pudo crear la vista previa."));
      }
    }, "image/png");
  });
  if (generation !== simulationSnapshotRequestGeneration) {
    return;
  }
  clearSimulationSnapshotPreview(camera);
  simulationSnapshotObjectUrls[camera] = URL.createObjectURL(preview);
  view.image.src = simulationSnapshotObjectUrls[camera];
  view.image.hidden = false;
  view.status.textContent = "Vista previa disponible.";
  view.container.hidden = false;
}

async function refreshSimulationSnapshotView(camera, generation) {
  const view = simulationSnapshotView(camera);
  try {
    const response = await fetch(`${simulationSnapshotUrl}?camera=${camera}`, {
      cache: "no-store",
      headers: { Accept: "image/x-portable-pixmap" },
    });
    if (response.status === 404) {
      if (generation === simulationSnapshotRequestGeneration) {
        hideSimulationSnapshot(camera);
      }
      return false;
    }
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    const contentType = String(response.headers.get("content-type") || "").toLowerCase();
    if (!contentType.startsWith("image/x-portable-pixmap")) {
      throw new Error("Formato de fotografia no compatible.");
    }
    const buffer = await response.arrayBuffer();
    if (
      !buffer.byteLength
      || buffer.byteLength > 16 * 1024 * 1024
      || generation !== simulationSnapshotRequestGeneration
    ) {
      return false;
    }
    try {
      await renderSimulationSnapshot(buffer, generation, camera);
      return true;
    } catch {
      if (generation === simulationSnapshotRequestGeneration) {
        showSimulationSnapshotLinkOnly(camera);
      }
      return true;
    }
  } catch {
    if (generation === simulationSnapshotRequestGeneration && !simulationSnapshotObjectUrls[camera]) {
      hideSimulationSnapshot(camera);
    }
    view.container.hidden = true;
    return false;
  }
}

async function refreshSimulationSnapshot() {
  const generation = ++simulationSnapshotRequestGeneration;
  const available = await Promise.all([
    refreshSimulationSnapshotView("front", generation),
    refreshSimulationSnapshotView("external", generation),
  ]);
  if (generation === simulationSnapshotRequestGeneration) {
    simulationSnapshotEvidence.hidden = !available.some(Boolean);
  }
}

async function gatewayJson(path, options = {}) {
  const response = await fetch(`${gatewayBase}${path}`, {
    ...options,
    credentials: "include",
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detailRaw = payload.detail;
    const message = typeof detailRaw === "object"
      ? (detailRaw.reason || detailRaw.code || `HTTP ${response.status}`)
      : detailRaw;
    const error = new Error(message || payload.error || `HTTP ${response.status}`);
    if (detailRaw && typeof detailRaw === "object") {
      error.detail = detailRaw;
    }
    throw error;
  }
  return payload;
}

const PERCEPTION_HEALTH_DEFAULT_MAX_AGE_S = 30;

function perceptionFirstValue(source, paths) {
  for (const path of paths) {
    const value = path.split(".").reduce((current, key) => (
      current && typeof current === "object" ? current[key] : undefined
    ), source);
    if (value !== undefined && value !== null && value !== "") {
      return value;
    }
  }
  return undefined;
}

function perceptionBoolean(value) {
  if (typeof value === "boolean") {
    return value;
  }
  if (typeof value === "number" && Number.isFinite(value)) {
    return value !== 0;
  }
  if (typeof value === "string") {
    if (["true", "yes", "ok", "ready", "valid", "validated", "fresh", "aligned"].includes(value.toLowerCase())) {
      return true;
    }
    if (["false", "no", "error", "stale", "unavailable", "degraded", "invalid", "failed", "not_ready", "not_valid"].includes(value.toLowerCase())) {
      return false;
    }
  }
  return null;
}

function perceptionNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function perceptionTimestampMs(value) {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value > 1e12 ? value : value * 1000;
  }
  const parsed = Date.parse(String(value || ""));
  return Number.isFinite(parsed) ? parsed : null;
}

function perceptionAgeSeconds(health) {
  const explicitAge = perceptionNumber(perceptionFirstValue(health, [
    "age_seconds",
    "age_s",
    "health_age_seconds",
    "age",
    "last_seen_age_s",
  ]));
  if (explicitAge !== null && explicitAge >= 0) {
    return explicitAge;
  }
  const timestamp = perceptionTimestampMs(perceptionFirstValue(health, [
    "updated_at",
    "timestamp",
    "observed_at",
  ]));
  if (timestamp === null) {
    return null;
  }
  const age = (Date.now() - timestamp) / 1000;
  return age >= -2 ? Math.max(0, age) : null;
}

function perceptionAgeLabel(ageSeconds) {
  if (!Number.isFinite(ageSeconds)) {
    return "edad n/d";
  }
  if (ageSeconds < 60) {
    return `${Math.round(ageSeconds)} s`;
  }
  if (ageSeconds < 3600) {
    return `${Math.floor(ageSeconds / 60)} min`;
  }
  return `${Math.floor(ageSeconds / 3600)} h`;
}

function perceptionBooleanLabel(value, positive, negative) {
  if (value === true) {
    return positive;
  }
  if (value === false) {
    return negative;
  }
  return "sin dato";
}

function perceptionEvidenceStatus(value, falseTone = "degraded") {
  if (value === true) {
    return "ready";
  }
  if (value === false) {
    return falseTone;
  }
  return "unavailable";
}

function perceptionEvidenceItem(label, status, detail) {
  const item = document.createElement("div");
  item.className = "perception-evidence";
  item.dataset.tone = status;
  item.setAttribute("role", "listitem");
  const heading = document.createElement("span");
  heading.className = "perception-evidence-label";
  const mark = document.createElement("span");
  mark.className = "perception-evidence-mark";
  mark.setAttribute("aria-hidden", "true");
  mark.textContent = status === "ready" ? "OK" : status === "degraded" ? "!" : "--";
  heading.append(mark, document.createTextNode(label));
  const value = document.createElement("strong");
  value.className = "perception-evidence-value";
  value.textContent = status === "ready"
    ? "Listo"
    : status === "degraded"
      ? "Degradado"
      : "No disponible";
  const detailNode = document.createElement("small");
  detailNode.className = "perception-evidence-detail";
  detailNode.textContent = detail || "Sin evidencia";
  item.append(heading, value, detailNode);
  return item;
}

function renderPerceptionReadiness(healthPayload, context = {}) {
  if (!perceptionReadinessStatus || !perceptionReadinessUpdated || !perceptionEvidenceGrid) {
    return;
  }
  const nestedHealth = perceptionFirstValue(context, ["perception_health", "health"]);
  const health = healthPayload && typeof healthPayload === "object"
    ? healthPayload
    : nestedHealth && typeof nestedHealth === "object"
      ? nestedHealth
      : {};
  const healthAvailable = Object.keys(health).length > 0;
  const ageSeconds = perceptionAgeSeconds(health);
  const maxAgeSeconds = perceptionNumber(perceptionFirstValue(health, [
    "max_age_seconds",
    "freshness.max_age_seconds",
    "freshness.max_age_s",
  ])) ?? PERCEPTION_HEALTH_DEFAULT_MAX_AGE_S;
  const explicitStale = perceptionBoolean(perceptionFirstValue(health, [
    "stale",
    "is_stale",
    "freshness.stale",
  ]));
  const explicitFresh = perceptionBoolean(perceptionFirstValue(health, [
    "fresh",
    "is_fresh",
    "freshness.is_fresh",
  ]));
  const stale = explicitStale === true
    || explicitFresh === false
    || (ageSeconds !== null && ageSeconds > maxAgeSeconds);

  const monitor = perceptionBoolean(perceptionFirstValue(health, [
    "health_monitor_available",
    "monitor_available",
    "monitor.available",
  ]) ?? perceptionFirstValue(context, ["health_monitor_available", "monitor_available"]));
  const depthAlignment = perceptionBoolean(perceptionFirstValue(health, [
    "depth_alignment_valid",
    "depth_alignment_ok",
    "depth_alignment",
    "depth_aligned",
    "depth.alignment_valid",
    "depth.alignment",
    "depth.aligned",
    "depth.tf_valid",
    "spatial_sources.depth.aligned",
  ]));
  const depthFresh = perceptionBoolean(perceptionFirstValue(health, [
    "depth_fresh",
    "depth_freshness_ok",
    "depth_freshness",
    "depth.fresh",
    "depth.freshness_ok",
    "spatial_sources.depth.fresh",
  ]));
  const lidarFresh = perceptionBoolean(perceptionFirstValue(health, [
    "lidar_fresh",
    "lidar_freshness_ok",
    "lidar_freshness",
    "lidar.fresh",
    "lidar.freshness_ok",
    "spatial_sources.lidar.fresh",
  ]));
  const calibration = perceptionBoolean(perceptionFirstValue(health, [
    "calibration_valid",
    "calibration_validated",
    "calibration_status",
    "calibrated",
    "calibration.valid",
    "calibration.validated",
    "calibration.ok",
    "signals.calibration_valid",
    "spatial_sources.depth.external_calibration_valid",
  ]));
  const tfValid = perceptionBoolean(perceptionFirstValue(health, [
    "tf_valid",
    "signals.tf_valid",
    "depth.tf_valid",
  ]));
  const sourceMode = String(perceptionFirstValue(health, [
    "camera_source_mode",
    "spatial_sources.depth.source_mode",
  ]) || "").toLowerCase();
  const externalRgbd = sourceMode === "external_rgbd_map";
  const cameraAlias = String(perceptionFirstValue(health, [
    "camera_alias",
    "spatial_sources.depth.camera_alias",
  ]) || "");
  const calibrationReasonsRaw = perceptionFirstValue(health, [
    "calibration_reasons",
    "spatial_sources.depth.external_calibration_reasons",
  ]);
  const calibrationReasons = Array.isArray(calibrationReasonsRaw)
    ? calibrationReasonsRaw.filter(Boolean).map(String)
    : [];
  const syncValid = perceptionBoolean(perceptionFirstValue(health, [
    "image_scan_sync_valid",
    "image_scan_synchronized",
    "image_scan_sync.valid",
    "image_scan_sync.ok",
    "sync.valid",
    "spatial_sources.depth.timestamps_synchronized",
    "spatial_sources.lidar.timestamps_synchronized",
  ]));
  const syncDelta = perceptionNumber(perceptionFirstValue(health, [
    "image_scan_sync_delta_s",
    "image_scan_delta_s",
    "camera_scan_sync_delta_s",
    "camera_scan_delta_s",
    "sync_delta_s",
    "sync_delta_seconds",
    "image_scan_sync_delta",
    "image_scan_sync.delta_s",
    "image_scan_sync.delta_seconds",
    "sync.delta_s",
    "spatial_sources.depth.image_depth_delta_seconds",
    "spatial_sources.lidar.image_scan_delta_seconds",
  ]));
  const syncLimit = perceptionNumber(perceptionFirstValue(health, [
    "image_scan_sync_max_delta_s",
    "max_sync_delta_s",
    "image_scan_sync.max_delta_s",
    "sync.max_delta_s",
    "max_delta_s",
  ])) ?? 0.2;
  const imageFrame = perceptionFirstValue(health, [
    "image_frame_id",
    "camera_frame_id",
    "image.frame_id",
    "camera.frame_id",
    "image_frame",
    "sync.image_frame_id",
    "spatial_sources.depth.frame_id",
  ]);
  const scanFrame = perceptionFirstValue(health, [
    "scan_frame_id",
    "lidar_frame_id",
    "scan.frame_id",
    "lidar.frame_id",
    "scan_frame",
    "sync.scan_frame_id",
  ]);
  const syncStatus = syncValid !== null
    ? perceptionEvidenceStatus(syncValid)
    : syncDelta !== null
      ? syncDelta <= syncLimit ? "ready" : "degraded"
      : "unavailable";
  const depthStatus = depthAlignment === false || depthFresh === false || tfValid === false
    ? "degraded"
    : depthAlignment === true && depthFresh === true && tfValid === true
      ? "ready"
      : "unavailable";
  const timestamp = perceptionTimestampMs(perceptionFirstValue(health, [
    "updated_at",
    "timestamp",
    "observed_at",
  ]));
  const telemetryStatus = !healthAvailable || timestamp === null
    ? "unavailable"
    : stale ? "degraded" : "ready";
  const evidence = [
    perceptionEvidenceItem(
      "Telemetria",
      telemetryStatus,
      ageSeconds !== null
        ? `${perceptionAgeLabel(ageSeconds)} de antiguedad`
        : "timestamp no disponible",
    ),
    perceptionEvidenceItem(
      "Monitor",
      perceptionEvidenceStatus(monitor, "unavailable"),
      monitor === true
        ? "monitor activo"
        : String(perceptionFirstValue(health, ["health_monitor_error", "monitor_error"]) || "monitor no disponible"),
    ),
    perceptionEvidenceItem(
      "Depth / TF",
      depthStatus,
      `alineacion ${perceptionBooleanLabel(depthAlignment, "ok", "fallida")} · frescura ${perceptionBooleanLabel(depthFresh, "ok", "antigua")} · TF ${perceptionBooleanLabel(tfValid, "ok", "invalida")}`,
    ),
    perceptionEvidenceItem(
      "Calibracion",
      perceptionEvidenceStatus(calibration),
      calibration === true
        ? "validada"
        : calibrationReasons.length
          ? calibrationReasons.join(" · ")
          : "no validada",
    ),
    perceptionEvidenceItem(
      externalRgbd ? "RGB / depth" : "Imagen / scan",
      syncStatus,
      syncDelta !== null
        ? `delta ${syncDelta.toFixed(3)} s / limite ${syncLimit.toFixed(3)} s · ${imageFrame || "frame imagen n/d"}${externalRgbd ? "" : ` -> ${scanFrame || "frame scan n/d"}`}`
        : `delta n/d · ${imageFrame || "frame imagen n/d"}${externalRgbd ? "" : ` -> ${scanFrame || "frame scan n/d"}`}`,
    ),
  ];
  if (externalRgbd) {
    evidence.splice(2, 0, perceptionEvidenceItem(
      "Camara primaria",
      cameraAlias ? "ready" : "degraded",
      cameraAlias ? `${cameraAlias} · RGB-D orbital fija` : "alias de camara no disponible",
    ));
  } else {
    evidence.splice(3, 0, perceptionEvidenceItem(
      "LiDAR",
      perceptionEvidenceStatus(lidarFresh),
      perceptionBooleanLabel(lidarFresh, "fresco", "antiguo"),
    ));
  }
  const healthState = String(perceptionFirstValue(health, ["state", "status", "readiness"]) || "").toLowerCase();
  const overallStatus = !healthAvailable || healthState === "unavailable"
    ? "unavailable"
    : monitor === false
      ? "unavailable"
      : stale || evidence.some((item) => item.dataset.tone !== "ready")
        ? "degraded"
        : healthState === "ready" && health.motion_target_ready !== false
          ? "ready"
          : "degraded";
  perceptionReadinessStatus.dataset.tone = overallStatus;
  perceptionReadinessStatus.textContent = overallStatus === "ready"
    ? "Listo"
    : overallStatus === "degraded"
      ? "Degradado"
      : "No disponible";
  perceptionReadinessUpdated.textContent = timestamp === null
    ? "Timestamp no disponible"
    : `${stale ? "Telemetria antigua" : "Telemetria actual"} · ${new Date(timestamp).toLocaleTimeString("es-ES")}`;
  perceptionEvidenceGrid.replaceChildren(...evidence);
}

function scanAcceptanceEvidence(perceptionPayload, runtimePayload) {
  const inventory = perceptionPayload?.inventory || {};
  const health = perceptionPayload?.health || {};
  const gate = perceptionPayload?.scan_gate || {};
  const runtime = runtimePayload?.state || {};
  const actionId = String(runtime.action_id || "").trim();
  const actionUpdatedAt = String(runtime.updated_at || "").trim();
  const inventoryRevision = String(inventory.updated_at || "").trim();
  const reasons = [];

  if (
    runtimePayload?.monitor_error
    || runtimePayload?.monitor_available === false
    || runtime.available !== true
  ) {
    reasons.push("El estado ROS de la exploracion no esta disponible.");
  }
  if (String(runtime.action || "") !== "explore_environment") {
    reasons.push("La ultima accion confirmada no es explore_environment.");
  }
  if (String(runtime.phase || "") !== "completed") {
    reasons.push("explore_environment debe terminar en completed antes de aceptar.");
  }
  if (!actionId || ["none", "null", "unknown"].includes(actionId.toLowerCase())) {
    reasons.push("Falta el action_id confirmado de la exploracion.");
  }
  if (!actionUpdatedAt) {
    reasons.push("Falta la revision temporal del action state.");
  }
  if (perceptionPayload?.monitor_error || perceptionPayload?.monitor_available === false) {
    reasons.push("El inventario de percepcion no esta disponible.");
  }
  if (perceptionPayload?.health_monitor_error || perceptionPayload?.health_monitor_available === false) {
    reasons.push("La salud de percepcion no esta disponible.");
  }
  if (inventory.available !== true || !inventoryRevision) {
    reasons.push("No hay un inventario actual disponible para revisar.");
  }
  if (String(gate.inventory_updated_at || "").trim() !== inventoryRevision) {
    reasons.push("La revision expuesta no corresponde al inventario actual.");
  }
  if (
    String(health.state || "").toLowerCase() !== "ready"
    || health.valid !== true
    || health.stale === true
    || health.motion_target_ready !== true
    || health.perception_not_ready !== false
  ) {
    reasons.push("La salud de percepcion esta obsoleta, invalida o no lista.");
  }

  return {
    available: reasons.length === 0,
    reason: reasons.join(" "),
    action_id: actionId,
    action_updated_at: actionUpdatedAt,
    inventory_revision: inventoryRevision,
  };
}

function scanAcceptanceEvidenceMatches(expected, current) {
  return Boolean(expected && current)
    && expected.action_id === current.action_id
    && expected.action_updated_at === current.action_updated_at
    && expected.inventory_revision === current.inventory_revision;
}

function scanAcceptanceReason(evidence) {
  return "Cobertura avanzada e inventario revisados desde el Centro de Control. "
    + `Evidencia: action_id=${evidence.action_id}; action_updated_at=${evidence.action_updated_at}; inventory_revision=${evidence.inventory_revision}.`;
}

function scanInventoryViewModel(payload, runtimePayload = null) {
  const inventory = payload?.inventory && typeof payload.inventory === "object"
    ? payload.inventory
    : {};
  const gate = payload?.scan_gate && typeof payload.scan_gate === "object"
    ? payload.scan_gate
    : {};
  const review = gate.review && typeof gate.review === "object" ? gate.review : {};
  const inventoryChange = gate.inventory_change && typeof gate.inventory_change === "object"
    ? gate.inventory_change
    : {};
  const runtime = runtimePayload?.state && typeof runtimePayload.state === "object"
    ? runtimePayload.state
    : {};
  const revision = String(inventory.updated_at || gate.inventory_updated_at || "").trim();
  const reviewedRevision = String(review.inventory_updated_at || "").trim();
  const scanState = String(inventory.scan_state || "").trim().toLowerCase();
  const runtimeExploring = String(runtime.action || "") === "explore_environment";
  const scanInProgress = scanState === "scanning"
    || (runtimeExploring && busyRuntimePhases.has(String(runtime.phase || "")));
  const explorationCompleted = runtimeExploring && String(runtime.phase || "") === "completed";
  const inventoryAvailable = inventory.available === true;
  const changeDetected = inventoryChange.must_rescan === true
    || (review.must_rescan === true && Boolean(reviewedRevision));
  const phase = String(gate.phase || "needs_scan");
  const rescanRequired = changeDetected || phase === "scan_stale";
  const complete = !scanInProgress && !rescanRequired && inventoryAvailable
    && (gate.scan_ready === true || explorationCompleted || scanState === "completed");
  const changeReason = String(
    inventoryChange.reason
      || (changeDetected ? review.reason : "")
      || (rescanRequired ? gate.reason : "")
      || "",
  ).trim();

  let status = "Inventario pendiente";
  let progressLabel = "Sin progreso disponible";
  if (scanInProgress) {
    status = "Actualizacion de inventario en curso";
    progressLabel = `Fase ROS: ${formatToken(runtime.phase || scanState || "scanning")}`;
  } else if (changeDetected) {
    status = "Inventario invalidado";
    progressLabel = "El entorno cambio desde la revision aceptada";
  } else if (rescanRequired) {
    status = "Inventario obsoleto";
    progressLabel = "Debe completarse una actualizacion nueva";
  } else if (complete && gate.scan_ready === true) {
    status = "Inventario listo";
    progressLabel = "Inventario actualizado y gate abierto";
  } else if (complete) {
    status = "Inventario actualizado";
    progressLabel = "Inventario disponible; falta revision o aceptacion";
  } else if (inventoryAvailable) {
    status = "Inventario disponible";
    progressLabel = `Gate: ${formatToken(phase)}`;
  }

  let changeLabel = "Sin inventario";
  if (changeDetected) {
    changeLabel = "Cambio material detectado";
  } else if (reviewedRevision && revision === reviewedRevision) {
    changeLabel = "Sin cambios desde la revision";
  } else if (inventoryAvailable && revision) {
    changeLabel = "Nueva revision disponible";
  }

  let recommendation = "Actualizacion recomendada para crear un inventario actual.";
  if (scanInProgress) {
    recommendation = "Actualizacion en curso; espera a la revision nueva antes de actuar.";
  } else if (rescanRequired) {
    recommendation = `Actualizacion requerida: ${changeReason || "el inventario actual ya no es valido."}`;
  } else if (gate.scan_ready === true) {
    recommendation = "Actualizacion no necesaria: el inventario actual conserva el gate abierto.";
  } else if (inventoryAvailable) {
    recommendation = "Actualizacion no necesaria por ahora; revisa y acepta el inventario actual.";
  }

  return {
    changeDetected,
    changeLabel,
    changeReason,
    complete,
    inventory,
    inventoryAvailable,
    phase,
    progressLabel,
    recommendation,
    rescanRequired,
    revision,
    scanInProgress,
    source: String(inventory.source || "").trim(),
    status,
  };
}

function renderScanProgress(progress, model) {
  if (!progress) {
    return;
  }
  if (model.scanInProgress) {
    progress.removeAttribute("value");
    progress.textContent = "Actualizacion en curso";
    return;
  }
  const value = model.complete ? 100 : 0;
  progress.value = value;
  progress.textContent = `${value}%`;
}

function renderScanInventoryStatus(payload, runtimePayload = null) {
  const model = scanInventoryViewModel(payload, runtimePayload);
  const revisionLabel = model.revision || "Sin revision";
  const tone = model.rescanRequired || model.changeDetected
    ? "warn"
    : model.complete ? "ok" : "neutral";

  if (perceptionScanStatus) {
    perceptionScanStatus.textContent = model.status;
    perceptionScanStatus.dataset.tone = tone;
  }
  if (perceptionScanProgressLabel) {
    perceptionScanProgressLabel.textContent = model.progressLabel;
  }
  renderScanProgress(perceptionScanProgress, model);
  if (perceptionSourceValue) {
    perceptionSourceValue.textContent = model.source ? formatToken(model.source) : "No disponible";
    perceptionSourceValue.title = model.source;
  }
  if (perceptionRevisionValue) {
    perceptionRevisionValue.textContent = revisionLabel;
    perceptionRevisionValue.title = model.revision;
  }
  if (perceptionChangeValue) {
    perceptionChangeValue.textContent = model.changeLabel;
    perceptionChangeValue.title = model.changeReason;
    perceptionChangeValue.dataset.tone = model.changeDetected ? "warn" : model.inventoryAvailable ? "ok" : "neutral";
  }
  if (perceptionRescanRecommendation) {
    perceptionRescanRecommendation.textContent = model.recommendation;
    perceptionRescanRecommendation.dataset.tone = model.rescanRequired ? "warn" : model.complete ? "ok" : "neutral";
  }
  if (perceptionRescanButton) {
    perceptionRescanButton.disabled = model.scanInProgress || !canUsePerceptionPrompt();
    perceptionRescanButton.title = model.scanInProgress
      ? "Ya hay una actualizacion de inventario en curso."
      : model.recommendation;
  }
  if (perceptionInventoryOutput) {
    perceptionInventoryOutput.textContent = formatJson({
      inventory: model.inventory,
      scan_gate: payload?.scan_gate || {},
      health: payload?.health || {},
      monitor_available: payload?.monitor_available,
      monitor_error: payload?.monitor_error || null,
    });
  }

  if (realScanStatus) {
    realScanStatus.textContent = model.status;
    realScanStatus.dataset.tone = tone;
  }
  if (realScanProgressLabel) {
    realScanProgressLabel.textContent = model.progressLabel;
  }
  renderScanProgress(realScanProgress, model);
  if (realScanRevisionValue) {
    realScanRevisionValue.textContent = revisionLabel;
    realScanRevisionValue.title = model.revision;
  }
  if (realScanChangeValue) {
    realScanChangeValue.textContent = model.changeLabel;
    realScanChangeValue.title = model.changeReason;
    realScanChangeValue.dataset.tone = model.changeDetected ? "warn" : model.inventoryAvailable ? "ok" : "neutral";
  }
  return model;
}

function renderRealScanReview(payload, runtimePayload = null) {
  if (!realScanSummary || !realScanReason || !realScanOutput) {
    return;
  }
  const gate = payload?.scan_gate || {};
  const health = payload?.health || {};
  const review = gate?.review || {};
  const scanModel = renderScanInventoryStatus(payload, runtimePayload);
  const ready = Boolean(gate.scan_ready);
  const inventoryAvailable = Boolean(payload?.inventory?.available);
  const evidence = scanAcceptanceEvidence(payload, runtimePayload);
  const phase = String(gate.phase || "needs_scan");
  const reviewInvalidated = review.must_rescan === true
    && Boolean(String(review.inventory_updated_at || "").trim());
  const rescanRequired = phase === "scan_stale" || reviewInvalidated || scanModel.rescanRequired;
  const alreadyAccepted = Boolean(review.scan_coverage_complete)
    && Boolean(review.operator_accepted)
    && String(review.inventory_updated_at || "").trim() === evidence.inventory_revision;
  realScanAcceptanceEvidence = evidence.available && !alreadyAccepted ? evidence : null;
  realScanSummary.textContent = ready
    ? "Entorno reconocido y aceptado."
    : rescanRequired
      ? "La cobertura avanzada debe recuperarse antes de actuar."
      : `Gate: ${formatToken(phase)}`;
  const acceptanceReason = alreadyAccepted
    ? "El inventario actual ya esta aceptado para la evidencia de exploracion mostrada."
    : evidence.reason;
  const gateReason = String(gate.reason || "").trim();
  realScanReason.textContent = [
    rescanRequired ? gateReason : acceptanceReason,
    rescanRequired ? acceptanceReason : gateReason,
  ].filter((reason, index, reasons) => reason && reasons.indexOf(reason) === index).join(" ")
    || "Actualiza el inventario, revisa la evidencia y acepta la sesion.";
  realScanOutput.textContent = formatJson({
    scan_ready: ready,
    inventory_available: inventoryAvailable,
    health_state: health.state || "unavailable",
    coverage_complete: Boolean(review.scan_coverage_complete),
    operator_accepted: Boolean(review.operator_accepted),
    acceptance_evidence: {
      available: evidence.available,
      reason: acceptanceReason || null,
      action_id: evidence.action_id || null,
      action_updated_at: evidence.action_updated_at || null,
      inventory_revision: evidence.inventory_revision || null,
      reviewed_inventory_revision: review.inventory_updated_at || null,
    },
  });
  if (acceptRealScanButton) {
    acceptRealScanButton.disabled = !realScanAcceptanceEvidence || clientBusy;
    acceptRealScanButton.title = acceptRealScanButton.disabled
      ? acceptanceReason || "Necesita evidencia actual de exploracion e inventario."
      : "Confirma que la cobertura avanzada y el inventario se han revisado presencialmente.";
  }
}

function setOperatorObjectStatus(message, tone = "neutral") {
  if (!operatorObjectStatus) {
    return;
  }
  operatorObjectStatus.textContent = message;
  operatorObjectStatus.dataset.tone = tone;
}

function renderOperatorObjectCatalog(payload) {
  if (!operatorObjectClass || !operatorObjectAdd) {
    return;
  }
  const catalog = Array.isArray(payload?.class_catalog) ? payload.class_catalog : [];
  const previous = operatorObjectClass.value;
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "Selecciona una clase";
  const options = catalog.map((item) => {
    const option = document.createElement("option");
    option.value = String(item.object_class || "");
    option.textContent = String(item.label || item.object_class || "Clase");
    option.title = formatToken(item.risk || "unknown");
    return option;
  }).filter((option) => option.value);
  operatorObjectClass.replaceChildren(placeholder, ...options);
  if (options.some((option) => option.value === previous)) {
    operatorObjectClass.value = previous;
  }
  const count = Number(payload?.object_count || 0);
  setOperatorObjectStatus(
    count ? `${count} declarados · solo semantica` : "Solo semantica",
    count ? "ok" : "neutral",
  );
  operatorObjectAdd.disabled = !currentState?.gateway?.available || options.length === 0;
}

async function registerOperatorObject(event) {
  event.preventDefault();
  if (!requireGatewayForHri() || !operatorObjectForm) {
    return;
  }
  const aliases = String(operatorObjectAliases?.value || "")
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
  setOperatorObjectStatus("Registrando...", "neutral");
  if (operatorObjectAdd) {
    operatorObjectAdd.disabled = true;
  }
  try {
    await gatewayJson("/api/perception/operator-objects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        object_class: operatorObjectClass?.value || "",
        label: operatorObjectLabel?.value || "",
        color: operatorObjectColor?.value || null,
        aliases,
        presence_confirmed: Boolean(operatorObjectPresence?.checked),
      }),
    });
    if (operatorObjectLabel) operatorObjectLabel.value = "";
    if (operatorObjectColor) operatorObjectColor.value = "";
    if (operatorObjectAliases) operatorObjectAliases.value = "";
    if (operatorObjectPresence) operatorObjectPresence.checked = false;
    setOperatorObjectStatus("Objeto registrado · solo semantica", "ok");
    await refreshPerceptionEnvironment();
    await refreshActionGraph();
  } catch (error) {
    setOperatorObjectStatus(error.message, "warn");
  } finally {
    if (operatorObjectAdd) {
      operatorObjectAdd.disabled = !currentState?.gateway?.available;
    }
  }
}

async function removeOperatorObject(objectId) {
  if (!requireGatewayForHri()) {
    return;
  }
  setOperatorObjectStatus("Retirando...", "neutral");
  try {
    await gatewayJson(`/api/perception/operator-objects/${encodeURIComponent(objectId)}`, {
      method: "DELETE",
    });
    await refreshPerceptionEnvironment();
    await refreshActionGraph();
  } catch (error) {
    setOperatorObjectStatus(error.message, "warn");
  }
}

function renderPerceptionEnvironment(payload, perceptionPayload = null) {
  if (!perceptionSummary || !perceptionList) {
    return;
  }
  const perception = payload?.perception || {};
  const inventory = perceptionPayload?.inventory || {};
  const zones = Array.isArray(payload?.known_zones) ? payload.known_zones : [];
  const inventoryDetections = Array.isArray(inventory.detections)
    ? inventory.detections
    : [];
  const detections = inventoryDetections.length
    ? inventoryDetections
    : zones.filter((item) => item?.kind === "perceived_object");
  if (
    !payload
    || (!perception.available && !inventory.available && !inventory.semantic_available)
  ) {
    perceptionSummary.textContent = "Sin inventario activo.";
    perceptionList.textContent = "La camara externa aun no ha publicado inventario.";
    return;
  }
  const summary = inventory.summary || perception.summary || {};
  const classes = summary.classes || {};
  const classText = Object.entries(classes)
    .map(([name, count]) => `${count} ${formatToken(name)}`)
    .join(", ");
  const motionReadyCount = Number.isFinite(Number(summary.motion_ready_count))
    ? Number(summary.motion_ready_count)
    : detections.filter((item) => Boolean(item?.motion_target_ready)).length;
  const staleCount = detections.filter((item) => Boolean(item?.stale) || item?.observed_in_current_frame === false).length;
  const replacementCount = detections.filter((item) => Boolean(item?.requires_real_perception_replacement)).length;
  const simulationMode = currentState?.mode === "SIMULATION" || actionGraphMode === "SIMULATION";
  const replacementText = replacementCount
    ? simulationMode
      ? `${replacementCount} se confirmaran con la camara del laboratorio.`
      : `${replacementCount} necesitan confirmacion de la camara real.`
    : "Todos estan confirmados para este modo.";
  perceptionSummary.textContent = [
    `${inventory.detection_count || perception.detection_count || detections.length || 0} objetos reconocidos${classText ? `: ${classText}` : ""}.`,
    `${motionReadyCount} preparados para interactuar.`,
    staleCount
      ? `${staleCount} han cambiado: actualiza la vista antes de acercarte.`
      : "La vista esta actualizada.",
    replacementText,
  ].join(" ");
  perceptionSummary.dataset.tone = staleCount || replacementCount ? "warn" : "ok";
  perceptionList.replaceChildren();
  if (!detections.length) {
    perceptionList.textContent = "No hay objetos percibidos publicados todavia.";
    return;
  }
  buildPerceptionObjectModels(detections).slice(0, 10).forEach((model) => {
    const item = model.item;
    const spatial = item.spatial_validation && typeof item.spatial_validation === "object"
      ? item.spatial_validation
      : {};
    const motionReady = Object.prototype.hasOwnProperty.call(item, "motion_target_ready")
      ? Boolean(item.motion_target_ready)
      : Boolean(item.validated);
    const chip = document.createElement("article");
    chip.className = "perception-chip";
    chip.dataset.status = motionReady && !model.stale && !model.requiresReplacement ? "ok" : "warn";
    const body = document.createElement("div");
    body.className = "perception-chip-body";
    const label = document.createElement("strong");
    label.textContent = model.label || item.name || "Objeto";
    const detail = document.createElement("small");
    const parts = [
      item.object_class ? formatToken(item.object_class) : null,
      item.color ? formatToken(item.color) : null,
      model.stale
        ? `obsoleto${Number.isFinite(Number(item.last_seen_age_s)) ? ` ${Number(item.last_seen_age_s).toFixed(1)} s` : ""}`
        : item.observed_in_current_frame === true
          ? "frame actual"
          : "frescura n/d",
      motionReady ? "movimiento validado" : "solo observacion",
      model.requiresReplacement ? "requiere percepcion real" : null,
      spatial.modality && spatial.modality !== "none" ? formatToken(spatial.modality) : null,
      item.ambiguous ? "ambiguo" : null,
    ].filter(Boolean);
    detail.textContent = parts.join(" · ");
    body.append(label, detail);

    const facts = document.createElement("dl");
    facts.className = "perception-object-facts";
    const factValues = [
      ["Fuente", item.source || inventory.source || "No disponible"],
      ["Confianza", Number.isFinite(Number(item.confidence)) ? formatConfidence(item.confidence) : "No disponible"],
      ["Distancia", Number.isFinite(Number(item.distance_m)) ? `${Number(item.distance_m).toFixed(2)} m` : "No disponible"],
    ];
    factValues.forEach(([name, value]) => {
      const fact = document.createElement("div");
      const term = document.createElement("dt");
      const description = document.createElement("dd");
      term.textContent = name;
      description.textContent = name === "Fuente" ? formatToken(value) : value;
      fact.append(term, description);
      facts.appendChild(fact);
    });
    body.appendChild(facts);

    const affordances = Array.isArray(item.affordances)
      ? item.affordances.filter((affordance) => String(affordance || "").trim())
      : [];
    const affordanceBlock = document.createElement("div");
    affordanceBlock.className = "perception-affordances";
    const affordanceLabel = document.createElement("span");
    affordanceLabel.textContent = "Affordances publicadas";
    const affordanceList = document.createElement("ul");
    if (affordances.length) {
      affordances.forEach((affordance) => {
        const entry = document.createElement("li");
        entry.textContent = perceptionAffordanceLabel(affordance);
        affordanceList.appendChild(entry);
      });
    } else {
      const entry = document.createElement("li");
      entry.textContent = "No publicadas";
      entry.dataset.empty = "true";
      affordanceList.appendChild(entry);
    }
    affordanceBlock.append(affordanceLabel, affordanceList);
    body.appendChild(affordanceBlock);
    if (model.validationReason) {
      const reason = document.createElement("p");
      reason.className = "perception-chip-reason";
      reason.textContent = model.validationReason;
      reason.setAttribute("role", "note");
      body.appendChild(reason);
    }

    const actions = document.createElement("div");
    actions.className = "perception-chip-actions";
    const queryButton = document.createElement("button");
    queryButton.type = "button";
    queryButton.className = "button ghost small";
    queryButton.textContent = "Opciones";
    queryButton.title = model.queryCommand;
    queryButton.setAttribute("aria-label", `Consultar opciones para ${model.target}`);
    queryButton.disabled = !canUsePerceptionPrompt();
    queryButton.addEventListener("click", () => runPerceptionObjectCommand(
      model.queryCommand,
      { dialogueOnly: true },
    ));
    actions.appendChild(queryButton);

    if (model.approachCommand !== model.queryCommand) {
      const approachButton = document.createElement("button");
      approachButton.type = "button";
      approachButton.className = "button secondary small";
      approachButton.textContent = "Acercarse";
      approachButton.title = model.validationReason || model.approachCommand;
      approachButton.setAttribute("aria-label", `Acercarse a ${model.target}`);
      approachButton.disabled = !model.canApproach || !canUsePerceptionPrompt();
      approachButton.addEventListener("click", () => runPerceptionObjectCommand(
        model.approachCommand,
      ));
      actions.appendChild(approachButton);
    }

    if (item.source === "operator_declared") {
      const removeButton = document.createElement("button");
      removeButton.type = "button";
      removeButton.className = "button ghost small perception-chip-remove";
      removeButton.textContent = "×";
      removeButton.title = `Retirar ${model.target} del inventario de esta sesion`;
      removeButton.setAttribute("aria-label", removeButton.title);
      removeButton.addEventListener("click", () => removeOperatorObject(item.object_id));
      actions.appendChild(removeButton);
    }

    chip.append(body, actions);
    perceptionList.appendChild(chip);
  });
}

async function refreshPerceptionEnvironment() {
  if (!currentState?.gateway?.available) {
    renderPerceptionReadiness(null);
    renderPerceptionEnvironment(null);
    renderRealScanReview(null);
    renderOperatorObjectCatalog(null);
    return;
  }
  try {
    const [environment, perception, runtime, operatorObjects] = await Promise.all([
      gatewayJson("/api/environment"),
      gatewayJson("/api/perception/inventory"),
      gatewayJson("/api/runtime/action-state"),
      gatewayJson("/api/perception/operator-objects"),
    ]);
    renderOperatorObjectCatalog(operatorObjects);
    renderPerceptionReadiness(perception?.health, perception);
    renderPerceptionEnvironment(environment, perception);
    renderRuntimeAction(runtime?.state || {}, {
      available: runtime?.monitor_available !== false && runtime?.state?.available === true,
    });
    renderRealScanReview(perception, runtime);
  } catch {
    setOperatorObjectStatus("Registro no disponible", "warn");
    renderPerceptionReadiness(null, currentState?.gateway?.body || {});
    if (perceptionSummary && perceptionList) {
      perceptionSummary.textContent = "No se pudo consultar percepcion.";
      perceptionList.textContent = "Revisa que el gateway HRI siga activo.";
      if (perceptionInventoryOutput) {
        perceptionInventoryOutput.textContent = "ERROR: inventario no disponible.";
      }
    }
    renderRealScanReview(null);
  }
}

async function acceptRealScan() {
  if (!requireGatewayForHri()) {
    return;
  }
  setClientBusy(true);
  try {
    const [perception, runtime] = await Promise.all([
      gatewayJson("/api/perception/inventory"),
      gatewayJson("/api/runtime/action-state"),
    ]);
    const currentEvidence = scanAcceptanceEvidence(perception, runtime);
    if (!currentEvidence.available) {
      throw new Error(currentEvidence.reason || "Falta evidencia actual para aceptar la cobertura.");
    }
    if (!realScanAcceptanceEvidence || !scanAcceptanceEvidenceMatches(
      realScanAcceptanceEvidence,
      currentEvidence,
    )) {
      throw new Error(
        "La evidencia de exploracion o la revision del inventario cambio; revisa el estado actual antes de aceptar.",
      );
    }
    const payload = await gatewayJson("/api/perception/scan-review", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scan_coverage_complete: true,
        operator_accepted: true,
        reason: scanAcceptanceReason(currentEvidence),
      }),
    });
    realScanOutput.textContent = formatJson(payload);
    await refreshPerceptionEnvironment();
    await refreshActionGraph();
  } catch (error) {
    realScanAcceptanceEvidence = null;
    realScanSummary.textContent = "Aceptacion bloqueada.";
    realScanReason.textContent = error.message;
    realScanOutput.textContent = `ERROR: ${error.message}`;
  } finally {
    setClientBusy(false);
  }
}

async function repeatRealScan() {
  if (!canUsePerceptionPrompt()) {
    return;
  }
  setClientBusy(true);
  executionStatus.textContent = "Actualizando inventario desde la camara externa...";
  try {
    await Promise.all([refreshPerceptionEnvironment(), refreshActionGraph()]);
  } finally {
    setClientBusy(false);
  }
}

function renderTests(commands) {
  if (!commands || !commands.tests) {
    testsGrid.textContent = "Tests no disponibles.";
    return;
  }
  const selected = new Set(Array.from(document.querySelectorAll(".evidence-test:checked")).map((input) => input.value));
  testsGrid.innerHTML = "";
  Object.entries(commands.tests).forEach(([id, meta]) => {
    const card = document.createElement("div");
    card.className = "test-card";
    const checkLabel = document.createElement("label");
    checkLabel.className = "evidence-check";
    const check = document.createElement("input");
    check.type = "checkbox";
    check.className = "evidence-test";
    check.value = id;
    check.checked = selected.has(id);
    const text = document.createElement("span");
    text.textContent = "Incluir en evidencia";
    checkLabel.append(check, text);
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = `${meta.label} (${meta.timeout}s)`;
    button.disabled = clientBusy || !centerOnline || Boolean(currentState?.ui_locks?.transitioning);
    button.addEventListener("click", async () => {
      if (button.disabled) {
        return;
      }
      commandResult.textContent = `Ejecutando ${meta.label}...`;
      try {
        const result = await api("/api/control/tests/run", {
          method: "POST",
          body: JSON.stringify({ test: id }),
        });
        renderCommandResult(result);
        await refreshState();
      } catch (error) {
        commandResult.textContent = `ERROR: ${error.message}`;
      }
    });
    card.append(button, checkLabel);
    testsGrid.appendChild(card);
  });
}

function renderState(state) {
  currentState = state;
  voiceSafetyHold = String(state?.operation || "") === "stopping"
    || String(state?.operation || "") === "emergency_stop"
    || isRuntimeEmergency(state?.runtime_action?.state || {});
  if (voiceSafetyHold) {
    stopRobotSpeech();
  }
  connectRuntimeEvents();
  setConnectionStatus(true);
  const statusTone = state.status === "ready" ? "ok" : state.status === "error" || state.status === "blocked" ? "danger" : "warn";
  setPill(modePill, `Modo: ${state.mode}`, statusTone);
  setPill(operationPill, `Estado: ${state.operation}`, statusTone);
  setPill(gatewayPill, state.gateway?.available ? "Gateway: activo" : "Gateway: parado", state.gateway?.available ? "ok" : "warn");
  runtimeSummary.textContent = runtimeSummaryLabel(state);
  scenarioSummary.textContent = state.scenario ? formatToken(state.scenario) : "Sin escenario";
  displaySummary.textContent = state.display?.available ? "GNOME listo" : "Sin display";
  rosSummary.textContent = `Dominio ${state.runtime_config?.ros_domain_id || "42"}`;
  renderResourcesSummary(state.resources);
  renderReleaseGateSummary(state.release_gate);
  renderGo2ReadinessSummary(state.go2_readiness);
  processSummary.textContent = `${countActiveProcesses(state.processes)} activos`;
  renderDisplayAvailability(state);
  renderAsrStatus(state.gateway?.body?.asr || null);
  renderSemanticInterpreterStatus(state.semantic_interpreter || null);
  renderPerceptionReadiness(
    state.gateway?.body?.perception_health,
    state.gateway?.body || {},
  );
  syncRealControlsFromState(state);
  renderRealStartStatus(state);
  renderRuntimeAction(state.runtime_action?.state || {}, {
    available: state.runtime_action?.available === true,
  });
  renderRealOperationalTruth(state.real_operational_truth || null);
  refreshPerceptionEnvironment();
  refreshOperationalGuide();
  syncScenarioOptions(
    state.commands?.scenarios,
    state.runtime_config?.default_scenario || "lab_discovery",
  );
  syncScenarioSelectorFromConfig(state);
  hostOutput.textContent = formatJson(state.host || {});
  resourcesOutput.textContent = formatJson({
    resources: state.resources || {},
    release_gate: state.release_gate || {},
    go2_readiness: state.go2_readiness || {},
    go2_command_set: state.go2_command_set || {},
  });
  processOutput.textContent = formatJson(state.processes || {});
  renderRuntimeConfig(state.runtime_config || {});
  if (state.real_mode_policy) {
    realModeOutput.textContent = formatJson({
      configured_phase: state.real_operational_truth?.configured_phase || null,
      motion_permission: state.real_operational_truth?.motion_permission || "blocked",
      blocking_gates: state.real_operational_truth?.blocking_gates || [],
    });
  }
  renderTests(state.commands);
  renderUiLocks(state);
  refreshHriQueue();
  const readyForHri = simulationHriReady(state);
  const readyKey = `${state.mode}:${state.scenario || "default"}:${state.run_id || "runtime"}`;
  if (readyForHri && readyKey !== lastReadyAnnouncementKey) {
    lastReadyAnnouncementKey = readyKey;
    setRobotResponse(simulationReadyMessage(state.scenario), {
      speak: state.gateway?.body?.tts?.available === true,
    });
  } else if (!readyForHri && state.mode === "IDLE") {
    lastReadyAnnouncementKey = "";
  }
  // Refresca el grafo si cambia el modo O el escenario (mapa): cada mapa tiene su
  // grafo real de zonas/objetos/marcas.
  const scenario =
    state.scenario || state.runtime_config?.default_scenario || null;
  if (
    state.mode !== actionGraphMode ||
    (scenario && scenario !== actionGraphScenario)
  ) {
    refreshActionGraph();
  }
}

function renderDisplayAvailability(state) {
  const displayAvailable = Boolean(state.display?.available);
  const displayText = state.display?.message || "Estado grafico desconocido.";
  displayMessage.textContent = displayAvailable
    ? displayText
    : `${displayText} Para abrir Gazebo, RViz2 o rqt usa el icono V2 00 Centro de Control desde GNOME.`;
  displayMessage.dataset.tone = displayAvailable ? "ok" : "warn";

  const toolMeta = state.commands?.tools || {};
  nativeToolButtons.forEach((button) => {
    const toolId = button.dataset.tool;
    const requiresDisplay = Boolean(toolMeta[toolId]?.requires_display);
    const disabled = requiresDisplay && !displayAvailable;
    if (disabled) {
      button.dataset.displayDisabled = "1";
      lockButton(button, true, "Requiere sesion grafica. Abre V2 00 Centro de Control desde el escritorio Ubuntu.");
    } else {
      delete button.dataset.displayDisabled;
      button.title = toolMeta[toolId]?.label || "";
    }
  });

  [visualizersCheck, realVisualizersCheck].forEach((checkbox) => {
    if (!checkbox) {
      return;
    }
    checkbox.disabled = !displayAvailable;
    checkbox.title = displayAvailable
      ? ""
      : "Sin sesion grafica: el runtime puede arrancar headless, pero no abrir ventanas nativas.";
    if (!displayAvailable) {
      checkbox.checked = false;
    }
  });
}

function setSelectValue(select, value) {
  if (select && value !== undefined && value !== null) {
    select.value = String(value);
  }
}

function syncScenarioOptions(scenarios, preferredScenario = "") {
  if (!scenarios || typeof scenarios !== "object") {
    return;
  }
  const entries = Object.entries(scenarios).filter(([id]) => String(id).trim());
  if (!entries.length) {
    return;
  }
  const known = new Set(entries.map(([id]) => String(id)));
  [scenarioSelect, configDefaultScenario].forEach((select) => {
    if (!select) {
      return;
    }
    const current = String(select.value || "");
    const fragment = document.createDocumentFragment();
    entries.forEach(([id, label]) => {
      const option = document.createElement("option");
      option.value = String(id);
      option.textContent = String(label || formatToken(id));
      fragment.appendChild(option);
    });
    select.replaceChildren(fragment);
    const next = known.has(current)
      ? current
      : known.has(String(preferredScenario || ""))
        ? String(preferredScenario)
        : String(entries[0][0]);
    setSelectValue(select, next);
  });
}

function syncScenarioSelectorFromConfig(state) {
  const configuredScenario = state.runtime_config?.default_scenario || "lab_discovery";
  if (
    scenarioSelect
    && !scenarioSelectTouched
    && state.mode === "IDLE"
    && state.operation === "idle"
  ) {
    setSelectValue(scenarioSelect, configuredScenario);
  }
}

function renderRuntimeConfig(config) {
  if (!config || Object.keys(config).length === 0) {
    runtimeConfigOutput.textContent = "Configuracion no disponible.";
    return;
  }
  configRosDomain.value = config.ros_domain_id || "42";
  setSelectValue(configRmw, config.rmw_implementation || "rmw_cyclonedds_cpp");
  setSelectValue(configLocalhost, config.ros_localhost_only ?? "0");
  setSelectValue(configTargetMode, config.target_mode || "SIMULATION");
  setSelectValue(configDefaultScenario, config.default_scenario || "lab_discovery");
  setSelectValue(configDefaultBackend, config.default_backend || "whisper");
  configGo2Interface.value = config.go2_interface || "";
  if (go2Interface && !go2InterfaceTouched && !go2Interface.value.trim()) {
    go2Interface.value = config.go2_interface || "";
  }
  runtimeConfigOutput.textContent = formatJson(config);
}

async function refreshLogs() {
  try {
    const logs = await api("/api/control/logs");
    logsOutput.textContent = formatJson(logs);
  } catch (error) {
    logsOutput.textContent = `ERROR: ${error.message}`;
  }
}

async function refreshState() {
  try {
    const state = await api(stateUrl);
    renderState(state);
    await refreshLogs();
  } catch (error) {
    setConnectionStatus(false, error);
    commandResult.textContent = `No se pudo consultar el Centro de Control: ${error.message}`;
    commandResult.dataset.state = "error";
  }
}

async function startSimulation() {
  if (startSimulationButton.disabled) {
    return;
  }
  const idleLabel = startSimulationButton.textContent || "Levantar todo";
  startSimulationButton.textContent = "Arrancando...";
  startSimulationButton.setAttribute("aria-busy", "true");
  startSimulationButton.dataset.uiState = "loading";
  if (simulationLaunchStatus) {
    simulationLaunchStatus.textContent = "Arrancando...";
    delete simulationLaunchStatus.dataset.tone;
    simulationLaunchStatus.dataset.state = "loading";
  }
  setClientBusy(true, "Solicitando arranque de simulacion...");
  try {
    const result = await api("/api/control/start-simulation", {
      method: "POST",
      body: JSON.stringify({
        scenario: scenarioSelect.value,
        backend: backendSelect.value,
        visualizers: visualizersCheck.checked,
        rebuild_gateway: rebuildGatewayCheck.checked,
        force_stop_existing: true,
      }),
    });
    renderCommandResult(result);
    await refreshState();
    if (simulationLaunchStatus) {
      const scenarioLabel = scenarioSelect.selectedOptions[0]?.textContent || formatToken(scenarioSelect.value);
      simulationLaunchStatus.textContent = `${scenarioLabel}: arranque solicitado. Esperando estado del runtime.`;
      simulationLaunchStatus.dataset.tone = "ok";
      simulationLaunchStatus.dataset.state = "success";
    }
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
    if (simulationLaunchStatus) {
      simulationLaunchStatus.textContent = `No se pudo iniciar: ${error.message}`;
      simulationLaunchStatus.dataset.tone = "danger";
      simulationLaunchStatus.dataset.state = "error";
    }
  } finally {
    startSimulationButton.textContent = idleLabel;
    startSimulationButton.setAttribute("aria-busy", "false");
    delete startSimulationButton.dataset.uiState;
    setClientBusy(false);
  }
}

async function startRealSafe() {
  if (startRealButton.disabled) {
    return;
  }
  const requestedInterface = go2Interface.value.trim();
  if (!requestedInterface) {
    commandResult.textContent = "ERROR: indica la interfaz Ethernet real del Go2.";
    go2Interface.setAttribute("aria-invalid", "true");
    setStatusState(realStartStatus, "Indica la interfaz Ethernet antes de iniciar el modo seguro.", "error");
    go2Interface.focus();
    return;
  }
  if (!realReadonlyCheck.checked) {
    commandResult.textContent = "ERROR: confirma que el arranque Go2 es solo lectura y no autoriza movimiento.";
    setStatusState(realStartStatus, "Confirma el arranque de solo lectura antes de iniciar.", "attention");
    realReadonlyCheck.focus();
    return;
  }
  go2Interface.setAttribute("aria-invalid", "false");
  const idleLabel = startRealButton.textContent || "Iniciar modo Go2 seguro";
  startRealButton.textContent = "Iniciando...";
  startRealButton.setAttribute("aria-busy", "true");
  startRealButton.dataset.uiState = "loading";
  setStatusState(realStartStatus, "Solicitando conexion Go2 de solo lectura...", "loading");
  setClientBusy(true, "Solicitando modo Go2 seguro...");
  try {
    const result = await api("/api/control/start-real-safe", {
      method: "POST",
      body: JSON.stringify({
        backend: realBackendSelect.value,
        interface: requestedInterface,
        visualizers: realVisualizersCheck.checked,
        run_preflight: realPreflightCheck.checked,
        force_stop_existing: true,
        confirm_readonly: realReadonlyCheck.checked,
      }),
    });
    renderCommandResult(result);
    setStatusState(realStartStatus, "Solicitud aceptada. Verificando proceso, gateway y perfil...", "loading");
    await refreshState();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
    setStatusState(realStartStatus, `No se pudo iniciar el modo seguro: ${error.message}`, "error");
  } finally {
    startRealButton.textContent = idleLabel;
    startRealButton.setAttribute("aria-busy", "false");
    delete startRealButton.dataset.uiState;
    setClientBusy(false);
  }
}

async function stopRuntime() {
  if (stopButton.disabled) {
    return;
  }
  resetHardwareConfirmation();
  voiceSafetyHold = true;
  cancelVoiceActivity();
  setClientBusy(true, "Parando runtime...");
  try {
    const result = await api("/api/control/stop", { method: "POST" });
    renderCommandResult(result);
    await refreshState();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
  } finally {
    setClientBusy(false);
  }
}

async function emergencyStop() {
  resetHardwareConfirmation();
  voiceSafetyHold = true;
  cancelVoiceActivity();
  commandResult.textContent = "PARADA ROJA solicitada...";
  if (realEmergencyResult) {
    realEmergencyResult.textContent = "PARADA ROJA solicitada; esperando respuesta ROS...";
  }
  try {
    const result = await api("/api/control/emergency-stop", { method: "POST" });
    renderCommandResult(result);
    if (realEmergencyResult) {
      const requested = result?.ros_stop_requested === true;
      const confirmed = result?.physical_stop_confirmed === true;
      const errors = Array.isArray(result?.errors) ? result.errors : [];
      realEmergencyResult.textContent = [
        requested ? "ROS: parada solicitada." : "ROS: envio de parada no confirmado.",
        confirmed
          ? "Robot fisico: parada confirmada por telemetria."
          : "Robot fisico: SIN CONFIRMACION; usa la parada fisica y verifica el estado.",
        ...errors,
      ].join("\n");
      realEmergencyResult.dataset.tone = confirmed ? "ok" : "danger";
    }
    await refreshState();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
    if (realEmergencyResult) {
      realEmergencyResult.textContent = `FALLO DE PARADA ROS: ${error.message}\nUsa la parada fisica inmediatamente.`;
      realEmergencyResult.dataset.tone = "danger";
    }
  }
}

async function openTool(tool) {
  const button = nativeToolButtons.find((item) => item.dataset.tool === tool);
  if (button?.disabled) {
    commandResult.textContent = button.title || "Herramienta bloqueada por el estado actual.";
    return;
  }
  commandResult.textContent = `Abriendo ${tool}...`;
  try {
    const result = await api("/api/control/open-tool", {
      method: "POST",
      body: JSON.stringify({ tool }),
    });
    renderCommandResult(result);
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
  }
}

async function closeTools() {
  if (closeToolsButton.disabled) {
    return;
  }
  setClientBusy(true, "Cerrando herramientas nativas abiertas desde el Centro...");
  try {
    const result = await api("/api/control/close-tool", {
      method: "POST",
      body: JSON.stringify({ tool: null }),
    });
    renderCommandResult(result);
    await refreshState();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
  } finally {
    setClientBusy(false);
  }
}

async function configureRealMode() {
  if (armRealModeButton.disabled) {
    return;
  }
  setClientBusy(true, "Verificando el perfil real activo...");
  try {
    const result = await api("/api/control/real-mode", {
      method: "POST",
      body: JSON.stringify({
        mode: realModeSelect.value,
        confirm_physical_presence: realPresenceCheck.checked,
        map_validated: realMapCheck.checked,
        allow_full: realFullCheck.checked,
      }),
    });
    realModeOutput.textContent = formatJson(result);
    renderCommandResult(result);
    await refreshState();
  } catch (error) {
    realModeOutput.textContent = `ERROR: ${error.message}`;
    commandResult.textContent = `ERROR: ${error.message}`;
  } finally {
    setClientBusy(false);
  }
}

async function refreshDiagnostics() {
  diagnosticsOutput.textContent = "Consultando Git, Docker y ROS...";
  try {
    const result = await api("/api/control/diagnostics");
    diagnosticsOutput.textContent = formatJson(result);
  } catch (error) {
    diagnosticsOutput.textContent = `ERROR: ${error.message}`;
  }
}

async function refreshResources() {
  resourcesOutput.textContent = "Consultando GPU y RAM local...";
  try {
    const result = await api("/api/control/resources");
    resourcesOutput.textContent = formatJson(result);
    renderResourcesSummary(result);
  } catch (error) {
    resourcesOutput.textContent = `ERROR: ${error.message}`;
  }
}

function renderContracts(payload) {
  const summary = payload.summary || {};
  const gatewayAvailable = Boolean(payload.gateway?.available);
  const actionContract = payload.contracts?.action_contract || {};
  const unavailableText = gatewayAvailable
    ? "Gateway activo, pero algun contrato no respondio."
    : "Gateway parado. Lanza simulacion o modo Go2 seguro para consultar contratos vivos.";
  contractsSummary.innerHTML = "";
  [
    ["Acciones", actionContract.available ? `${summary.actions || 0} acciones` : "No disponible"],
    ["Perfiles", summary.profiles?.length ? summary.profiles.join(", ") : "Sin datos"],
    ["Auditoria", summary.audit_status || (gatewayAvailable ? "Consultar detalle" : "Gateway parado")],
  ].forEach(([label, value]) => {
    const item = document.createElement("article");
    const title = document.createElement("span");
    const body = document.createElement("strong");
    title.textContent = label;
    body.textContent = value;
    item.append(title, body);
    contractsSummary.appendChild(item);
  });
  contractsOutput.textContent = actionContract.available ? formatJson(payload) : `${unavailableText}\n\n${formatJson(payload)}`;
}

async function refreshContracts() {
  contractsOutput.textContent = "Consultando contratos HRI...";
  try {
    const result = await api("/api/control/contracts");
    renderContracts(result);
  } catch (error) {
    contractsOutput.textContent = `ERROR: ${error.message}`;
  }
}

async function startRosbag() {
  if (startRosbagButton.disabled) {
    return;
  }
  setClientBusy(true, "Iniciando rosbag2...");
  rosbagOutput.textContent = "Iniciando rosbag2...";
  try {
    const result = await api("/api/control/rosbag/start", {
      method: "POST",
      body: JSON.stringify({
        preset: rosbagPresetSelect.value,
        label: rosbagLabelInput.value.trim() || "control-center",
      }),
    });
    rosbagOutput.textContent = formatJson(result);
    await refreshState();
  } catch (error) {
    rosbagOutput.textContent = `ERROR: ${error.message}`;
  } finally {
    setClientBusy(false);
  }
}

async function stopRosbag() {
  if (stopRosbagButton.disabled) {
    return;
  }
  setClientBusy(true, "Parando rosbag2...");
  rosbagOutput.textContent = "Parando rosbag2...";
  try {
    const result = await api("/api/control/rosbag/stop", { method: "POST" });
    rosbagOutput.textContent = formatJson(result);
    await refreshState();
  } catch (error) {
    rosbagOutput.textContent = `ERROR: ${error.message}`;
  } finally {
    setClientBusy(false);
  }
}

async function saveRuntimeConfig() {
  if (saveRuntimeConfigButton.disabled) {
    return;
  }
  setClientBusy(true, "Guardando configuracion runtime...");
  try {
    const payload = {
      ros_domain_id: String(configRosDomain.value || "42"),
      rmw_implementation: configRmw.value,
      ros_localhost_only: configLocalhost.value,
      target_mode: configTargetMode.value,
      default_scenario: configDefaultScenario.value,
      default_backend: configDefaultBackend.value,
      go2_interface: configGo2Interface.value.trim(),
    };
    const result = await api("/api/control/runtime-config", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    runtimeConfigOutput.textContent = formatJson(result);
    commandResult.textContent = "Configuracion guardada. Se aplicara a nuevos procesos.";
    await refreshState();
  } catch (error) {
    runtimeConfigOutput.textContent = `ERROR: ${error.message}`;
    commandResult.textContent = `ERROR: ${error.message}`;
  } finally {
    setClientBusy(false);
  }
}

function setHriBusy(value) {
  hriBusy = value;
  renderUiLocks(currentState);
}

function setSemanticCanonicalPreview(command) {
  semanticCanonicalCommandText = String(command || "").trim();
  if (!semanticCanonicalPreviewButton) {
    return;
  }
  semanticCanonicalPreviewButton.disabled = !semanticCanonicalCommandText;
  semanticCanonicalPreviewButton.title = semanticCanonicalCommandText
    ? `Previsualizar con parser cerrado: ${semanticCanonicalCommandText}`
    : "Sin frase canonica validada.";
}

function resetSemanticReparseHint() {
  if (!semanticCanonicalValue || !semanticMappingValue || !semanticReparseBoundaryValue) {
    return;
  }
  setSemanticCanonicalPreview("");
  semanticCanonicalValue.textContent = "Sin frase canonica.";
  semanticMappingValue.textContent = "Esperando interpretacion.";
  semanticReparseBoundaryValue.textContent =
    "La capa inteligente solo muestra una propuesta; ejecutar exige parser cerrado, grafo y safety.";
  delete semanticReparseBoundaryValue.dataset.tone;
}

function resetSemanticCandidateSummary() {
  if (
    !semanticCandidateActionValue
    || !semanticCandidateObjectValue
    || !semanticCandidateRiskValue
    || !semanticCandidateValidationValue
  ) {
    return;
  }
  semanticCandidateActionValue.textContent = "Sin candidato semantico.";
  semanticCandidateObjectValue.textContent = "Sin objeto.";
  semanticCandidateRiskValue.textContent = "-";
  semanticCandidateValidationValue.textContent = "Esperando schema.";
  delete semanticCandidateRiskValue.dataset.tone;
  delete semanticCandidateValidationValue.dataset.tone;
}

function formatConfidence(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return "sin confianza";
  }
  return `${Math.round(Math.max(0, Math.min(1, number)) * 100)}%`;
}

function summarizeSemanticObject(objectPayload) {
  if (!objectPayload || typeof objectPayload !== "object") {
    return "Sin objeto.";
  }
  const parts = [];
  const descriptor = String(objectPayload.descriptor || objectPayload.object_id || "").trim();
  const objectClass = String(objectPayload.class || "").trim();
  const color = String(objectPayload.color || "").trim();
  const reference = String(objectPayload.reference || "").trim();
  const relativePosition = String(objectPayload.relative_position || "").trim();
  const distance = Number(objectPayload.distance_hint_m);

  if (descriptor) {
    parts.push(descriptor);
  } else if (objectClass) {
    parts.push(formatToken(objectClass));
  }
  if (color) {
    parts.push(formatToken(color));
  }
  if (reference && reference !== "unspecified") {
    parts.push(formatToken(reference));
  }
  if (relativePosition && relativePosition !== "unknown") {
    parts.push(formatToken(relativePosition));
  }
  if (Number.isFinite(distance)) {
    parts.push(`${distance.toFixed(1)} m`);
  }
  return parts.length ? parts.join(" · ") : "Objeto sin detalles.";
}

function renderSemanticCandidateSummary(dialogue) {
  if (
    !semanticCandidateActionValue
    || !semanticCandidateObjectValue
    || !semanticCandidateRiskValue
    || !semanticCandidateValidationValue
  ) {
    return;
  }
  const semantic = dialogue?.semantic_interpreter || null;
  const candidate = semantic?.candidate || null;
  if (!candidate) {
    resetSemanticCandidateSummary();
    return;
  }

  const intent = formatToken(candidate.intent || "unknown");
  const requestedAction = formatToken(candidate.requested_action || "none");
  const candidateStatus = formatToken(candidate.candidate_status || "unknown");
  const risk = formatToken(candidate.risk_level || "none");
  const validation = semantic?.validation || {};
  const schemaStatus = formatToken(validation.schema_status || "unknown");
  const policyStatus = formatToken(validation.policy_status || "unknown");
  const confirmation = candidate.requires_confirmation ? "confirmacion" : "sin confirmacion";
  const ambiguity = String(candidate.ambiguity || "none");

  semanticCandidateActionValue.textContent = `${intent} · ${requestedAction} · ${candidateStatus}`;
  semanticCandidateObjectValue.textContent = summarizeSemanticObject(candidate.object);
  semanticCandidateRiskValue.textContent = `${risk} · ${formatConfidence(candidate.confidence)} · ${confirmation}`;
  semanticCandidateValidationValue.textContent = `${schemaStatus} / ${policyStatus}`;

  delete semanticCandidateRiskValue.dataset.tone;
  delete semanticCandidateValidationValue.dataset.tone;
  if (risk.includes("blocked") || ambiguity !== "none") {
    semanticCandidateRiskValue.dataset.tone = "warn";
  } else if (risk === "medium") {
    semanticCandidateRiskValue.dataset.tone = "warn";
  } else {
    semanticCandidateRiskValue.dataset.tone = "ok";
  }
  semanticCandidateValidationValue.dataset.tone =
    validation.schema_status === "ok" && validation.policy_status === "ok"
      ? "ok"
      : "danger";
}

function renderSemanticReparseHint(dialogue) {
  if (!semanticCanonicalValue || !semanticMappingValue || !semanticReparseBoundaryValue) {
    return;
  }
  const semantic = dialogue?.semantic_interpreter || null;
  const candidate = semantic?.candidate || null;
  const hint = candidate?.reparse_hint || null;
  if (!hint) {
    resetSemanticReparseHint();
    return;
  }

  const canonicalText = String(hint.canonical_text || "").trim();
  const mappingReason = String(hint.mapping_reason || "unknown");
  const sourceAction = String(hint.source_action || "").trim();
  const recovery = semantic?.recovery || {};
  const recoveryApplied = Boolean(recovery.applied);
  const recoveryBackend = String(
    recovery.active_backend || recovery.candidate_source || recovery.method || "",
  ).trim();
  const recoverySummary = recoveryApplied
    ? `recuperado por ${formatToken(recoveryBackend || "semantic interpreter")} (${formatConfidence(recovery.confidence)})`
    : "";
  const validationOk = semantic?.validation?.schema_status === "ok"
    && semantic?.validation?.policy_status === "ok";
  const executionBoundary = semantic?.execution_boundary || {};
  const nonActuating = executionBoundary.executed === false
    && executionBoundary.may_publish_ros === false
    && executionBoundary.may_call_task_manager === false;

  semanticCanonicalValue.textContent = canonicalText || "Necesita aclaracion.";
  const mappingText = sourceAction
    ? `${formatToken(mappingReason)} · ${formatToken(sourceAction)}`
    : formatToken(mappingReason);
  semanticMappingValue.textContent = [mappingText, recoverySummary]
    .filter(Boolean)
    .join(" · ");
  if (validationOk && nonActuating && canonicalText) {
    setSemanticCanonicalPreview(canonicalText);
    semanticReparseBoundaryValue.textContent =
      recoveryApplied
        ? "Frase recuperada y auditable. Si confirmas, vuelve al parser cerrado; no cruza directo a ROS."
        : "Frase canonica auditable. Si confirmas, vuelve al parser cerrado; no cruza directo a ROS.";
    semanticReparseBoundaryValue.dataset.tone = "ok";
    return;
  }
  if (validationOk && nonActuating) {
    setSemanticCanonicalPreview("");
    semanticReparseBoundaryValue.textContent =
      "La interpretacion no tiene frase ejecutable. El sistema debe preguntar o bloquear.";
    semanticReparseBoundaryValue.dataset.tone = "warn";
    return;
  }
  setSemanticCanonicalPreview("");
  semanticReparseBoundaryValue.textContent =
    "ATENCION: la frontera semantica no cumple el contrato no ejecutor.";
  semanticReparseBoundaryValue.dataset.tone = "danger";
}

function resetCandidate(options = {}) {
  resetHardwareConfirmation();
  candidateCommandText = "";
  candidateActionName = "";
  candidateValue.textContent = "Sin candidato.";
  if (!options.keepHriBlockReason) {
    resetHriBlockReason();
  }
  executeCandidateButton.disabled = true;
  if (!options.keepSemanticHint) {
    resetSemanticReparseHint();
    resetSemanticCandidateSummary();
  }
  if (!options.keepHriAlternatives) {
    resetHriAlternatives();
  }
  if (typeof hideActionGraphConfirm === "function") {
    hideActionGraphConfirm();
  }
}

function hardwareConfirmationFromPayload(payload) {
  const confirmation = payload?.hardware_confirmation;
  return confirmation && typeof confirmation === "object" ? confirmation : null;
}

function resetHardwareConfirmation(options = {}) {
  if (hardwareConfirmationExpiryTimer) {
    window.clearTimeout(hardwareConfirmationExpiryTimer);
    hardwareConfirmationExpiryTimer = null;
  }
  pendingHardwareConfirmation = null;
  if (hardwareConfirmationPanel) {
    hardwareConfirmationPanel.hidden = true;
  }
  if (hardwareConfirmationStatus) {
    hardwareConfirmationStatus.textContent = options.message || "Sin confirmacion pendiente.";
  }
}

function activeHardwareConfirmation() {
  if (!pendingHardwareConfirmation) {
    return null;
  }
  if (
    pendingHardwareConfirmation.sessionId !== dialogueSessionId
    || pendingHardwareConfirmation.commandText !== candidateCommandText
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
  const expiresInSeconds = Number(confirmation.expires_in_seconds);
  const confirmationCount = Math.max(0, Number(confirmation.confirmation_count) || 0);
  const requiredConfirmations = Math.max(1, Number(confirmation.required_confirmations) || 1);
  const remainingConfirmations = Math.max(0, Number(confirmation.remaining_confirmations) || 0);
  const status = String(confirmation.status || "pending").toLowerCase();
  const browserRequestToken = String(confirmation.browser_request_token || "").trim();

  if (!challengeId || confirmation.authorized || ["expired", "canceled", "invalidated", "consumed"].includes(status)) {
    const message = status === "expired"
      ? "La confirmacion de hardware ha caducado. Previsualiza la orden de nuevo."
      : "La confirmacion de hardware ya no esta disponible. Previsualiza la orden de nuevo.";
    resetHardwareConfirmation({ message });
    executionStatus.textContent = message;
    return false;
  }

  pendingHardwareConfirmation = {
    challengeId,
    commandText,
    sessionId: dialogueSessionId,
    browserRequestToken,
  };
  if (hardwareConfirmationExpiryTimer) {
    window.clearTimeout(hardwareConfirmationExpiryTimer);
  }
  if (Number.isFinite(expiresInSeconds) && expiresInSeconds > 0) {
    hardwareConfirmationExpiryTimer = window.setTimeout(() => {
      resetHardwareConfirmation({
        message: "La confirmacion de hardware ha caducado. Previsualiza la orden de nuevo.",
      });
      executionStatus.textContent = "La confirmacion de hardware ha caducado. No se ha enviado ninguna orden.";
    }, Math.max(100, Math.ceil(expiresInSeconds * 1000)));
  }

  const nextStep = Math.min(requiredConfirmations, confirmationCount + 1);
  const expiry = Number.isFinite(expiresInSeconds) && expiresInSeconds > 0
    ? ` Caduca en ${Math.ceil(expiresInSeconds)} s.`
    : "";
  const message = `Confirmacion de hardware: paso ${confirmationCount} de ${requiredConfirmations} registrado; quedan ${remainingConfirmations}. Pulsa Confirmar paso ${nextStep} de ${requiredConfirmations}.${expiry}`;
  hardwareConfirmationStatus.textContent = message;
  hardwareConfirmationConfirmButton.textContent = `Confirmar paso ${nextStep} de ${requiredConfirmations}`;
  hardwareConfirmationPanel.hidden = false;
  executeCandidateButton.disabled = true;
  hideActionGraphConfirm();
  executionStatus.textContent = "La orden no se ha enviado al hardware. Requiere confirmacion manual adicional.";
  commandResult.textContent = `${message}\nOrden retenida: ${commandText}`;
  setRobotResponse("La orden de hardware esta retenida. Revisa el paso indicado y confirma manualmente.");
  return true;
}

function resetHriBlockReason() {
  if (!hriBlockReason || !hriBlockReasonValue) {
    return;
  }
  hriBlockReason.hidden = true;
  hriBlockReasonValue.textContent = "Necesito una aclaracion antes de continuar.";
  delete hriBlockReasonValue.dataset.tone;
}

function renderHriBlockReason(dialogue) {
  if (!hriBlockReason || !hriBlockReasonValue) {
    return;
  }
  if (!dialogue?.blocked) {
    resetHriBlockReason();
    return;
  }
  const reason = String(dialogue.spoken_response || "").trim()
    || "Esta orden no se puede realizar todavia. Elige una alternativa o aclara lo que necesitas.";
  hriBlockReason.hidden = false;
  hriBlockReasonValue.textContent = reason;
  hriBlockReasonValue.dataset.tone = "warn";
  if (humanStateValue) {
    humanStateValue.textContent = "Necesito tu aclaracion para continuar";
    humanStateValue.dataset.tone = "warn";
  }
}

function summarizeSafety(payload) {
  const safety = payload.safety || payload.outcome?.safety || {};
  if (safety.allowed === false) {
    return safety.reason || "Bloqueado por seguridad.";
  }
  if (payload.preview?.requires_confirmation || safety.requires_confirmation) {
    return "Requiere confirmacion humana.";
  }
  if (safety.safety_level) {
    return formatToken(safety.safety_level);
  }
  return "Validacion correcta.";
}

function isGatewayAvailable() {
  return Boolean(currentState?.gateway?.available);
}

function requireGatewayForHri() {
  if (isGatewayAvailable()) {
    return true;
  }
  resetCandidate();
  recordingStatus.textContent = "Gateway de voz parado. Lanza simulacion o modo Go2 seguro primero.";
  commandResult.textContent = "El Centro esta activo, pero la voz aun no esta lista. Pulsa Levantar todo y espera al indicador Gateway activo.";
  setRobotResponse("Primero necesito que lances una simulacion o el modo Go2 seguro para activar el gateway de voz.");
  return false;
}

function dialogueOnlyPreviewPayload(transcription, fallbackTranscript = "") {
  const transcript = String(transcription?.transcript || fallbackTranscript || "").trim();
  return {
    transcription: transcription || {
      backend: "text",
      transcript,
      language: "es",
    },
    command: {},
    safety: { allowed: true },
    preview: { would_execute: false, requires_confirmation: false },
  };
}

function resetHriAlternatives() {
  if (!hriAlternativesPanel || !hriAlternativesSummary || !hriAlternativesList) {
    return;
  }
  hriAlternativesPanel.hidden = true;
  hriAlternativesSummary.textContent = "Sin alternativas.";
  hriAlternativesList.replaceChildren();
}

function optionCommandText(option) {
  if (!option || typeof option !== "object") {
    return "";
  }
  return String(option.command_text || option.command || option.phrase || "").trim();
}

function collectHriAlternatives(dialogue) {
  const alternatives = [];
  const seen = new Set();
  const push = (item) => {
    const command = String(item.command || "").trim();
    const label = String(item.label || command || "").trim();
    const key = command || label;
    if (!key || seen.has(key)) {
      return;
    }
    seen.add(key);
    alternatives.push({
      label: label || command,
      command,
      disabled: Boolean(item.disabled),
      reason: item.reason || "",
      priority: Boolean(item.priority) || isPriorityCommandText(command),
      dialogueOnly: Boolean(item.dialogueOnly) || isDialogueOnlyText(command),
    });
  };

  (dialogue?.next_step_options || []).forEach((option) => {
    const mapped = resolveRuntimeSuggestion(option?.id || "");
    const command = optionCommandText(option) || mapped?.phrase || "";
    const requiresRealConfirmation = Boolean(option.requires_confirmation)
      && actionGraphMode !== "SIMULATION";
    push({
      label: option.label || mapped?.label || command,
      command,
      disabled: option.enabled === false || !command || requiresRealConfirmation,
      reason: option.reason || (
        requiresRealConfirmation
          ? "Esta accion real requiere autorizacion explicita."
          : ""
      ),
    });
  });
  (dialogue?.suggested_replies || []).forEach((reply) => {
    const mapped = resolveRuntimeSuggestion(reply);
    const command = mapped?.phrase || String(reply || "").trim();
    push({ label: mapped?.label || command, command });
  });
  return alternatives.slice(0, 6);
}

function runHriAlternative(option) {
  if (!option?.command || option.disabled || hriBusy) {
    return;
  }
  setTextCommandValue(option.command);
  if (option.priority) {
    executeImmediateText(option.command, `Enviando: ${option.label}...`);
    return;
  }
  if (option.dialogueOnly) {
    previewDialogueOnly(option.command);
    return;
  }
  previewTextCommand(option.command);
}

function renderHriAlternatives(dialogue) {
  if (!hriAlternativesPanel || !hriAlternativesSummary || !hriAlternativesList) {
    return;
  }
  const alternatives = collectHriAlternatives(dialogue);
  if (!alternatives.length) {
    resetHriAlternatives();
    return;
  }
  hriAlternativesPanel.hidden = false;
  hriAlternativesSummary.textContent = dialogue?.blocked
    ? "Usa una de estas opciones para aclarar o desbloquear."
    : "Puedes continuar con una de estas respuestas.";
  hriAlternativesList.replaceChildren();
  alternatives.forEach((option) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = option.priority ? "button secondary small" : "button ghost small";
    button.textContent = option.label;
    button.disabled = option.disabled;
    button.title = option.reason || option.command || option.label;
    button.addEventListener("click", () => runHriAlternative(option));
    hriAlternativesList.appendChild(button);
  });
}

function updateHriPreview(payload, dialogue = null) {
  const transcript = payload.transcription?.transcript || dialogue?.input_text || "Sin transcripcion.";
  const command = payload.command || {};
  transcriptValue.textContent = transcript;
  intentValue.textContent = formatToken(command.action || dialogue?.semantic_frame?.intent_type);
  safetyValue.textContent = dialogue?.safety_lock
    ? `Bloqueo: ${formatToken(dialogue.safety_lock)}`
    : summarizeSafety(payload);
  renderCommandResult(dialogue ? { preview: payload, dialogue } : payload);
  renderSemanticReparseHint(dialogue);
  renderSemanticCandidateSummary(dialogue);
  renderHriAlternatives(dialogue);
  renderHriBlockReason(dialogue);
  if (dialogue?.spoken_response) {
    setRobotResponse(dialogue.spoken_response, { speak: true });
  }
  if (dialogue?.blocked) {
    resetCandidate({
      keepSemanticHint: true,
      keepHriAlternatives: true,
      keepHriBlockReason: true,
    });
    executionStatus.textContent = dialogue.spoken_response || "Orden bloqueada por el grafo HRI.";
    return;
  }
  if (dialogue?.auto_execution?.dispatched) {
    resetCandidate({ keepSemanticHint: true, keepHriAlternatives: true });
    executionStatus.textContent = dialogue.auto_execution.completion_requires_action_state
      ? "Accion iniciada. Esperando el resultado real de la simulacion."
      : "Accion completada. Puedes pedirme la siguiente tarea.";
    return;
  }
  if (dialogue?.execution_ready && dialogue?.candidate_command_text) {
    candidateCommandText = dialogue.candidate_command_text;
    candidateActionName = command.action || dialogue?.semantic_frame?.intent_type || "";
    candidateValue.textContent = candidateCommandText;
    executeCandidateButton.disabled = false;
    const simulationCandidate = actionGraphMode === "SIMULATION";
    executionStatus.textContent = isRuntimeBusy() && !isPriorityCommandText(candidateCommandText)
      ? "Estoy terminando otra accion. Puedes pedir estado, parar o volver a intentarlo al finalizar."
      : simulationCandidate
        ? "No he podido iniciar la accion automaticamente. Vuelve a pedirmela para reintentarlo."
        : "Orden real lista para revisar y autorizar.";
    renderUiLocks(currentState);
    if (humanStateValue) {
      humanStateValue.textContent = simulationCandidate
        ? "Necesito que repitas la accion"
        : "Tu autorizacion esta pendiente";
      humanStateValue.dataset.tone = "warn";
    }
    return;
  }
  resetCandidate({ keepSemanticHint: true, keepHriAlternatives: true });
  if (humanStateValue) {
    humanStateValue.textContent = "Listo para seguir hablando";
    humanStateValue.dataset.tone = "ok";
  }
  executionStatus.textContent = "Respuesta conversacional sin accion ROS pendiente.";
}

function setRobotResponse(text, options = {}) {
  const clean = String(text || "").trim() || "Sin respuesta del robot.";
  lastRobotResponse = clean;
  robotResponse.textContent = clean;
  if (options.speak !== false) {
    speakRobotResponse(clean, Boolean(options.forceSpeech));
  }
}

function stopRobotSpeech() {
  ttsGeneration += 1;
  if (ttsAbortController) {
    ttsAbortController.abort();
    ttsAbortController = null;
  }
  if (currentAudio) {
    currentAudio.pause();
    currentAudio.currentTime = 0;
    currentAudio = null;
  }
  lastPiperSpeechText = "";
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
  robotSpeaking = false;
  updateRecordLabel();
}

function voicePlaybackAllowed() {
  return !voiceSafetyHold
    && !pttRequested
    && mediaRecorder?.state !== "recording"
    && !isRuntimeEmergency();
}

async function speakRobotResponse(text, force = false) {
  const clean = String(text || "").trim();
  if (!clean || (!assistantSpeechCheck.checked && !force) || !voicePlaybackAllowed()) {
    return;
  }
  if (!force && clean === lastPiperSpeechText) {
    return;
  }
  stopRobotSpeech();
  if (!voicePlaybackAllowed()) {
    return;
  }
  const generation = ttsGeneration;
  const controller = new AbortController();
  ttsAbortController = controller;
  if (isGatewayAvailable()) {
    lastPiperSpeechText = clean;
    try {
      const payload = await gatewayJson("/api/tts/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: clean }),
        signal: controller.signal,
      });
      if (
        payload.audio_url
        && generation === ttsGeneration
        && voicePlaybackAllowed()
      ) {
        const audio = new Audio(`${gatewayBase}${payload.audio_url}`);
        currentAudio = audio;
        robotSpeaking = true;
        updateRecordLabel();
        audio.addEventListener("ended", () => {
          if (currentAudio !== audio) {
            return;
          }
          currentAudio = null;
          if (lastPiperSpeechText === clean) {
            lastPiperSpeechText = "";
          }
          robotSpeaking = false;
          updateRecordLabel();
        }, { once: true });
        audio.addEventListener("error", () => {
          if (currentAudio !== audio) {
            return;
          }
          currentAudio = null;
          if (lastPiperSpeechText === clean) {
            lastPiperSpeechText = "";
          }
          robotSpeaking = false;
          updateRecordLabel();
        }, { once: true });
        if (!voicePlaybackAllowed() || generation !== ttsGeneration) {
          stopRobotSpeech();
          return;
        }
        await audio.play();
        return;
      }
    } catch (error) {
      /* Piper no disponible: se mantiene el texto visible (politica Piper-only,
         sin fallback de TTS de navegador). */
      if (error?.name === "AbortError") {
        return;
      }
      if (lastPiperSpeechText === clean) {
        lastPiperSpeechText = "";
      }
      robotSpeaking = false;
      updateRecordLabel();
    } finally {
      if (ttsAbortController === controller) {
        ttsAbortController = null;
      }
    }
    if (lastPiperSpeechText === clean) {
      lastPiperSpeechText = "";
    }
  }
  if (ttsAbortController === controller) {
    ttsAbortController = null;
  }
  robotResponse.title = "Piper no ha devuelto audio; respuesta solo en texto.";
}

async function previewDialogue(text) {
  return gatewayJson("/api/dialogue-turn", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      text,
      session_id: dialogueSessionId,
      source: "control_center",
    }),
  });
}

async function previewDialogueOnly(text) {
  const clean = text.trim();
  if (!clean || hriBusy) {
    return;
  }
  if (maybeHandleShortReply(clean)) {
    return;
  }
  if (!requireGatewayForHri()) {
    return;
  }
  setHriBusy(true);
  resetCandidate();
  recordingStatus.textContent = "Consultando dialogo HRI...";
  executionStatus.textContent = "Procesando pregunta sin accion ROS directa.";
  try {
    const dialogue = await previewDialogue(clean);
    updateHriPreview(dialogueOnlyPreviewPayload(null, clean), dialogue);
    recordingStatus.textContent = dialogue.auto_execution?.dispatched
      ? "Orden entendida y enviada al simulador."
      : dialogue.execution_ready
        ? "Orden entendida y preparada."
        : "Respuesta de dialogo recibida.";
  } catch (error) {
    resetCandidate();
    recordingStatus.textContent = `Error: ${error.message}`;
    commandResult.textContent = `Gateway de voz no disponible o rechazo el dialogo: ${error.message}`;
    setRobotResponse("No he podido completar el dialogo. Revisa que el gateway de voz este activo.");
  } finally {
    setHriBusy(false);
  }
}

async function previewTextCommand(text) {
  const clean = text.trim();
  if (!clean || hriBusy) {
    return;
  }
  if (maybeHandleShortReply(clean)) {
    return;
  }
  if (isDialogueOnlyText(clean)) {
    await previewDialogueOnly(clean);
    return;
  }
  if (clean === lastHriPreviewText && Date.now() - lastHriPreviewAt < 2500) {
    recordingStatus.textContent = "Ya estoy procesando esa misma orden.";
    return;
  }
  lastHriPreviewText = clean;
  lastHriPreviewAt = Date.now();
  if (!requireGatewayForHri()) {
    return;
  }
  setHriBusy(true);
  resetCandidate();
  recordingStatus.textContent = "Interpretando texto...";
  executionStatus.textContent = actionGraphMode === "SIMULATION"
    ? "Entendiendo y enviando la orden al simulador."
    : "Revisando la orden antes de autorizar hardware.";
  try {
    const payload = await gatewayJson("/api/preview-command", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: clean, source: "control_center_preview" }),
    });
    const dialogue = await previewDialogue(clean).catch((error) => ({
      error: error.message,
      spoken_response: `No puedo completar el dialogo ahora: ${error.message}`,
      blocked: true,
    }));
    updateHriPreview(payload, dialogue);
    recordingStatus.textContent = dialogue.auto_execution?.dispatched
      ? "Orden entendida y enviada al simulador."
      : "Orden entendida y preparada.";
  } catch (error) {
    resetCandidate();
    recordingStatus.textContent = `Error: ${error.message}`;
    commandResult.textContent = `Gateway de voz no disponible o rechazo la orden: ${error.message}`;
    setRobotResponse("No he podido procesar la orden. Revisa que el gateway de voz este activo.");
  } finally {
    setHriBusy(false);
  }
}

async function previewAudio(blob) {
  if (hriBusy) {
    return;
  }
  if (!requireGatewayForHri()) {
    return;
  }
  const formData = new FormData();
  const extension = extensionForMimeType(blob.type || "audio/webm");
  formData.append("audio", blob, `control-center-command.${extension}`);
  setHriBusy(true);
  resetCandidate();
  recordingStatus.textContent = `Transcribiendo audio (${Math.round(blob.size / 1024)} KB)...`;
  try {
    const payload = await api(audioPreviewPath, {
      method: "POST",
      headers: { Accept: "application/json" },
      body: formData,
    });
    const transcript = payload.transcription?.transcript || "";
    if (transcript) {
      const reply = normalizeHriText(transcript);
      const isShort = /^(si|vale|dale|ok|okey|confirmo|confirmar|adelante|hazlo|no|cancela|cancelar|dejalo|olvidalo|nada)$/.test(reply)
        || /(^|\s)(repite|repitelo|otra vez|de nuevo)($|\s)/.test(reply);
      if (isShort && maybeHandleShortReply(transcript)) {
        setHriBusy(false);
        return;
      }
      if (isDialogueOnlyText(transcript)) {
        const dialogue = await previewDialogue(transcript).catch((error) => ({
          error: error.message,
          spoken_response: `He transcrito el audio, pero no puedo completar el dialogo: ${error.message}`,
          blocked: true,
        }));
        updateHriPreview(
          dialogueOnlyPreviewPayload(payload.transcription, transcript),
          dialogue,
        );
        recordingStatus.textContent = dialogue.auto_execution?.dispatched
          ? "Orden entendida y enviada al simulador."
          : dialogue.execution_ready
            ? "Orden entendida y preparada."
            : "Respuesta de dialogo recibida.";
        return;
      }
    }
    const dialogue = transcript
      ? await previewDialogue(transcript).catch((error) => ({
        error: error.message,
        spoken_response: `He transcrito el audio, pero no puedo completar el dialogo: ${error.message}`,
        blocked: true,
      }))
      : null;
    updateHriPreview(payload, dialogue);
    recordingStatus.textContent = dialogue?.auto_execution?.dispatched
      ? "Audio entendido y orden enviada al simulador."
      : "Audio interpretado.";
  } catch (error) {
    resetCandidate();
    const detail = /failed to fetch/i.test(String(error.message || ""))
      ? "El Centro de Control ha perdido la conexion local. Pulsa Reintentar y comprueba que siga abierto."
      : error.message;
    recordingStatus.textContent = `Audio no disponible: ${detail}`;
    commandResult.textContent = `No se pudo procesar el audio: ${detail}`;
    setRobotResponse("La voz no esta lista todavia. Puedes esperar al indicador Gateway activo o escribir la orden.");
  } finally {
    setHriBusy(false);
  }
}

async function executeCandidate() {
  if (!candidateCommandText || hriBusy) {
    return;
  }
  if (!requireGatewayForHri()) {
    return;
  }
  const actionState = runtimeStateFromControlState(currentState);
  const candidatePriority = isPriorityCommandText(candidateCommandText) || isPriorityAction(candidateActionName);
  if ((isRuntimeBusy(actionState) || isRuntimeEmergency(actionState)) && !candidatePriority) {
    executionStatus.textContent = "No envio una orden normal mientras hay una accion ROS en curso.";
    setRobotResponse(
      "Estoy ejecutando una accion. Puedes pedirme estado, parar o interrumpir; para otra tarea espera a que termine.",
    );
    renderUiLocks(currentState);
    return;
  }
  setHriBusy(true);
  executionStatus.textContent = "Ejecutando candidato confirmado...";
  try {
    const executingAction = candidateActionName;
    const hardwareConfirmation = activeHardwareConfirmation();
    lastExecutedHriText = candidateCommandText;
    const payload = await gatewayJson("/api/dialogue-execute", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(hardwareConfirmation?.browserRequestToken
          ? { "X-TFG-Hardware-Token": hardwareConfirmation.browserRequestToken }
          : {}),
      },
      body: JSON.stringify({
        session_id: dialogueSessionId,
        expected_command_text: candidateCommandText,
        explicit_confirm: true,
        source: "control_center_confirmed",
        ...(hardwareConfirmation
          ? {
            hardware_challenge_id: hardwareConfirmation.challengeId,
            hardware_confirm: true,
          }
          : {}),
      }),
    });
    if (renderHardwareConfirmation(hardwareConfirmationFromPayload(payload), candidateCommandText)) {
      return;
    }
    resetHardwareConfirmation();
    renderCommandResult(payload);
    const outcome = payload.execution?.outcome || {};
    const runtimeFeedback = payload.runtime_feedback || {};
    const executed = Boolean(outcome.executed);
    const waitsForRuntime = Boolean(runtimeFeedback.long_running) || (executed && isLongRunningAction(executingAction));
    executionStatus.textContent = outcome.executed
      ? waitsForRuntime
        ? "Orden enviada. Esperando estado real de ROS..."
        : "Ejecutado. Mira Gazebo/RViz2 para ver el resultado."
      : outcome.message || "No ejecutado.";
    const dialogueState = payload.dialogue_state || {};
    setRobotResponse(
      waitsForRuntime
        ? runtimeFeedback.initial_spoken_response || "Orden enviada, estoy ejecutandola."
        : dialogueState.spoken_response || "Accion procesada. Estoy listo para la siguiente orden.",
      { speak: executed },
    );
    resetCandidate();
    await refreshState();
  } catch (error) {
    executionStatus.textContent = `Error ejecucion: ${error.message}`;
    commandResult.textContent = `ERROR: ${error.message}`;
    setRobotResponse("No he ejecutado la accion porque el runtime no ha confirmado seguridad.");
  } finally {
    setHriBusy(false);
  }
}

async function executeImmediateText(text, label) {
  if (!requireGatewayForHri()) {
    return;
  }
  if (isPriorityCommandText(text)) {
    resetHardwareConfirmation();
  }
  setHriBusy(true);
  executionStatus.textContent = label || "Ejecutando orden prioritaria...";
  try {
    const payload = await gatewayJson("/api/text-command", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        auto_confirm: true,
        source: "control_center_priority",
      }),
    });
    if (!isPriorityCommandText(text) && renderHardwareConfirmation(hardwareConfirmationFromPayload(payload), text)) {
      return;
    }
    renderCommandResult(payload);
    updateHriPreview({
      transcription: payload.transcription,
      command: payload.command,
      outcome: payload.outcome,
    });
    executionStatus.textContent = payload.outcome?.executed ? "Orden prioritaria enviada." : payload.outcome?.message || "Orden prioritaria procesada.";
    const immediateResponse = payload.dialogue_state?.spoken_response
      || payload.spoken_response
      || payload.outcome?.message
      || (payload.outcome?.executed
        ? "He atendido la orden prioritaria y ya puedes seguir hablando conmigo."
        : "No he podido completar la orden. Dime que quieres hacer ahora.");
    setRobotResponse(immediateResponse);
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
    executionStatus.textContent = `Error prioridad: ${error.message}`;
    setRobotResponse("No he podido completar esa orden. El robot permanece detenido y puedes volver a intentarlo.");
  } finally {
    setHriBusy(false);
  }
}

function storedMicrophoneId() {
  try {
    return window.localStorage.getItem(microphoneStorageKey) || "";
  } catch {
    return "";
  }
}

function persistMicrophoneId(deviceId) {
  try {
    if (deviceId) {
      window.localStorage.setItem(microphoneStorageKey, deviceId);
    } else {
      window.localStorage.removeItem(microphoneStorageKey);
    }
  } catch {
    // La seleccion sigue funcionando durante esta sesion aunque storage falle.
  }
}

async function refreshMicrophoneDevices() {
  if (!microphoneSelect || !microphoneStatus) {
    return;
  }
  if (!navigator.mediaDevices?.enumerateDevices) {
    microphoneSelect.disabled = true;
    microphoneStatus.textContent = "El navegador no permite enumerar microfonos.";
    return;
  }
  try {
    const devices = (await navigator.mediaDevices.enumerateDevices())
      .filter((device) => device.kind === "audioinput");
    const preferred = microphoneSelect.value || storedMicrophoneId();
    microphoneSelect.replaceChildren();
    const defaultOption = document.createElement("option");
    defaultOption.value = "";
    defaultOption.textContent = "Predeterminado del sistema";
    microphoneSelect.appendChild(defaultOption);
    devices.forEach((device, index) => {
      const option = document.createElement("option");
      option.value = device.deviceId;
      option.textContent = device.label || `Microfono ${index + 1}`;
      microphoneSelect.appendChild(option);
    });
    const preferredExists = devices.some((device) => device.deviceId === preferred);
    microphoneSelect.value = preferredExists ? preferred : "";
    if (!preferredExists && preferred) {
      persistMicrophoneId("");
    }
    microphoneSelect.disabled = devices.length === 0;
    microphoneStatus.textContent = devices.length
      ? `${devices.length} entrada${devices.length === 1 ? "" : "s"} disponible${devices.length === 1 ? "" : "s"}. Seleccion persistente.`
      : "No se ha detectado ninguna entrada de audio.";
  } catch (error) {
    microphoneStatus.textContent = `No se pudieron enumerar microfonos: ${error.message}`;
  }
}

function stopStreamTracks(stream) {
  stream?.getTracks().forEach((track) => track.stop());
}

function stopRecorderTracks(recorder) {
  stopStreamTracks(recorder?.stream);
}

function releaseRecorder({ recorder = mediaRecorder, discard = true } = {}) {
  if (!recorder) {
    return;
  }
  discardRecordedAudio = discard;
  if (recorder.state === "recording") {
    if (mediaRecorder === recorder) {
      mediaRecorder = null;
    }
    recorder.stop();
    return;
  }
  stopRecorderTracks(recorder);
  if (mediaRecorder === recorder) {
    mediaRecorder = null;
  }
}

function isPushToTalkRequestActive(requestToken) {
  return pttRequested && !voiceSafetyHold && requestToken === pttRequestToken;
}

async function ensureRecorder(requestToken) {
  if (mediaRecorder) {
    return mediaRecorder;
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error("El navegador no permite capturar microfono.");
  }
  const deviceId = microphoneSelect?.value || storedMicrophoneId();
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });
  if (!isPushToTalkRequestActive(requestToken)) {
    stopStreamTracks(stream);
    return null;
  }
  const mimeType = selectRecorderMimeType();
  const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
  mediaRecorder = recorder;
  recorder.addEventListener("dataavailable", (event) => {
    if (event.data.size > 0) {
      audioChunks.push(event.data);
    }
  });
  recorder.addEventListener("stop", async () => {
    const type = recorder.mimeType || audioChunks[0]?.type || "audio/webm";
    const blob = new Blob(audioChunks, { type });
    const discard = discardRecordedAudio || voiceSafetyHold;
    audioChunks = [];
    discardRecordedAudio = false;
    recordButton.classList.remove("is-recording");
    updateRecordLabel();
    if (mediaRecorder !== recorder) {
      stopRecorderTracks(recorder);
    }
    if (discard || blob.size === 0) {
      recordingStatus.textContent = discard
        ? "Grabacion cancelada; no se ha enviado audio."
        : "No se ha capturado audio.";
      return;
    }
    recordingStatus.textContent = "Audio capturado. Interpretando...";
    await previewAudio(blob);
  });
  void refreshMicrophoneDevices();
  return recorder;
}

async function startRecording(requestToken) {
  if (hriBusy || voiceSafetyHold || isRuntimeEmergency()) {
    pttRequested = false;
    updateRecordLabel();
    return;
  }
  stopRobotSpeech();
  try {
    const recorder = await ensureRecorder(requestToken);
    if (!recorder || !isPushToTalkRequestActive(requestToken)) {
      if (recorder) {
        releaseRecorder({ recorder, discard: true });
      }
      if (requestToken === pttRequestToken && !pttRequested) {
        recordingStatus.textContent = "Grabacion cancelada; no se ha enviado audio.";
      }
      updateRecordLabel();
      return;
    }
    if (recorder.state === "inactive") {
      audioChunks = [];
      discardRecordedAudio = false;
      recorder.start();
      recordButton.classList.add("is-recording");
      recordingStatus.textContent = "Grabando... suelta para enviar.";
      updateRecordLabel();
    }
  } catch (error) {
    pttRequested = false;
    updateRecordLabel();
    recordingStatus.textContent = `No se pudo acceder al microfono: ${error.message}`;
    setRobotResponse("No puedo abrir el microfono. Puedes escribir la orden manualmente.");
  }
}

function stopRecording({ discard = false } = {}) {
  discardRecordedAudio = discard;
  if (mediaRecorder?.state === "recording") {
    mediaRecorder.stop();
  } else if (!discard) {
    recordingStatus.textContent = "No se ha capturado audio.";
  }
  updateRecordLabel();
}

function cancelVoiceActivity() {
  pttRequested = false;
  pttPointerId = null;
  stopRobotSpeech();
  stopRecording({ discard: true });
}

async function exportEvidence() {
  if (exportEvidenceButton.disabled) {
    return;
  }
  setClientBusy(true, "Generando paquete de evidencia...");
  try {
    const selectedTests = Array.from(document.querySelectorAll(".evidence-test:checked")).map((input) => input.value);
    const result = await api("/api/control/evidence/export", {
      method: "POST",
      body: JSON.stringify({
        tests: selectedTests,
        include_diagnostics: true,
      }),
    });
    renderCommandResult(result);
    await refreshState();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
  } finally {
    setClientBusy(false);
  }
}

function addEvent(event) {
  lastSupervisorEvent = event;
  const item = document.createElement("li");
  const time = document.createElement("time");
  time.textContent = (event.time || "").slice(11, 19);
  const body = document.createElement("span");
  body.textContent = `[${event.level}] ${event.message}`;
  item.append(time, body);
  eventList.prepend(item);
  while (eventList.children.length > 12) {
    eventList.lastElementChild.remove();
  }
  const compactItem = item.cloneNode(true);
  runtimeEventList.prepend(compactItem);
  while (runtimeEventList.children.length > 6) {
    runtimeEventList.lastElementChild.remove();
  }
  lastUpdate.textContent = event.message;
}

function connectEvents() {
  const source = new EventSource("/api/control/events");
  source.onmessage = (message) => {
    try {
      setConnectionStatus(true);
      addEvent(JSON.parse(message.data));
    } catch {
      /* ignore malformed event */
    }
  };
  source.onerror = () => {
    if (centerOnline) {
      connectionBanner.hidden = false;
      connectionBannerText.textContent = "Canal de eventos reconectando. Si los botones no responden, pulsa Reintentar.";
    }
  };
}

function addRuntimeActionEvent(state) {
  const item = document.createElement("li");
  const time = document.createElement("time");
  time.textContent = String(state.updated_at || "").slice(11, 19) || "--:--:--";
  const body = document.createElement("span");
  body.textContent = `[${formatToken(state.phase)}] ${state.message || state.action || "Estado HRI actualizado"}`;
  item.append(time, body);
  runtimeEventList.prepend(item);
  while (runtimeEventList.children.length > 6) {
    runtimeEventList.lastElementChild.remove();
  }
}

function gatewayRuntimeAvailable() {
  return Boolean(currentState?.gateway?.available);
}

function disconnectRuntimeEvents() {
  if (runtimeEventSource) {
    runtimeEventSource.close();
    runtimeEventSource = null;
  }
}

function connectRuntimeEvents() {
  if (!gatewayRuntimeAvailable()) {
    disconnectRuntimeEvents();
    return;
  }
  if (runtimeEventSource) {
    return;
  }
  runtimeEventSource = new EventSource(`${gatewayBase}/api/runtime/events`);
  runtimeEventSource.onmessage = (message) => {
    try {
      const payload = JSON.parse(message.data);
      if (payload.state) {
        renderRuntimeAction(payload.state, { fromEvent: true });
        addRuntimeActionEvent(payload.state);
        refreshHriQueue();
        refreshPerceptionEnvironment();
        refreshOperationalGuide();
        if (
          String(payload.state.phase || "") === "completed"
          && String(payload.state.action || "") === "explore_environment"
        ) {
          refreshActionGraph();
        }
      }
    } catch {
      /* ignore malformed runtime event */
    }
  };
  runtimeEventSource.onerror = () => {
    runtimeActionState = runtimeActionState || {};
    disconnectRuntimeEvents();
  };
}

document.querySelectorAll(".mode-card").forEach((button) => {
  button.addEventListener("click", () => showView(button.dataset.view));
});

document.querySelectorAll("[data-tool]").forEach((button) => {
  button.addEventListener("click", () => openTool(button.dataset.tool));
});

// ===== Brujula de Mision: grafo de acciones guiado =====
// Topologia y permisos vienen del backend (/api/control/action-context, fuente de
// verdad). El frontend solo navega (breadcrumb/regresiones), anota disponibilidad
// dual-mode y refleja el estado real del robot. No duplica el catalogo estatico.
const actionGraphEls = {
  section: document.getElementById("action-graph"),
  mode: document.getElementById("action-graph-mode"),
  trail: document.getElementById("action-graph-trail"),
  orb: document.getElementById("action-graph-orb"),
  hereLabel: document.getElementById("action-graph-here-label"),
  hint: document.getElementById("action-graph-hint"),
  options: document.getElementById("action-graph-options"),
  blocked: document.getElementById("action-graph-blocked"),
  blockedCount: document.getElementById("action-graph-blocked-count"),
  blockedOptions: document.getElementById("action-graph-blocked-options"),
  safety: document.getElementById("action-graph-safety"),
  catalog: document.getElementById("action-graph-catalog"),
  live: document.getElementById("action-graph-live"),
  scenario: document.getElementById("action-graph-scenario"),
  confirm: document.getElementById("action-graph-confirm"),
  confirmText: document.getElementById("action-graph-confirm-text"),
  execute: document.getElementById("action-graph-execute"),
  cancel: document.getElementById("action-graph-cancel"),
};
let actionGraphCtx = null;
let actionGraphTrail = ["inicio"];
// La vista inicial es la simulacion. El contexto vivo sustituye este valor al
// activar un perfil real y conserva sus confirmaciones explicitas.
let actionGraphMode = "SIMULATION";
let actionGraphScenario = null;
let actionGraphConsolidateKey = "";
let actionGraphRestored = false;
const ACTION_GRAPH_TRAIL_KEY = "tfg-action-trail";

function actionGraphSaveTrail() {
  try {
    sessionStorage.setItem(ACTION_GRAPH_TRAIL_KEY, JSON.stringify(actionGraphTrail));
  } catch (error) {
    /* sessionStorage no disponible: la guia sigue funcionando sin persistencia. */
  }
}

function actionGraphLoadTrail() {
  try {
    const raw = sessionStorage.getItem(ACTION_GRAPH_TRAIL_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((id) => typeof id === "string") : [];
  } catch (error) {
    return [];
  }
}

// Iconos SVG por kind: descriptores [tag, attrs] que se construyen con
// createElementNS (sin innerHTML). Trazo que hereda el color del kind via
// currentColor; mas consistentes entre sistemas que los glifos unicode.
const SVG_NS = "http://www.w3.org/2000/svg";
const ACTION_KIND_ICONS = {
  branch: [["path", { d: "M9 6l6 6-6 6" }]],
  nav: [
    ["circle", { cx: 12, cy: 12, r: 3 }],
    ["path", { d: "M12 2v3M12 19v3M2 12h3M19 12h3" }],
  ],
  move: [["path", { d: "M12 19V5M6 11l6-6 6 6" }]],
  arm: [["path", { d: "M12 3l8 4.5v9L12 21l-8-4.5v-9z" }]],
  perception: [
    ["path", { d: "M3 8h3l2-2h8l2 2h3v11H3z" }],
    ["circle", { cx: 12, cy: 13, r: 3.2 }],
  ],
  task: [["path", { d: "M12 3l8 3v5c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z" }]],
  query: [
    ["circle", { cx: 12, cy: 12, r: 9 }],
    ["path", { d: "M12 11v5M12 8h.01" }],
  ],
  stop: [["rect", { x: 5, y: 5, width: 14, height: 14, rx: 2 }]],
};

function actionKindIcon(kind) {
  const svg = document.createElementNS(SVG_NS, "svg");
  Object.entries({
    viewBox: "0 0 24 24",
    width: "18",
    height: "18",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "2",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
  }).forEach(([attr, value]) => svg.setAttribute(attr, value));
  (ACTION_KIND_ICONS[kind] || ACTION_KIND_ICONS.query).forEach(([tag, attrs]) => {
    const el = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs).forEach(([attr, value]) => el.setAttribute(attr, String(value)));
    svg.appendChild(el);
  });
  return svg;
}
const ACTION_MODE_LABELS = {
  IDLE: "En espera",
  SIMULATION: "Simulacion",
  HARDWARE_SAFE_LAB: "Go2 seguro",
  HARDWARE_MICRO_LAB: "Go2 micro",
  HARDWARE_MAPPED_LAB: "Go2 con mapa",
  HARDWARE_FULL_LAB: "Go2 completo",
};
const ACTION_SCENARIO_LABELS = {
  lab_basic: "Basico",
  lab_semantic: "Semantico",
  lab_obstacles: "Obstaculos",
  lab_interaction: "Interaccion",
  lab_discovery: "Descubrimiento",
  lab_office: "Oficina",
  lab_stress: "Stress",
};

function actionGraphCurrentId() {
  return actionGraphTrail[actionGraphTrail.length - 1];
}

function actionGraphNode(id) {
  return actionGraphCtx?.graph?.nodes?.[id] || null;
}

async function refreshActionGraph() {
  if (!actionGraphEls.section) {
    return;
  }
  try {
    const ctx = await api("/api/control/action-context");
    actionGraphCtx = ctx;
    actionGraphMode = ctx.target_mode;
    actionGraphScenario = ctx.scenario || null;
    if (!actionGraphRestored) {
      actionGraphRestored = true;
      const saved = actionGraphLoadTrail();
      if (saved.length && saved.every((id) => actionGraphNode(id))) {
        actionGraphTrail = saved;
      }
    }
    if (!actionGraphNode(actionGraphCurrentId())) {
      actionGraphTrail = [ctx.graph.start];
    }
    renderActionGraph();
  } catch (error) {
    if (actionGraphEls.hint) {
      actionGraphEls.hint.textContent = "No se pudo cargar la guia de acciones.";
    }
  }
}

function actionGraphGoTo(id) {
  if (!actionGraphNode(id)) {
    return;
  }
  const existing = actionGraphTrail.indexOf(id);
  if (existing >= 0) {
    actionGraphTrail = actionGraphTrail.slice(0, existing + 1);
  } else {
    actionGraphTrail.push(id);
  }
  renderActionGraph(true);
}

function actionGraphJumpTo(id) {
  // Reconstruye el camino desde el inicio via parents (saltos del estado real).
  const nodes = actionGraphCtx?.graph?.nodes || {};
  if (!nodes[id]) {
    return;
  }
  const path = [];
  const guard = new Set();
  let cursor = id;
  while (cursor && !guard.has(cursor)) {
    guard.add(cursor);
    path.unshift(cursor);
    cursor = nodes[cursor].parent;
  }
  actionGraphTrail = path.length ? path : [actionGraphCtx.graph.start];
  renderActionGraph(true);
}

// Clases de accion sin movimiento del robot: se ejecutan directas (estado/parar/foto).
const ACTION_GRAPH_INSTANT_KINDS = new Set(["query", "stop", "perception"]);

function hideActionGraphConfirm() {
  if (!actionGraphEls.confirm) {
    return;
  }
  actionGraphEls.confirm.hidden = true;
  actionGraphEls.options
    ?.querySelectorAll(".mc-card.is-armed")
    .forEach((card) => card.classList.remove("is-armed"));
}

function showActionGraphConfirm(option, card) {
  if (!actionGraphEls.confirm) {
    return;
  }
  hideActionGraphConfirm();
  if (card) {
    card.classList.add("is-armed");
  }
  const note = option.requires_confirm
    ? " Requiere autorizacion explicita antes de usar hardware."
    : " Revisa y autoriza la orden real antes de enviarla.";
  actionGraphEls.confirmText.textContent = `Lista: ${option.label}.${note}`;
  actionGraphEls.confirm.hidden = false;
}

// El grafo usa el pipeline normal: la simulacion despacha automaticamente sus
// acciones seguras y los perfiles reales conservan autorizacion explicita.
function actionGraphRun(option, card) {
  if (!option.allowed) {
    return;
  }
  setTextCommandValue(option.command);
  if (ACTION_GRAPH_INSTANT_KINDS.has(option.kind)) {
    hideActionGraphConfirm();
    executeImmediateText(option.command, `Enviando: ${option.label}...`);
    return;
  }
  previewTextCommand(option.command);
  if (actionGraphMode !== "SIMULATION") {
    showActionGraphConfirm(option, card);
  }
}

function actionGraphActionDisabled(option) {
  if (!option.allowed) {
    return true;
  }
  return isRuntimeBusy() && !isPriorityCommandText(option.command);
}

function buildActionCard(option) {
  const card = document.createElement("button");
  card.type = "button";
  card.className = "mc-card";
  const isBranch = option.type === "branch";
  card.dataset.kind = isBranch ? "branch" : option.kind;
  if (option.recommended) {
    card.classList.add("is-recommended");
  }
  const glyph = document.createElement("span");
  glyph.className = "mc-card-glyph";
  glyph.setAttribute("aria-hidden", "true");
  glyph.appendChild(actionKindIcon(card.dataset.kind));
  const body = document.createElement("span");
  body.className = "mc-card-body";
  const label = document.createElement("strong");
  label.textContent = option.label || option.command;
  body.appendChild(label);
  if (isBranch) {
    const sub = document.createElement("span");
    sub.className = "mc-card-sub";
    sub.textContent =
      option.count && option.count <= 9
        ? `${option.count} acciones`
        : "Abrir opciones";
    body.appendChild(sub);
    if (!option.allowed) {
      card.classList.add("is-dim");
    }
    card.addEventListener("click", () => actionGraphGoTo(option.to));
  } else {
    if (option.requires_confirm) {
      const badge = document.createElement("span");
      badge.className = "mc-card-badge";
      badge.textContent = actionGraphMode === "SIMULATION" ? "directa" : "confirmar";
      body.appendChild(badge);
    }
    if (!option.allowed) {
      card.classList.add("is-blocked");
      card.title = option.reason || "No disponible en este modo.";
      const sub = document.createElement("span");
      sub.className = "mc-card-sub";
      sub.textContent = option.reason || "No disponible";
      body.appendChild(sub);
    }
    card.disabled = actionGraphActionDisabled(option);
    if (option.allowed) {
      card.addEventListener("click", () => actionGraphRun(option, card));
    }
  }
  card.append(glyph, body);
  return card;
}

function renderActionGraphTrail() {
  actionGraphEls.trail.replaceChildren();
  actionGraphTrail.forEach((id, index) => {
    const node = actionGraphNode(id);
    if (!node) {
      return;
    }
    if (index > 0) {
      const sep = document.createElement("span");
      sep.className = "mc-trail-sep";
      sep.textContent = "/";
      actionGraphEls.trail.appendChild(sep);
    }
    const crumb = document.createElement("button");
    crumb.type = "button";
    crumb.className = "mc-crumb";
    crumb.textContent = node.label;
    if (index === actionGraphTrail.length - 1) {
      crumb.classList.add("is-active");
    }
    crumb.addEventListener("click", () => {
      actionGraphTrail = actionGraphTrail.slice(0, index + 1);
      renderActionGraph(true);
    });
    actionGraphEls.trail.appendChild(crumb);
  });
}

function renderActionGraphCatalog() {
  if (!actionGraphEls.catalog || !actionGraphCtx?.groups) {
    return;
  }
  actionGraphEls.catalog.replaceChildren();
  actionGraphCtx.groups.forEach((group) => {
    const wrap = document.createElement("div");
    wrap.className = "mc-cat-group";
    const title = document.createElement("h4");
    title.textContent = group.title;
    wrap.appendChild(title);
    const grid = document.createElement("div");
    grid.className = "mc-cat-grid";
    group.actions.forEach((action) => {
      grid.appendChild(buildActionCard({ ...action, type: "action", next_node: null }));
    });
    wrap.appendChild(grid);
    actionGraphEls.catalog.appendChild(wrap);
  });
}

function renderActionGraph(animate = false) {
  if (!actionGraphCtx || !actionGraphEls.section) {
    return;
  }
  const node =
    actionGraphNode(actionGraphCurrentId()) ||
    actionGraphNode(actionGraphCtx.graph.start);
  if (!node) {
    return;
  }
  const mode = actionGraphMode || "IDLE";
  actionGraphEls.mode.textContent = ACTION_MODE_LABELS[mode] || formatToken(mode);
  actionGraphEls.mode.dataset.tone =
    mode === "SIMULATION" ? "ok" : mode === "IDLE" ? "" : "warn";
  if (actionGraphEls.scenario) {
    const scenario = actionGraphScenario;
    const label = ACTION_SCENARIO_LABELS[scenario] || scenario;
    actionGraphEls.scenario.textContent = label ? `Mapa: ${label}` : "Mapa";
    actionGraphEls.scenario.hidden = !label;
  }
  actionGraphEls.hereLabel.textContent = node.label;
  actionGraphEls.hint.textContent = node.hint;
  renderActionGraphTrail();

  actionGraphEls.options.replaceChildren();
  actionGraphEls.blockedOptions.replaceChildren();
  const visible = [];
  const blocked = [];
  node.options.forEach((option) => {
    if (option.type === "action" && !option.allowed) {
      blocked.push(option);
    } else {
      visible.push(option);
    }
  });
  visible.sort(
    (a, b) => Number(Boolean(b.recommended)) - Number(Boolean(a.recommended))
  );
  visible.forEach((option, index) => {
    const card = buildActionCard(option);
    if (animate) {
      card.classList.add("is-entering");
      card.style.setProperty("--mc-delay", `${index * 30}ms`);
    }
    actionGraphEls.options.appendChild(card);
  });
  blocked.forEach((option) => {
    actionGraphEls.blockedOptions.appendChild(buildActionCard(option));
  });
  actionGraphEls.blocked.hidden = blocked.length === 0;
  actionGraphEls.blockedCount.textContent = String(blocked.length);

  actionGraphEls.safety.replaceChildren();
  (actionGraphCtx.graph.safety || []).forEach((option) => {
    actionGraphEls.safety.appendChild(buildActionCard({ ...option, type: "action" }));
  });
  renderActionGraphCatalog();
  actionGraphSaveTrail();

  if (animate) {
    // Solo en navegacion del usuario: anuncia el contexto y enfoca la 1a opcion.
    if (actionGraphEls.live) {
      actionGraphEls.live.textContent = `Ahora en ${node.label}. ${node.hint}`;
    }
    const first = actionGraphEls.options.querySelector(".mc-card");
    if (first) {
      first.focus({ preventScroll: true });
    }
  }
}

function syncActionGraph(normalized) {
  if (!actionGraphCtx || !actionGraphEls.orb) {
    return;
  }
  const phase = String(normalized?.phase || "idle");
  const busy = busyRuntimePhases.has(phase);
  const emergency = phase === "emergency_stopped";
  actionGraphEls.orb.classList.toggle("is-busy", busy);
  actionGraphEls.orb.classList.toggle("is-emergency", emergency);
  const emergencyNode = actionGraphCtx.graph.emergency_node;
  if (emergency && emergencyNode && actionGraphCurrentId() !== emergencyNode) {
    actionGraphJumpTo(emergencyNode);
  }
  if (busy && normalized.action && normalized.action !== "none") {
    const goal = normalized.goal_label ? ` -> ${normalized.goal_label}` : "";
    actionGraphEls.hint.textContent = `En ejecucion: ${formatToken(normalized.action)}${goal}`;
  }
  // Avance guiado por estado REAL: al completar una accion, el grafo abre su
  // contexto de continuacion (vale para ordenes por voz y por la UI). Consolida
  // hacia delante y solo una vez por accion.
  if (phase === "completed") {
    const continuations = actionGraphCtx.graph.continuations || {};
    const nextNode = continuations[String(normalized.action || "").toLowerCase()];
    const key = `${normalized.action_id || normalized.action || ""}:completed`;
    if (nextNode && actionGraphNode(nextNode) && key !== actionGraphConsolidateKey) {
      actionGraphConsolidateKey = key;
      if (actionGraphCurrentId() !== nextNode) {
        actionGraphJumpTo(nextNode);
      }
    }
  }
}

document.querySelectorAll("[data-command]").forEach((button) => {
  button.addEventListener("click", () => {
    const command = String(button.dataset.command || "").trim();
    const defaultMode = isDialogueOnlyText(command) ? "dialogue" : "preview";
    const mode = String(button.dataset.mode || defaultMode);
    if (!command) {
      return;
    }
    setTextCommandValue(command);
    if (mode === "dialogue") {
      previewDialogueOnly(command);
      return;
    }
    if (mode === "priority" || isPriorityCommandText(command)) {
      executeImmediateText(command, `Enviando: ${button.textContent || command}...`);
      return;
    }
    previewTextCommand(command);
  });
});

textCommand?.addEventListener("input", () => {
  renderTextCommandHint();
  if (pendingHardwareConfirmation && textCommand.value.trim() !== pendingHardwareConfirmation.commandText) {
    resetHardwareConfirmation();
  }
});

textCommandForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = textCommand.value.trim();
  if (text) {
    previewTextCommand(text);
  }
});

semanticCanonicalPreviewButton?.addEventListener("click", () => {
  const command = semanticCanonicalCommandText.trim();
  if (!command || semanticCanonicalPreviewButton.disabled) {
    return;
  }
  setTextCommandValue(command);
  recordingStatus.textContent = `Revisando frase canonica: "${command}".`;
  previewTextCommand(command);
});

refreshButton.addEventListener("click", () => {
  refreshState();
  refreshSimulationSnapshot();
});
connectionRetryButton.addEventListener("click", () => {
  refreshState();
  refreshSimulationSnapshot();
});
missionPrimaryButton?.addEventListener("click", runGuidePrimary);
startSimulationButton.addEventListener("click", startSimulation);
startRealButton.addEventListener("click", startRealSafe);
stopButton.addEventListener("click", stopRuntime);
emergencyButton.addEventListener("click", emergencyStop);
exportEvidenceButton.addEventListener("click", exportEvidence);
openLogsButton.addEventListener("click", () => openTool("logs"));
openRosbagsButton.addEventListener("click", () => openTool("rosbags"));
startRosbagButton.addEventListener("click", startRosbag);
stopRosbagButton.addEventListener("click", stopRosbag);
closeToolsButton.addEventListener("click", closeTools);
refreshDiagnosticsButton.addEventListener("click", refreshDiagnostics);
refreshResourcesButton?.addEventListener("click", refreshResources);
refreshContractsButton.addEventListener("click", refreshContracts);
saveRuntimeConfigButton.addEventListener("click", saveRuntimeConfig);
scenarioSelect?.addEventListener("change", () => {
  scenarioSelectTouched = true;
});
go2Interface?.addEventListener("input", () => {
  go2InterfaceTouched = true;
  renderUiLocks(currentState);
});
realReadonlyCheck?.addEventListener("change", () => renderUiLocks(currentState));
realModeSelect?.addEventListener("change", () => {
  realModeSelectTouched = true;
  renderUiLocks(currentState);
});
armRealModeButton.addEventListener("click", configureRealMode);
acceptRealScanButton?.addEventListener("click", acceptRealScan);
repeatRealScanButton?.addEventListener("click", repeatRealScan);
perceptionRescanButton?.addEventListener("click", repeatRealScan);
executeCandidateButton.addEventListener("click", executeCandidate);
actionGraphEls.execute?.addEventListener("click", executeCandidate);
actionGraphEls.cancel?.addEventListener("click", resetCandidate);
hardwareConfirmationConfirmButton?.addEventListener("click", () => {
  if (!activeHardwareConfirmation()) {
    executionStatus.textContent = "La confirmacion de hardware ya no esta activa. Previsualiza la orden de nuevo.";
    return;
  }
  executeCandidate();
});
hardwareConfirmationCancelButton?.addEventListener("click", () => {
  resetCandidate();
  executionStatus.textContent = "Confirmacion de hardware cancelada. No se ha enviado ninguna orden.";
});
abortSafeButton.addEventListener("click", () => executeImmediateText("robot, aborta emergencia a zona segura", "Abortando a zona segura..."));
repeatResponseButton.addEventListener("click", () => speakRobotResponse(lastRobotResponse || robotResponse.textContent, true));

function beginPushToTalk(event) {
  if (recordButton.disabled || pttRequested) {
    return;
  }
  pttRequested = true;
  const requestToken = ++pttRequestToken;
  discardRecordedAudio = false;
  if (event?.pointerId !== undefined) {
    pttPointerId = event.pointerId;
    try {
      recordButton.setPointerCapture(event.pointerId);
    } catch {
      // El PTT sigue protegido por pointerup global aunque no haya captura.
    }
  }
  updateRecordLabel();
  startRecording(requestToken);
}

function endPushToTalk({ discard = false, pointerId = null } = {}) {
  if (pointerId !== null && pttPointerId !== null && pointerId !== pttPointerId) {
    return;
  }
  pttRequested = false;
  if (pttPointerId !== null && recordButton.hasPointerCapture?.(pttPointerId)) {
    recordButton.releasePointerCapture(pttPointerId);
  }
  pttPointerId = null;
  stopRecording({ discard });
}

recordButton.addEventListener("pointerdown", (event) => {
  if (event.button !== 0) {
    return;
  }
  event.preventDefault();
  beginPushToTalk(event);
});
recordButton.addEventListener("pointerup", (event) => {
  event.preventDefault();
  endPushToTalk({ pointerId: event.pointerId });
});
recordButton.addEventListener("pointercancel", (event) => {
  event.preventDefault();
  endPushToTalk({ discard: true, pointerId: event.pointerId });
});
recordButton.addEventListener("keydown", (event) => {
  if ((event.key !== " " && event.key !== "Enter") || event.repeat) {
    return;
  }
  event.preventDefault();
  beginPushToTalk(event);
});
recordButton.addEventListener("keyup", (event) => {
  if (event.key !== " " && event.key !== "Enter") {
    return;
  }
  event.preventDefault();
  endPushToTalk();
});
recordButton.addEventListener("click", (event) => event.preventDefault());

microphoneSelect?.addEventListener("change", () => {
  cancelVoiceActivity();
  releaseRecorder({ discard: true });
  persistMicrophoneId(microphoneSelect.value);
  microphoneStatus.textContent = microphoneSelect.value
    ? `Entrada seleccionada: ${microphoneSelect.selectedOptions[0]?.textContent || "microfono"}.`
    : "Se usara el microfono predeterminado del sistema.";
});
navigator.mediaDevices?.addEventListener?.("devicechange", refreshMicrophoneDevices);
window.addEventListener("blur", () => {
  if (pttRequested || mediaRecorder?.state === "recording") {
    endPushToTalk({ discard: true });
  }
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden && (pttRequested || mediaRecorder?.state === "recording")) {
    endPushToTalk({ discard: true });
  }
});
operatorObjectForm?.addEventListener("submit", registerOperatorObject);

updateRecordLabel();
refreshMicrophoneDevices();
showView("simulation");
connectEvents();
refreshState();
refreshContracts();
refreshActionGraph();
refreshOperationalGuide();
setInterval(refreshState, 10000);
