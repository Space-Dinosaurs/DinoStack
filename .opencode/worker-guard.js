/**
 * Purpose: OpenCode plugin that limits a cross-repo-engineer to its reserved
 *          worktree and keeps every other caller's file tools out of it.
 *
 * Public API: the one plugin function below. OpenCode runs every exported
 *             function as a plugin, so all logic lives in worker-guard-core.mjs.
 *
 * Upstream deps: ./worker-guard-core.mjs.
 *
 * Downstream consumers: .opencode/install.sh links this file into
 *                       ~/.config/opencode/plugins/. It is not in
 *                       .opencode/plugins/, because a chat inside this
 *                       repository would then load it twice and claim twice.
 *
 * Failure modes: if this file does not load, nothing is enforced and
 *                `ds-worker prepare` refuses.
 *
 * Performance: see worker-guard-core.mjs.
 */
import { createGuard } from "./worker-guard-core.mjs"

export const DinoStackWorkerGuard = async ({ client, directory }) => createGuard({ client, directory })
