/**
 * Native Pi extension for dinostack.
 *
 * Adds the lifecycle behaviors that hook-capable adapters provide:
 * - before_agent_start: inject a short risk/methodology reminder
 * - session_shutdown: run the shared stop-context writer best-effort (not on reload)
 * - session_compact: queue the DinoStack skill reload (compact-reload.js)
 */

import { spawnSync } from "node:child_process";
import { existsSync, realpathSync } from "node:fs";
import { delimiter, dirname, join, resolve } from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// Pi loads the installed index.ts symlink unresolved, so import.meta.url names the link in ~/.pi.
// Resolve it to the checkout for every checkout-relative path; null when that fails.
function resolveCheckoutDir(): string | null {
  try {
    return resolve(dirname(realpathSync(fileURLToPath(import.meta.url))), "../../..");
  } catch {
    return null;
  }
}

const checkoutDir = resolveCheckoutDir();
const stopContextScript = checkoutDir ? join(checkoutDir, "hooks", "stop-context.js") : null;

// session_shutdown reasons: quit and new end the session; fork and resume replace it while the work
// may continue elsewhere, so they must not mark loop or batch state interrupted; reload keeps the
// same session running, so it is skipped.
const SHUTDOWN_CADENCE = new Map([
  ["quit", "session"],
  ["new", "session"],
  ["fork", "turn"],
  ["resume", "turn"],
]);

// In Pi's Bun build process.execPath is the pi binary, which would read the payload as a prompt.
function nodeInterpreter(): string | null {
  if (!process.versions.bun) return process.execPath;
  const name = process.platform === "win32" ? "node.exe" : "node";
  for (const dir of (process.env.PATH ?? "").split(delimiter)) {
    if (dir && existsSync(join(dir, name))) return join(dir, name);
  }
  return null;
}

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
  // A relative import would look beside the link in ~/.pi, where an install predating the helper has
  // none, so load it from the checkout. The catch keeps a load or registration error in the helper
  // from taking down the other handlers.
  if (checkoutDir) {
    try {
      const helper = join(checkoutDir, ".pi", "extensions", "dinostack", "compact-reload.js");
      createRequire(import.meta.url)(helper).registerCompactReload(pi, checkoutDir);
    } catch {}
  }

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

  pi.on("session_shutdown", async (event, ctx) => {
    const cadence = SHUTDOWN_CADENCE.get(String(event?.reason));
    if (!cadence || !stopContextScript || !existsSync(stopContextScript)) return;
    const node = nodeInterpreter();
    if (!node) return;
    const cwd = process.cwd();
    const payload = {
      cwd,
      session_id: sessionIdFromContext(ctx),
      transcript: transcriptFromContext(ctx),
    };

    spawnSync(node, [stopContextScript, `--cadence=${cadence}`], {
      input: JSON.stringify(payload),
      encoding: "utf8",
      stdio: ["pipe", "ignore", "ignore"],
      timeout: 5000,
    });
  });
}
