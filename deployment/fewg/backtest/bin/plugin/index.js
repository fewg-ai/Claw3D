// A local slash command, not a model turn. No shell, user-selected command,
// credentials, workspace search path, mutable executable or outbound URL.
import { execFile } from "node:child_process";
import { promisify } from "node:util";
const execute = promisify(execFile);
const commands = new Map(["picker", "checker", "improver"].map(role =>
  [`backtest-strike-${role}`, `/opt/fewg/replay/${role}`]));

// A market-closed refusal leads with the engine's plain calendar sentence
// (Claw3D #33 item 7); the full JSON evidence follows unchanged.
function present(stdout) {
  const text = stdout.trim();
  try {
    const result = JSON.parse(text);
    if (result?.market_status === "CLOSED" && typeof result.message === "string" && result.message) {
      return `${result.message}\n\n${text}`;
    }
  } catch {
    // Not JSON: show it as-is.
  }
  return text;
}

const replayPlugin = {
  id: "fewg-recorded-replay",
  register(api) {
    api.registerCommand({
      name: "replay", description: "Replay SESSION_ID DECISION_TIME on this backtest desk",
      acceptsArgs: true, requireAuth: true, requiredScopes: ["operator.write"],
      async handler(ctx) {
        const command = commands.get(ctx.agentId);
        const match = /^([A-Za-z0-9][A-Za-z0-9_.-]{0,95}) ([0-9T:.+Z-]{20,32})$/.exec(ctx.args || "");
        if (!ctx.isAuthorizedSender || !command || !match) {
          return { text: "Select a backtest desk and use /replay SESSION_ID DECISION_TIME (with timezone)." };
        }
        try {
          const { stdout } = await execute(command, ["--session-id", match[1], "--decision-time", match[2]],
            { cwd: "/opt/fewg/replay", env: {}, timeout: 17000, maxBuffer: 2 * 1024 * 1024 });
          return { text: present(stdout) };
        } catch (err) {
          // For a structured refusal, keep the engine's reason code; never echo stderr.
          if (err.code === 3 && err.stdout) return { text: present(err.stdout) };
          return { text: "Replay unavailable. No live or provider fallback." };
        }
      },
    });
  },
};

export default replayPlugin;
