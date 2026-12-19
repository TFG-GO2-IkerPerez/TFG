#!/usr/bin/env node
/**
 * Runtime regression for Control Center speech.  It evaluates the production
 * functions in a small VM with a DOM/TTS boundary stub; no browser, gateway,
 * ROS runtime, or robot is started.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import vm from "node:vm";

const repoRoot = resolve(new URL("..", import.meta.url).pathname);
const controlPath = resolve(
  repoRoot,
  "ros2_ws/src/apps/control_center/control_center/static/control.js",
);
const controlSource = readFileSync(controlPath, "utf8");

function extractFunction(name, { async = false } = {}) {
  const marker = `${async ? "async " : ""}function ${name}(`;
  const start = controlSource.indexOf(marker);
  assert.notEqual(start, -1, `missing production function ${name}`);
  // The functions under test have object defaults (`options = {}`), so the
  // first brace after their name is not necessarily the function body.
  const signatureEnd = controlSource.indexOf(")", start + marker.length);
  const bodyStart = controlSource.indexOf("{", signatureEnd);
  let depth = 0;
  for (let index = bodyStart; index < controlSource.length; index += 1) {
    if (controlSource[index] === "{") depth += 1;
    if (controlSource[index] === "}") depth -= 1;
    if (depth === 0) return controlSource.slice(start, index + 1);
  }
  throw new Error(`unbalanced production function ${name}`);
}

function element() {
  return { textContent: "", title: "", hidden: true, dataset: {} };
}

function createSubject({ ttsFails = false } = {}) {
  const calls = { tts: 0, responses: 0, nextChips: 0 };
  const context = vm.createContext({
    AbortController,
    Audio: class {
      addEventListener() {}
      async play() {}
      pause() {}
    },
    String,
    Boolean,
    Array,
    Set,
    JSON,
    console,
    window: { speechSynthesis: { cancel() {} } },
    gatewayJson: async () => {
      calls.tts += 1;
      if (ttsFails) throw new Error("Piper unavailable");
      return { audio_url: "" };
    },
    isGatewayAvailable: () => true,
    updateRecordLabel: () => {},
    formatToken: (value) => String(value || "-").replaceAll("_", " "),
    isAdvancedRecoveryAction: () => false,
    formatNextActionForSpeech: (value) => String(value || "").replaceAll("_", " "),
    isRuntimeEmergency: (state) => (state || context.runtimeActionState)?.phase === "emergency_stopped",
    isRuntimeBusy: (state) => new Set(["accepted", "dispatching", "navigating", "dwell", "preempting"])
      .has((state || context.runtimeActionState)?.phase),
    renderNextChips: () => { calls.nextChips += 1; },
    syncActionGraph: () => {},
    renderUiLocks: () => {},
    refreshSimulationSnapshot: () => {},
    calls,
  });

  const setup = `
    let runtimeActionState = null;
    let currentState = null;
    let clientBusy = false;
    let voiceSafetyHold = false;
    let pttRequested = false;
    let mediaRecorder = null;
    let currentAudio = null;
    let robotSpeaking = false;
    let ttsAbortController = null;
    let ttsGeneration = 0;
    let lastPiperSpeechText = "";
    let lastRobotResponse = "";
    let lastRuntimeSpeechKey = "";
    let lastSnapshotActionKey = "";
    const gatewayBase = "http://127.0.0.1:8000";
    const terminalRuntimePhases = new Set([
      "completed", "failed", "blocked", "canceled", "emergency_stopped", "awaiting_choice",
    ]);
    const runtimeActionValue = { textContent: "", dataset: {} };
    const runtimePhaseValue = { textContent: "", dataset: {} };
    const runtimeGoalValue = { textContent: "", dataset: {} };
    const runtimeActionIdValue = { textContent: "", dataset: {} };
    const runtimeCommandIdValue = { textContent: "", dataset: {} };
    const runtimeLockMessage = { textContent: "", dataset: {} };
    const executionStatus = { textContent: "", dataset: {} };
    const robotResponse = { textContent: "", title: "", dataset: {} };
    const humanStateValue = { textContent: "", dataset: {} };
    const hriBlockReason = { hidden: true };
    const assistantSpeechCheck = { checked: true };
  `;
  const functions = [
    extractFunction("formatNextActions"),
    extractFunction("buildRuntimeSpokenResponse"),
    extractFunction("setRobotResponse"),
    extractFunction("stopRobotSpeech"),
    extractFunction("voicePlaybackAllowed"),
    extractFunction("speakRobotResponse", { async: true }),
    extractFunction("renderRuntimeAction"),
  ].join("\n\n");
  vm.runInContext(`${setup}\n${functions}\nglobalThis.subject = { renderRuntimeAction, robotResponse, executionStatus };`, context);
  return { context, calls, subject: context.subject };
}

function terminalState(phase, overrides = {}) {
  return {
    phase,
    action: "approach_object",
    action_id: `action-${phase}`,
    command_id: `command-${phase}`,
    updated_at: `2026-07-22T12:00:00-${phase}`,
    public_message: `No he podido terminar la accion ${phase} de forma segura.`,
    suggested_next_actions: ["report_status"],
    ...overrides,
  };
}

async function flushAsyncWork() {
  await new Promise((resolvePromise) => setImmediate(resolvePromise));
  await new Promise((resolvePromise) => setImmediate(resolvePromise));
}

async function testTerminalSpeechAndDeduplication() {
  for (const phase of ["failed", "blocked", "canceled", "emergency_stopped"]) {
    const { calls, subject } = createSubject();
    const state = terminalState(phase);
    subject.renderRuntimeAction(state, { fromEvent: true });
    await flushAsyncWork();

    assert.match(subject.robotResponse.textContent, /No he podido terminar la accion/,
      `${phase} must keep a natural visible response`);
    assert.notEqual(subject.executionStatus.textContent, "", `${phase} must expose terminal status`);
    assert.ok(calls.tts <= 1, `${phase} must make at most one TTS request`);

    subject.renderRuntimeAction(state, { fromEvent: true });
    await flushAsyncWork();
    assert.ok(calls.tts <= 1, `${phase} duplicate terminal event must not speak twice`);
  }
}

async function testInFlightStatesNeverAnnounceCompletion() {
  for (const phase of ["queued", "executing", "accepted", "navigating"]) {
    const { calls, subject } = createSubject();
    subject.renderRuntimeAction({
      ...terminalState("completed", { action_id: `action-${phase}`, updated_at: `2026-07-22T12:01:00-${phase}` }),
      phase,
      public_message: "La accion sigue en marcha.",
    }, { fromEvent: true });
    await flushAsyncWork();

    assert.equal(calls.tts, 0, `${phase} must not request completion speech`);
    assert.equal(subject.robotResponse.textContent, "", `${phase} must not overwrite response as terminal`);
    assert.doesNotMatch(subject.executionStatus.textContent, /completada/i,
      `${phase} must not announce completion`);
  }
}

async function testTtsFailureNeverHidesVisibleResponse() {
  const { calls, subject } = createSubject({ ttsFails: true });
  const state = terminalState("failed", { public_message: "No he podido llegar al objetivo; sigo disponible." });
  subject.renderRuntimeAction(state, { fromEvent: true });
  await flushAsyncWork();

  assert.equal(calls.tts, 1, "failed terminal event must attempt Piper once");
  assert.equal(subject.robotResponse.textContent, "No he podido llegar al objetivo; sigo disponible.");
  assert.match(subject.robotResponse.title, /respuesta solo en texto/i);
}

async function testServerPlannedSpeechIsNotDuplicated() {
  const { calls, subject } = createSubject();
  subject.renderRuntimeAction(terminalState("completed", {
    spoken_response: "La foto esta lista. Puedes pedirme que la inspeccione.",
    public_message: "Captura completada.",
    suggested_next_actions: ["take_snapshot", "report_status"],
  }), { fromEvent: true });
  await flushAsyncWork();

  assert.equal(calls.tts, 1);
  assert.equal(
    subject.robotResponse.textContent,
    "La foto esta lista. Puedes pedirme que la inspeccione.",
  );
  assert.doesNotMatch(subject.robotResponse.textContent, /Ahora puedes/);
}

await testTerminalSpeechAndDeduplication();
await testInFlightStatesNeverAnnounceCompletion();
await testTtsFailureNeverHidesVisibleResponse();
await testServerPlannedSpeechIsNotDuplicated();
console.log("control runtime speech VM regression: PASS");
