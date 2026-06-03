const stateUrl = "/api/control/state";
const eventList = document.getElementById("event-list");
const lastUpdate = document.getElementById("last-update");
const modePill = document.getElementById("mode-pill");
const operationPill = document.getElementById("operation-pill");
const gatewayPill = document.getElementById("gateway-pill");
const refreshButton = document.getElementById("refresh-button");
const emergencyButton = document.getElementById("emergency-button");
const startSimulationButton = document.getElementById("start-simulation-button");
const startRealButton = document.getElementById("start-real-button");
const stopButton = document.getElementById("stop-button");
const scenarioSelect = document.getElementById("scenario-select");
const backendSelect = document.getElementById("backend-select");
const visualizersCheck = document.getElementById("visualizers-check");
const rebuildGatewayCheck = document.getElementById("rebuild-gateway-check");
const realBackendSelect = document.getElementById("real-backend-select");
const go2Interface = document.getElementById("go2-interface");
const realVisualizersCheck = document.getElementById("real-visualizers-check");
const realPreflightCheck = document.getElementById("real-preflight-check");
const textCommandForm = document.getElementById("text-command-form");
const textCommand = document.getElementById("text-command");
const commandResult = document.getElementById("command-result");
const hostOutput = document.getElementById("host-output");
const processOutput = document.getElementById("process-output");
const logsOutput = document.getElementById("logs-output");
const testsGrid = document.getElementById("tests-grid");
const displayMessage = document.getElementById("display-message");
const exportEvidenceButton = document.getElementById("export-evidence-button");
const openLogsButton = document.getElementById("open-logs-button");

let currentState = null;

function showView(name) {
  document.querySelectorAll(".mode-card").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.view === name);
  });
  document.querySelectorAll(".view").forEach((view) => {
    view.classList.toggle("is-visible", view.id === `${name}-view`);
  });
}

function setPill(element, text, tone = "") {
  element.textContent = text;
  if (tone) {
    element.dataset.tone = tone;
  } else {
    delete element.dataset.tone;
  }
}

function formatJson(data) {
  return JSON.stringify(data, null, 2);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || `HTTP ${response.status}`);
  }
  return payload;
}

function renderTests(commands) {
  if (!commands || !commands.tests) {
    testsGrid.textContent = "Tests no disponibles.";
    return;
  }
  testsGrid.innerHTML = "";
  Object.entries(commands.tests).forEach(([id, meta]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = `${meta.label} (${meta.timeout}s)`;
    button.addEventListener("click", async () => {
      commandResult.textContent = `Ejecutando ${meta.label}...`;
      try {
        const result = await api("/api/control/tests/run", {
          method: "POST",
          body: JSON.stringify({ test: id }),
        });
        commandResult.textContent = formatJson(result);
        await refreshState();
      } catch (error) {
        commandResult.textContent = `ERROR: ${error.message}`;
      }
    });
    testsGrid.appendChild(button);
  });
}

function renderState(state) {
  currentState = state;
  const statusTone = state.status === "ready" ? "ok" : state.status === "error" || state.status === "blocked" ? "danger" : "warn";
  setPill(modePill, `Modo: ${state.mode}`, statusTone);
  setPill(operationPill, `Estado: ${state.operation}`, statusTone);
  setPill(gatewayPill, state.gateway?.available ? "Gateway: activo" : "Gateway: parado", state.gateway?.available ? "ok" : "warn");
  displayMessage.textContent = state.display?.message || "Estado grafico desconocido.";
  hostOutput.textContent = formatJson(state.host || {});
  processOutput.textContent = formatJson(state.processes || {});
  renderTests(state.commands);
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
    setPill(modePill, "Modo: error", "danger");
    commandResult.textContent = `No se pudo consultar el Centro de Control: ${error.message}`;
  }
}

async function startSimulation() {
  commandResult.textContent = "Solicitando arranque de simulacion...";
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
    commandResult.textContent = formatJson(result);
    await refreshState();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
  }
}

async function startRealSafe() {
  commandResult.textContent = "Solicitando modo Go2 seguro...";
  try {
    const result = await api("/api/control/start-real-safe", {
      method: "POST",
      body: JSON.stringify({
        backend: realBackendSelect.value,
        interface: go2Interface.value.trim() || "enp2s0",
        visualizers: realVisualizersCheck.checked,
        run_preflight: realPreflightCheck.checked,
      }),
    });
    commandResult.textContent = formatJson(result);
    await refreshState();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
  }
}

async function stopRuntime() {
  commandResult.textContent = "Parando runtime...";
  try {
    const result = await api("/api/control/stop", { method: "POST" });
    commandResult.textContent = formatJson(result);
    await refreshState();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
  }
}

async function emergencyStop() {
  commandResult.textContent = "PARADA ROJA solicitada...";
  try {
    const result = await api("/api/control/emergency-stop", { method: "POST" });
    commandResult.textContent = formatJson(result);
    await refreshState();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
  }
}

async function openTool(tool) {
  commandResult.textContent = `Abriendo ${tool}...`;
  try {
    const result = await api("/api/control/open-tool", {
      method: "POST",
      body: JSON.stringify({ tool }),
    });
    commandResult.textContent = formatJson(result);
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
  }
}

async function sendTextCommand(text) {
  commandResult.textContent = "Enviando orden al gateway de voz...";
  try {
    const response = await fetch("http://127.0.0.1:8000/api/text-command", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, auto_confirm: false }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.detail || `HTTP ${response.status}`);
    }
    commandResult.textContent = formatJson(payload);
  } catch (error) {
    commandResult.textContent = `Gateway de voz no disponible o rechazo la orden: ${error.message}`;
  }
}

async function exportEvidence() {
  commandResult.textContent = "Generando paquete de evidencia...";
  try {
    const result = await api("/api/control/evidence/export", { method: "POST" });
    commandResult.textContent = formatJson(result);
    await refreshState();
  } catch (error) {
    commandResult.textContent = `ERROR: ${error.message}`;
  }
}

function addEvent(event) {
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
  lastUpdate.textContent = event.message;
}

function connectEvents() {
  const source = new EventSource("/api/control/events");
  source.onmessage = (message) => {
    try {
      addEvent(JSON.parse(message.data));
    } catch {
      /* ignore malformed event */
    }
  };
}

document.querySelectorAll(".mode-card").forEach((button) => {
  button.addEventListener("click", () => showView(button.dataset.view));
});

document.querySelectorAll("[data-tool]").forEach((button) => {
  button.addEventListener("click", () => openTool(button.dataset.tool));
});

document.querySelectorAll("[data-command]").forEach((button) => {
  button.addEventListener("click", () => {
    textCommand.value = button.dataset.command;
    sendTextCommand(button.dataset.command);
  });
});

textCommandForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = textCommand.value.trim();
  if (text) {
    sendTextCommand(text);
  }
});

refreshButton.addEventListener("click", refreshState);
startSimulationButton.addEventListener("click", startSimulation);
startRealButton.addEventListener("click", startRealSafe);
stopButton.addEventListener("click", stopRuntime);
emergencyButton.addEventListener("click", emergencyStop);
exportEvidenceButton.addEventListener("click", exportEvidence);
openLogsButton.addEventListener("click", () => openTool("logs"));

showView("simulation");
connectEvents();
refreshState();
setInterval(refreshState, 10000);
