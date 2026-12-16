/**
 * Native Pi extension for dinostack.
 *
 * Adds the lifecycle behaviors that hook-capable adapters provide:
 * - before_agent_start: inject a short risk/methodology reminder
 * - session_shutdown: run the shared stop-context writer best-effort
 * - session_compact: queue the DinoStack skill reload (compact-reload.js)
 */

import { spawnSync } from "node:child_process";
import { existsSync, realpathSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { registerCompactReload } from "./compact-reload.js";

const extensionDir = dirname(fileURLToPath(import.meta.url));
const repoDir = resolve(extensionDir, "../../..");
const stopContextScript = join(repoDir, "hooks", "stop-context.js");
// Pi imports the installed symlink without resolving it, so import.meta.url names ~/.pi, not the checkout.
const checkoutDir = resolve(dirname(realpathSync(fileURLToPath(import.meta.url))), "../../..");

function sessionIdFromContext(ctx: any): string | null {
  try {
    const sessionFile = ctx?.sessionManager?.getSessionFile?.();
    if (typeof sessionFile !== "string" || sessionFile.length === 0) return null;
    const base = sessionFile.split(/[\\/]/).pop() ?? "";
    return base.replace(/\.jsonl?$/i, "") || null;
  } catch {
    return null;
  }
}

function transcriptFromContext(ctx: any): any[] {
  try {
    const entries = ctx?.sessionManager?.getEntries?.();
    if (!Array.isArray(entries)) return [];
    return entries
      .filter((entry) => entry?.type === "message" && entry?.message)
      .map((entry) => entry.message);
  } catch {
    return [];
  }
}

export default function agenticEngineeringPiExtension(pi: ExtensionAPI) {
  registerCompactReload(pi, checkoutDir);

  pi.on("before_agent_start", async (event) => {
    const prompt = String(event.prompt ?? "").toLowerCase();
    const looksLikeEngineering = /\b(code|implement|fix|debug|test|refactor|review|design|build|feature|bug|adapter|ci|deploy|api|component)\b/.test(prompt);
    if (!looksLikeEngineering) return;

    return {
      message: {
        customType: "dinostack-reminder",
        content:
          "Agentic-engineering reminder: run activation preflight from the dinostack skill before engineering work. Classify risk, use the right specialist/delegation pattern, preserve user changes, and verify before claiming completion.",
        display: true,
      },
    };
  });

  pi.on("session_shutdown", async (_event, ctx) => {
    if (!existsSync(stopContextScript)) return;
    const cwd = process.cwd();
    const payload = {
      cwd,
      session_id: sessionIdFromContext(ctx),
      transcript: transcriptFromContext(ctx),
    };

    spawnSync(process.execPath, [stopContextScript], {
      input: JSON.stringify(payload),
      encoding: "utf8",
      stdio: ["pipe", "ignore", "ignore"],
      timeout: 5000,
    });
  });
}
