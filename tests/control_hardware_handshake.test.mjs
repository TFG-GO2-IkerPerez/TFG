import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const controlJs = readFileSync(
  resolve(
    repoRoot,
    "ros2_ws/src/apps/control_center/control_center/static/control.js",
  ),
  "utf8",
);

test("gateway requests include credentials for the HttpOnly hardware session", () => {
  const gatewayStart = controlJs.indexOf("async function gatewayJson");
  const gatewayEnd = controlJs.indexOf("const PERCEPTION_HEALTH", gatewayStart);
  const gatewayBody = controlJs.slice(gatewayStart, gatewayEnd);

  assert.match(gatewayBody, /credentials:\s*["']include["']/);
  assert.doesNotMatch(controlJs, /document\.cookie/);
});

test("two-click hardware confirmation retains and sends the paired request token", () => {
  const renderStart = controlJs.indexOf("function renderHardwareConfirmation");
  const renderEnd = controlJs.indexOf("function resetHriBlockReason", renderStart);
  const renderBody = controlJs.slice(renderStart, renderEnd);
  const executeStart = controlJs.indexOf("async function executeCandidate");
  const executeEnd = controlJs.indexOf("async function executeImmediateText", executeStart);
  const executeBody = controlJs.slice(executeStart, executeEnd);

  assert.match(renderBody, /confirmation\.browser_request_token/);
  assert.match(renderBody, /pendingHardwareConfirmation\s*=\s*\{[\s\S]*browserRequestToken/);
  assert.match(executeBody, /["']X-TFG-Hardware-Token["']/);
  assert.match(executeBody, /hardwareConfirmation\.browserRequestToken/);
  assert.match(executeBody, /hardware_challenge_id:\s*hardwareConfirmation\.challengeId/);
  assert.match(executeBody, /hardware_confirm:\s*true/);
});
