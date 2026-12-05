// OpenClaw condition-trigger script.
// Return { fire, message?, state? }. fire:false skips the payload and
// its model call. Keep this script read-only; actions belong in the
// payload. State is capped at 16 KB by OpenClaw.

const response = await exec({ command: "df -P / | tail -1" });
if (response.status !== "completed" || response.exitCode !== 0) {
  const output = String(response.message || response.aggregated || "").slice(-200);
  throw new Error("disk observation failed (exit " + response.exitCode + "): " + output);
}

const line = String(response.aggregated || "").trim();
const match = line.match(/(\d+)%\s+\/$/);
if (!match) {
  throw new Error("disk observation parse failed: " + line.slice(-200));
}

const usedPct = Number(match[1]);
const previous = trigger.state?.usedPct ?? null;
const crossedWarning = usedPct >= 85 && (previous === null || previous < 85);
const crossedCritical = usedPct >= 91 && (previous === null || previous < 91);
const fire = crossedWarning || crossedCritical;

return {
  fire,
  ...(fire
    ? {
        message:
          "Disk usage crossed threshold: root filesystem is " +
          usedPct +
          "% used. Investigate growth, identify the largest safe cleanup target, and report evidence before deleting anything.",
      }
    : {}),
  state: { usedPct, observedAt: new Date().toISOString() },
};
