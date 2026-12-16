// CommonJS so both Pi (jiti, via index.ts) and plain Node 20 tests can load it.
const { spawnSync } = require("node:child_process");
const { join } = require("node:path");

function registerCompactReload(pi, repoDir, spawn = spawnSync) {
  const script = join(repoDir, "hooks", "compact-skill-reload.py");
  pi.on("session_compact", async () => {
    const result = spawn("python3", [script, "pi"], {
      input: JSON.stringify({ hook_event_name: "PostCompact", cwd: process.cwd() }),
      encoding: "utf8",
      stdio: ["pipe", "pipe", "ignore"],
      timeout: 5000,
    });
    const content = result && result.status === 0 && typeof result.stdout === "string" ? result.stdout.trim() : "";
    if (!content) return;
    // triggerTurn left unset: steer reaches the next LLM call mid-turn, and an idle session only stores it.
    pi.sendMessage({ customType: "dinostack-compact-reload", content, display: false }, { deliverAs: "steer" });
  });
}

exports.registerCompactReload = registerCompactReload;
