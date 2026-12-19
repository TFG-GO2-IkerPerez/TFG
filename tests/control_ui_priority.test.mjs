import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const staticRoot = resolve(
  repoRoot,
  "ros2_ws/src/apps/control_center/control_center/static",
);
const html = readFileSync(resolve(staticRoot, "control.html"), "utf8");
const css = readFileSync(resolve(staticRoot, "control.css"), "utf8");
const js = readFileSync(resolve(staticRoot, "control.js"), "utf8");

function occurrenceCount(source, text) {
  return source.split(text).length - 1;
}

test("the simulation flow presents voice, ROS action, and object state before diagnostics", () => {
  const launcher = html.indexOf('class="simulation-launcher"');
  const activityBand = html.indexOf('class="simulation-activity-band"');
  const hriConsole = html.indexOf('class="panel hri-console"');
  const runtimeMonitor = html.indexOf('class="panel runtime-monitor"');
  const voiceWorkspace = html.indexOf('class="voice-workspace"', hriConsole);
  const objectGlance = html.indexOf('class="perception-glance"', voiceWorkspace);
  const hriDetails = html.indexOf('class="advanced-details hri-advanced-details"');
  const perceptionDetails = html.indexOf('class="advanced-details perception-details"');

  assert.ok(launcher >= 0 && launcher < activityBand);
  assert.ok(activityBand < hriConsole && hriConsole < runtimeMonitor);
  assert.ok(voiceWorkspace < objectGlance);
  assert.ok(objectGlance < hriDetails && objectGlance < perceptionDetails);
  assert.match(html, /id="transcript-value"/);
  assert.match(html, /id="intent-value"/);
  assert.match(html, /id="runtime-action-value"/);
  assert.match(html, /id="human-state-value"/);
  assert.match(html, /id="runtime-phase-value"/);
  assert.match(html, /id="runtime-goal-value"/);
  assert.match(html, /id="perception-summary"/);
});

test("human state and a plain-language block reason stay visible before diagnostics", () => {
  const activityStart = html.indexOf('class="simulation-activity-band"');
  const hriConsoleStart = html.indexOf('class="panel hri-console"');
  const hriDetailsStart = html.indexOf('class="advanced-details hri-advanced-details"', hriConsoleStart);
  const activityBand = html.slice(activityStart, hriConsoleStart);
  const hriPrimary = html.slice(hriConsoleStart, hriDetailsStart);

  assert.match(activityBand, /Accion actual/);
  assert.match(activityBand, /id="human-state-value"/);
  assert.match(hriPrimary, /id="hri-block-reason"/);
  assert.match(hriPrimary, /id="hri-block-reason-value"/);
  assert.doesNotMatch(html.slice(hriDetailsStart), /id="hri-block-reason-value"/);
  assert.match(js, /dialogue\.spoken_response \|\| ""/);
  assert.doesNotMatch(js.slice(js.indexOf("function renderHriBlockReason"), js.indexOf("function summarizeSafety")), /dialogue\.reason/);
});

test("structured command responses keep JSON behind an explicit disclosure", () => {
  const globalStart = html.indexOf('class="global-communication"');
  const globalEnd = html.indexOf("</section>", globalStart);
  const globalCommunication = html.slice(globalStart, globalEnd);

  assert.match(globalCommunication, /class="advanced-details command-result-details"/);
  assert.match(globalCommunication, /id="command-result"/);
  assert.doesNotMatch(globalCommunication, /<pre id="command-result"/);
  assert.match(js, /function commandResultSummary\(value\)/);
  assert.match(js, /detailsSummary\.textContent = "Ver datos tecnicos de la respuesta"/);
  assert.match(js, /output\.textContent = formatJson\(value\)/);
});

