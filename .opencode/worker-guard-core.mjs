/**
 * Purpose: Translate OpenCode plugin events into hooks/worker-guard.py calls
 *          and refuse tool calls by throwing.
 *
 * Public API: createGuard({client, directory, readRow, script, limit}) returns
 *             the OpenCode hooks; targets(tool, args) lists the files a call
 *             names; reservationsExist(readRow) decides whether to run the
 *             command for an ordinary caller. readRow, script and limit are
 *             parameters for tests.
 *
 * Upstream deps: Node built-ins, bun:sqlite inside OpenCode, python3 and
 *                hooks/worker-guard.py of the same checkout.
 *
 * Downstream consumers: .opencode/worker-guard.js,
 *                       hooks/tests/test-opencode-worker-guard.js,
 *                       bin/tests/test_worker_guard.py.
 *
 * Failure modes: without a verdict, a launch and a worker's call are refused
 *                and any other call goes ahead. OpenCode sets no time limit on
 *                a hook, so the command is killed after 18 seconds.
 *
 * Performance: an ordinary file write costs one read-only SQLite query, and
 *              starts Python only while a reservation exists.
 */
import { spawn } from "node:child_process"
import { lstatSync } from "node:fs"
import { homedir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"

const SCHEMA = 1
const ROLE = "cross-repo-engineer"
const PREFIX = /^Work only in the pre-created worktree [^\n]+\nDinoStack dispatch \S+ task /
const WRITES = ["write", "edit", "apply_patch"]
const WORKER_TOOLS = ["read", "grep", "glob", "bash", "todowrite", ...WRITES]
const SCRIPT = fileURLToPath(new URL("../hooks/worker-guard.py", import.meta.url))

// Worker session ID to its launching session ID. It outlives a plugin reload, so a worker stays a worker.
const workers = new Map()
const links = new Map()

/** The outcome of one worker's first link attempt. A background launch returns before the attempt ends. */
function linkOf(id) {
  if (!links.has(id)) {
    let settle
    const linked = new Promise((resolve) => (settle = resolve))
    links.set(id, { linked, settle })
  }
  return links.get(id)
}

const isRole = (value) =>
  typeof value === "string" && value.replace(/[\W_]/g, "").toLowerCase() === ROLE.replaceAll("-", "")

// OpenCode writes a lone surrogate as U+FFFD, so check that name.
const written = (name) => (typeof name === "string" ? name.toWellFormed() : name)

export function targets(tool, args) {
  if (tool !== "apply_patch") return [written(args.filePath)]
  if (typeof args.patchText !== "string") return []
  return args.patchText
    .split("\n")
    .map((line) => line.match(/^\*\*\* (?:Add File|Delete File|Update File|Move to):(.*)$/s)?.[1].trim())
    .filter((name) => name !== undefined)
    .map(written)
}

async function readStoreRow(path) {
  const { Database } = await import("bun:sqlite")
  const db = new Database(path, { readonly: true })
  try {
    return db.query("SELECT 1 FROM reservations LIMIT 1").get()
  } finally {
    db.close()
  }
}

export async function reservationsExist(readRow = readStoreRow) {
  const path = join(process.env.HOME || homedir(), ".agentic/workers/reservations.sqlite3")
  try {
    lstatSync(path)
    return Boolean(await readRow(path))
  } catch (error) {
    // An unreadable store counts as holding a reservation, so the command decides.
    return error.code !== "ENOENT"
  }
}

function decide(script, limit, event) {
  return new Promise((resolve) => {
    const child = spawn("python3", [script], { stdio: ["pipe", "pipe", "ignore"] })
    let output = ""
    const finish = (verdict) => {
      clearTimeout(timer)
      resolve(verdict)
    }
    const timer = setTimeout(() => {
      child.kill("SIGKILL")
      finish(null)
    }, limit)
    child.on("error", () => finish(null))
    child.on("close", () => finish(null))
    child.stdin.on("error", () => {})
    child.stdout.on("data", (chunk) => {
      output += chunk
      if (!output.includes("\n")) return
      try {
        const verdict = JSON.parse(output.split("\n", 1)[0])
        finish(verdict?.allow === true || (verdict?.allow === false && verdict.reason) ? verdict : null)
      } catch {
        finish(null)
      }
    })
    child.stdin.end(JSON.stringify(event))
  })
}

export function createGuard({ client, directory, readRow, script = SCRIPT, limit = 18000 }) {
  const NO_VERDICT = { allow: false, reason: "the DinoStack reservation check gave no answer. Report to the conductor." }
  const ask = (event) => decide(script, limit, { harness: "opencode", message: null, targets: [], cwd: directory, ...event }).catch(() => null)

  async function parentOf(id) {
    const { data } = await client.session.get({ path: { id } })
    if (data?.id !== id) throw new Error("unknown session")
    return data.parentID ?? null
  }

  async function wasLinked(id) {
    let timer
    const late = new Promise((resolve) => (timer = setTimeout(resolve, 2 * limit, false)))
    const result = await Promise.race([linkOf(id).linked, late])
    clearTimeout(timer)
    return result
  }

  const isMainChat = (id) => parentOf(id).then((parent) => parent === null, () => false)

  async function launch(session, args) {
    const refuse = (reason) => {
      throw new Error(`${ROLE} launch refused: ${reason}`)
    }
    if (args.subagent_type !== ROLE) refuse(`use the exact subagent_type '${ROLE}'.`)
    if (args.task_id) refuse("a reserved worker needs a new session; send the call without task_id.")
    if (!(await isMainChat(session))) refuse("only the main chat can launch a reserved worker.")
    const verdict = (await ask({ phase: "launch", session, agent: null, worker: true, message: args.prompt })) ?? NO_VERDICT
    if (!verdict.allow) refuse(verdict.conductor_reason ?? verdict.reason)
  }

  async function workerCall(tool, id, args) {
    const refuse = (reason) => {
      throw new Error(`${ROLE} ${tool} refused: ${reason}`)
    }
    if (!WORKER_TOOLS.includes(tool)) refuse(`this worker may use only ${WORKER_TOOLS.join(", ")}.`)
    if (!WRITES.includes(tool)) return
    const event = { phase: "write", session: workers.get(id), agent: id, worker: true, targets: targets(tool, args) }
    const verdict = (await ask(event)) ?? NO_VERDICT
    if (!verdict.allow) refuse(verdict.reason)
  }

  return {
    "shell.env": async ({ sessionID }, output) => {
      if (!sessionID) return
      output.env.DINOSTACK_OPENCODE_SESSION = sessionID
      output.env.DINOSTACK_OPENCODE_GUARD = `${SCHEMA}:${sessionID}:${process.pid}`
    },

    "chat.message": async ({ sessionID }, output) => {
      if (!isRole(output.message.agent)) return
      if (!workers.has(sessionID)) workers.set(sessionID, null)
      let linked = false
      try {
        const session = await parentOf(sessionID)
        workers.set(sessionID, session)
        const message = output.parts.find((part) => part.type === "text")?.text
        if (!PREFIX.test(message ?? "")) return
        const verdict = await ask({ phase: "link", session, agent: sessionID, worker: true, message })
        linked = verdict?.allow === true
      } catch {
        // The session is already marked, so its writes are refused.
      } finally {
        linkOf(sessionID).settle(linked)
      }
    },

    "tool.execute.before": async ({ tool, sessionID }, output) => {
      const args = output.args ?? {}
      if (workers.has(sessionID)) return workerCall(tool, sessionID, args)
      if (tool === "task") {
        if (isRole(args.subagent_type) || PREFIX.test(args.prompt ?? "")) await launch(sessionID, args)
        return
      }
      if (!WRITES.includes(tool) || !(await reservationsExist(readRow))) return
      const event = { phase: "write", session: null, agent: sessionID, worker: false, targets: targets(tool, args) }
      const verdict = await ask(event)
      if (!verdict || verdict.allow) return
      throw new Error((await isMainChat(sessionID)) ? verdict.conductor_reason : verdict.reason)
    },

    "tool.execute.after": async ({ tool, args }, output) => {
      if (tool !== "task" || !isRole(args?.subagent_type) || !output) return
      const child = output.metadata?.sessionId
      if (child && (await wasLinked(child))) return
      output.output +=
        `\nThis ${ROLE} was not linked to its reservation, so its file tools stayed refused. ` +
        "Stop it if it is still running, run ds-worker release with its dispatch ID, then prepare and launch again."
    },
  }
}