test("simulation launch leads the primary workflow without hiding configuration", () => {
  const launcher = html.indexOf('class="simulation-launcher"');
  const activityBand = html.indexOf('class="simulation-activity-band"');
  const hriConsole = html.indexOf('class="panel hri-console"');

  assert.ok(launcher >= 0 && launcher < activityBand && activityBand < hriConsole);
  assert.match(html, /id="scenario-select"/);
  assert.match(html, /id="start-simulation-button"/);
  assert.match(html, /<summary>Opciones de lanzamiento<\/summary>/);
  assert.match(css, /\.simulation-launcher\s*\{[\s\S]*order:\s*1;/);
  assert.match(css, /\.simulation-activity-band\s*\{[\s\S]*order:\s*2;/);
  assert.match(css, /\.hri-console\s*\{\s*order:\s*3;/);
  assert.match(css, /#simulation-view\.is-visible\s*\{[\s\S]*display:\s*flex/);
});

test("technical action data is progressively disclosed without duplicating live bindings", () => {
  const actionDetailsStart = html.indexOf('class="advanced-details action-state-details"');
  const actionDetailsEnd = html.indexOf("</details>", actionDetailsStart);
  const actionDetails = html.slice(actionDetailsStart, actionDetailsEnd);

  assert.match(actionDetails, /runtime-action-id-value/);
  assert.match(actionDetails, /runtime-command-id-value/);
  assert.match(actionDetails, /runtime-next-options-value/);
  assert.doesNotMatch(actionDetails, /\bopen\b/);
  assert.equal(occurrenceCount(html, 'id="runtime-action-value"'), 1);
  assert.equal(occurrenceCount(html, 'id="perception-summary"'), 1);
  assert.equal(occurrenceCount(html, 'id="perception-rescan-button"'), 1);
});

test("the public console keeps controls primary and diagnostics on demand", () => {
  const activityStart = html.indexOf('class="simulation-activity-band"');
  const hriConsoleStart = html.indexOf('class="panel hri-console"');
  const activityBand = html.slice(activityStart, hriConsoleStart);
  const hriDetailsStart = html.indexOf('class="advanced-details hri-advanced-details"', hriConsoleStart);
  const hriPrimary = html.slice(hriConsoleStart, hriDetailsStart);
  const hriDetailsEnd = html.indexOf("</details>", hriDetailsStart);
  const hriDetails = html.slice(hriDetailsStart, hriDetailsEnd);
  const opsDetailsStart = html.indexOf('class="advanced-details ops-details"');
  const opsDetailsOpening = html.slice(opsDetailsStart, html.indexOf(">", opsDetailsStart) + 1);

  assert.match(hriPrimary, /id="record-button"/);
  assert.match(hriPrimary, /id="text-command-form"/);
  assert.match(hriPrimary, /id="perception-rescan-button"/);
  assert.match(hriPrimary, /Camara RGB-D orbital fija: fuente primaria del inventario\./);
  assert.match(activityBand, /id="transcript-value"/);
  assert.match(activityBand, /id="intent-value"/);
  assert.match(activityBand, /id="runtime-action-value"/);
  assert.match(activityBand, /id="runtime-phase-value"/);
  assert.doesNotMatch(hriPrimary, /id="transcript-value"/);
  assert.doesNotMatch(hriDetails, /id="transcript-value"/);
  assert.match(hriDetails, /id="candidate-value"/);
  assert.equal(opsDetailsStart >= 0, true);
  assert.doesNotMatch(opsDetailsOpening, /\bopen\b/);
});

test("the microphone explains gateway and transition locks without enabling HRI", () => {
  assert.match(
    html,
    /id="record-button"[^>]*aria-describedby="record-availability-status recording-status"/,
  );
  assert.match(
    html,
    /id="record-availability-status"[^>]*role="status"[^>]*aria-live="polite"/,
  );

  const availabilityStart = js.indexOf("function microphoneAvailability");
  const availabilityEnd = js.indexOf("\nfunction renderUiLocks", availabilityStart);
  assert.ok(availabilityStart >= 0 && availabilityEnd > availabilityStart);
  const availabilitySource = js.slice(availabilityStart, availabilityEnd);
  const microphoneAvailability = Function(
    `"use strict"; ${availabilitySource}; return microphoneAvailability;`,
  )();
  const context = { online: true, clientBusy: false, hriBusy: false };

  const gatewayUnavailable = microphoneAvailability({
    gateway: { available: false },
    ui_locks: { can_use_hri: true, transitioning: false },
  }, context);
  assert.deepEqual(gatewayUnavailable, {
    available: false,
    code: "gateway_unavailable",
    message: "Voz no disponible: el gateway HRI esta parado.",
  });

  const transitioning = microphoneAvailability({
    gateway: { available: true },
    ui_locks: {
      can_use_hri: true,
      transitioning: true,
      message: "Preparando runtime.",
    },
  }, context);
  assert.deepEqual(transitioning, {
    available: false,
    code: "transitioning",
    message: "Voz pausada durante la transicion: Preparando runtime.",
  });

  const ready = microphoneAvailability({
    gateway: { available: true },
    ui_locks: { can_use_hri: true, transitioning: false },
  }, context);
  assert.deepEqual(ready, {
    available: true,
    code: "ready",
    message: "Voz disponible.",
  });

  const renderLocksStart = js.indexOf("function renderUiLocks");
  const renderLocksEnd = js.indexOf("\nfunction ", renderLocksStart + 1);
  const renderLocksSource = js.slice(renderLocksStart, renderLocksEnd);
  assert.match(renderLocksSource, /const canUseHri = microphone\.available/);
  assert.match(renderLocksSource, /lockButton\(recordButton, !canUseHri, microphone\.message\)/);
  assert.match(renderLocksSource, /recordAvailabilityStatus\.dataset\.state = microphone\.code/);
});

test("simulation starts with automatic HRI execution instead of a manual confirm CTA", () => {
  assert.match(html, /id="execute-candidate-button"[^>]*hidden/);
  assert.match(html, />Enviar<\/button>/);
  assert.match(html, /acciones seguras empiezan automaticamente/);
  assert.doesNotMatch(html, /confirma antes de tocar ROS/);
  assert.match(js, /let actionGraphMode = "SIMULATION"/);
  assert.match(js, /executeCandidateButton\.hidden = simulationDialogueAutoExecute/);
  assert.match(js, /if \(actionGraphMode !== "SIMULATION"\) \{[\s\S]*showActionGraphConfirm/);
  assert.match(js, /const requiresRealConfirmation = Boolean\(option\.requires_confirmation\)/);
  assert.match(js, /actionGraphMode === "SIMULATION" \? "directa" : "confirmar"/);
});

test("simulation keeps valid approach targets actionable despite hardware replacement evidence", () => {
  const perceptionModelStart = js.indexOf("function buildPerceptionObjectModels");
  const perceptionModelEnd = js.indexOf("\nfunction ", perceptionModelStart + 1);
  const perceptionModelSource = js.slice(perceptionModelStart, perceptionModelEnd);

  assert.match(perceptionModelSource, /currentState\?\.mode === "SIMULATION"/);
  assert.match(
    perceptionModelSource,
    /const requiresReplacement = !simulationMode\s*&&\s*Boolean\(item\.requires_real_perception_replacement\)/,
  );
  assert.match(perceptionModelSource, /motionReady\s*&&\s*!stale\s*&&\s*!requiresReplacement/);
});

test("full event history is available without duplicating the primary runtime view", () => {
  const timelineStart = html.indexOf('class="advanced-details timeline-details"');
  assert.ok(timelineStart >= 0);
  const opening = html.slice(timelineStart, html.indexOf(">", timelineStart) + 1);
  assert.doesNotMatch(opening, /\bopen\b/);
  assert.match(html.slice(timelineStart), /id="event-list"/);
  assert.match(js, /Todos estan confirmados para este modo/);
});

test("priority layouts preserve a persistent emergency control and narrow safely", () => {
  assert.match(css, /#emergency-button\s*\{[\s\S]*position:\s*sticky/);
  assert.match(css, /\.hri-console \.action-state-grid\s*\{[\s\S]*repeat\(4, minmax\(0, 1fr\)\)/);
  assert.match(css, /@media \(max-width: 620px\)[\s\S]*\.hri-console \.action-state-grid\s*\{[\s\S]*repeat\(2, minmax\(0, 1fr\)\)/);
  assert.match(css, /@media \(max-width: 620px\)[\s\S]*\.perception-glance\s*\{[\s\S]*flex-direction:\s*column/);
  assert.match(css, /@media \(max-width: 620px\)[\s\S]*\.home-grid\s*\{[\s\S]*grid-template-columns:\s*repeat\(3/);
  assert.match(css, /@media \(max-width: 620px\)[\s\S]*\.mode-card span\s*\{[\s\S]*display:\s*none/);
  assert.match(css, /@media \(max-width: 620px\)[\s\S]*\.microphone-zone #record-button\s*\{[\s\S]*order:\s*1/);
  assert.match(css, /@media \(max-width: 620px\)[\s\S]*\.global-communication \.command-result-details\s*\{[\s\S]*display:\s*block/);
  assert.match(css, /@media \(max-width: 620px\)[\s\S]*\.hri-console > \.panel-heading a\s*\{[\s\S]*display:\s*inline-flex/);
});

test("mode controls expose and synchronize their selected view", () => {
  assert.match(html, /data-view="simulation" aria-controls="simulation-view" aria-pressed="true"/);
  assert.match(html, /data-view="real" aria-controls="real-view" aria-pressed="false"/);
  assert.match(html, /data-view="technical" aria-controls="technical-view" aria-pressed="false"/);
  const showViewStart = js.indexOf("function showView(name)");
  const showViewEnd = js.indexOf("\nfunction ", showViewStart + 1);
  const showViewSource = js.slice(showViewStart, showViewEnd);
  assert.match(showViewSource, /button\.setAttribute\("aria-pressed", String\(selected\)\)/);
});

test("the primary launcher reports progress and the guide never replaces its choices", () => {
  const launchStart = js.indexOf("async function startSimulation()");
  const launchEnd = js.indexOf("\nasync function ", launchStart + 1);
  const launchSource = js.slice(launchStart, launchEnd);
  const guideStart = js.indexOf("async function runGuidePrimary()");
  const guideEnd = js.indexOf("\nfunction ", guideStart + 1);
  const guideSource = js.slice(guideStart, guideEnd);

  assert.match(html, /id="start-simulation-button"[^>]*aria-busy="false"/);
  assert.match(html, /id="simulation-launch-status"[^>]*role="status"[^>]*aria-live="polite"/);
  assert.match(launchSource, /textContent = "Arrancando\.\.\."/);
  assert.match(launchSource, /setAttribute\("aria-busy", "true"\)/);
  assert.match(launchSource, /setAttribute\("aria-busy", "false"\)/);
  assert.match(launchSource, /startSimulationButton\.textContent = idleLabel/);
  assert.match(guideSource, /startSimulationButton\?\.scrollIntoView/);
  assert.match(guideSource, /startSimulationButton\?\.focus/);
  assert.doesNotMatch(guideSource, /scenarioSelect\.value\s*=/);
  assert.doesNotMatch(guideSource, /backendSelect\.value\s*=/);
  assert.doesNotMatch(guideSource, /await startSimulation\(\)/);
});

test("the action graph names the office scenario without expanding frontend policy", () => {
  const labelsStart = js.indexOf("const ACTION_SCENARIO_LABELS = {");
  const labelsEnd = js.indexOf("\n};", labelsStart) + 3;
  const labelsSource = js.slice(labelsStart, labelsEnd);
  assert.match(labelsSource, /lab_office:\s*"Oficina"/);
  assert.equal(occurrenceCount(labelsSource, "lab_office"), 1);
});

test("simulated snapshot evidence stays hidden until bounded public bytes arrive", () => {
  const snapshotStart = html.indexOf('id="simulation-snapshot-evidence"');
  const snapshotEnd = html.indexOf("</section>", snapshotStart);
  const snapshotMarkup = html.slice(snapshotStart, snapshotEnd);

  assert.ok(snapshotStart > html.indexOf('class="perception-glance"'));
  assert.match(snapshotMarkup, /\bhidden\b/);
  assert.match(snapshotMarkup, /id="simulation-snapshot-front"/);
  assert.match(snapshotMarkup, /id="simulation-snapshot-external"/);
  assert.match(snapshotMarkup, /href="\/api\/control\/simulation-snapshot\?camera=front"/);
  assert.match(snapshotMarkup, /href="\/api\/control\/simulation-snapshot\?camera=external"/);
  assert.match(snapshotMarkup, /download="ultima-fotografia-go2\.ppm"/);
  assert.match(snapshotMarkup, /download="ultima-fotografia-orbital\.ppm"/);
  assert.doesNotMatch(snapshotMarkup.toLowerCase(), /\/workspace|\/tmp\//);
  assert.match(js, /const simulationSnapshotUrl = "\/api\/control\/simulation-snapshot"/);
  assert.match(js, /fetch\(`\$\{simulationSnapshotUrl\}\?camera=\$\{camera\}`,[\s\S]*cache: "no-store"/);
  assert.match(js, /contentType\.startsWith\("image\/x-portable-pixmap"\)/);
  assert.match(js, /if \(!response\.ok\)[\s\S]*response\.arrayBuffer\(\)/);
  const snapshotLogicStart = js.indexOf("function clearSimulationSnapshotPreview");
  const snapshotLogicEnd = js.indexOf("async function gatewayJson", snapshotLogicStart);
  assert.doesNotMatch(js.slice(snapshotLogicStart, snapshotLogicEnd).toLowerCase(), /\/workspace|\/tmp\//);
  assert.match(css, /\.simulation-snapshot-evidence\[hidden\][\s\S]*display:\s*none/);
  assert.match(css, /@media \(max-width: 620px\)[\s\S]*\.simulation-snapshot-grid,[\s\S]*\.simulation-snapshot-view\s*\{[\s\S]*grid-template-columns:\s*minmax\(0, 1fr\)/);
});

test("the production PPM parser accepts pixels that resemble header separators", () => {
  const parserStart = js.indexOf("function parsePpmSnapshot(buffer)");
  const parserEnd = js.indexOf("\nfunction clearSimulationSnapshotPreview", parserStart);
  assert.ok(parserStart >= 0 && parserEnd > parserStart);
  const parserSource = js.slice(parserStart, parserEnd);
  const parsePpmSnapshot = Function(
    `"use strict"; ${parserSource}; return parsePpmSnapshot;`,
  )();
  const header = Buffer.from("P6\n# fixture\n2 1\n255\n", "ascii");
  const raster = Buffer.from([10, 35, 32, 255, 0, 13]);
  const payload = Buffer.concat([header, raster]);

  const parsed = parsePpmSnapshot(
    payload.buffer.slice(payload.byteOffset, payload.byteOffset + payload.byteLength),
  );

  assert.equal(parsed.width, 2);
  assert.equal(parsed.height, 1);
  assert.deepEqual(Array.from(parsed.pixels), Array.from(raster));
});

test("perception refresh is observational and advanced coverage stays out of the primary experience", () => {
  const hriConsoleStart = html.indexOf('class="panel hri-console"');
  const hriDetails = html.indexOf('class="advanced-details hri-advanced-details"', hriConsoleStart);
  const primaryExperience = html.slice(hriConsoleStart, hriDetails);
  const quickGridStart = primaryExperience.indexOf('class="quick-grid"');
  const quickGridEnd = primaryExperience.indexOf("</div>", quickGridStart);
  const quickGrid = primaryExperience.slice(quickGridStart, quickGridEnd);
  const perceptionGlanceStart = primaryExperience.indexOf('class="perception-glance"');
  const perceptionGlanceEnd = primaryExperience.indexOf("</section>", perceptionGlanceStart);
  const perceptionGlance = primaryExperience.slice(perceptionGlanceStart, perceptionGlanceEnd);
  const recoveryDetailsStart = html.indexOf('class="advanced-details perception-recovery-details"');
  const recoveryOpening = html.slice(recoveryDetailsStart, html.indexOf(">", recoveryDetailsStart) + 1);
  const repeatStart = js.indexOf("async function repeatRealScan()");
  const repeatEnd = js.indexOf("\nfunction renderTests", repeatStart);
  const repeatSource = js.slice(repeatStart, repeatEnd);
  const refreshStart = js.indexOf("async function refreshPerceptionEnvironment()");
  const refreshEnd = js.indexOf("\nasync function acceptRealScan", refreshStart);
  const refreshSource = js.slice(refreshStart, refreshEnd);

  assert.doesNotMatch(primaryExperience, /explora|barrido|360|gira|giro|rotacion/i);
  assert.doesNotMatch(quickGrid, /explora|barrido|360|gira|giro|rotacion/i);
  assert.match(perceptionGlance, /Actualizar inventario/);
  assert.doesNotMatch(perceptionGlance, /barrido|360|gira|giro|rotacion/i);
  assert.match(recoveryOpening, /class="advanced-details perception-recovery-details"/);
  assert.doesNotMatch(recoveryOpening, /\bopen\b/);
  assert.match(repeatSource, /refreshPerceptionEnvironment\(\)/);
  assert.match(repeatSource, /refreshActionGraph\(\)/);
  assert.doesNotMatch(repeatSource, /executeImmediateText|explore_environment|text-command|robot, explora/i);
  assert.doesNotMatch(refreshSource, /executeImmediateText|explore_environment|text-command/);
});
