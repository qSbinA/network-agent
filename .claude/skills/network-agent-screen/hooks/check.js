// Run check: the folder's startup check first, then one agent that only looks at what is still open.
import {
  agentPrompt, applyLocks, applyVerdicts, clean, forAgent, guardReads, keepFailures, keepHeld, mayTestSignIns, readCheck,
} from './logic.js'
import { findPython, here, isBusy, readFolder, readText, redraw, start } from './core.js'
import { SETUP, keepsParts } from './tools.js'

// Finds Python first and then runs the check once: a second run would sign in to every device again.
async function runScript($, s, args) {
  await findPython($, s)
  const run = await $.process.run([s.python, here(s, 'scripts/startup_check.py'), ...args], { cwd: s.folder, timeoutMs: 100_000, stdin: '', env: { PYTHONDONTWRITEBYTECODE: '1' } })
  if (!run.stdout.includes('{')) throw new Error(clean(run.stdout || run.stderr, 140) || 'it ended with code ' + run.exitCode)
  return run.stdout
}

// What the first look finds counts for this session. A later one that differs was switched since, and counts from the next.
function noteChanges(s, now) {
  if (!s.changes) s.changes = s.isEarly && now === 'on' ? 'off' : now || 'none'
  s.nextChanges = ['on', 'off'].includes(now) && now !== s.changes ? now : ''
}

// A quick look at the switch, for a press on Edit or on the switch before any check. It signs in nowhere. The caller has
// asked isBusy; while this looks, the screen says so and other presses start nothing.
export async function seeChanges($, s) {
  if (s.changes) return
  s.phase = 'Looking whether Claude may change things'
  redraw($)
  try {
    noteChanges(s, readCheck(await runScript($, s, ['--json']), await $.clock.now()).changes)
  } catch {
    s.changes = '' // Claude still sees the startup table, and modes/edit.md says what to do
  }
  s.phase = ''
  redraw($)
}

// The switch for changes. The button said what it does, so its press is the yes that the tool wants. What holds for this
// session is looked up first: once the tool has run, nothing says any more how it stood.
export async function switchChanges($, s, to, tab) {
  if (isBusy($, s)) return
  await seeChanges($, s)
  start($, s, {
    script: SETUP, words: ['--changes', to, ...(to === 'on' ? ['--yes'] : [])], title: 'Switch changes ' + to, tab,
    after: ({ code, text }) => {
      if (code !== 0) return
      if (!s.changes) s.changes = / already\b/.test(text) ? to : to === 'on' ? 'off' : 'on'
      s.nextChanges = to === s.changes ? '' : to
      s.note = s.nextChanges ? 'Changes are ' + to + ' from the next session on. Only the Devices tab follows at once.' : 'Changes are ' + to + ', as they are in this session.'
    },
  })
}

export async function runCheck($, s) {
  if (isBusy($, s)) return
  s.phase = 'Checking every connection'
  s.note = ''
  s.checker = null
  const isDeep = mayTestSignIns(s.failedAt, await $.clock.now())
  s.phase = isDeep ? 'Checking every connection, and ' + (s.signsIn ? 'signing in once to devices, some of which can lock' : 'the sign-ins that wrong tries can\'t lock') : 'Checking every connection. Sign-ins wait half an hour after a refused one'
  redraw($)
  let isBroken = isDeep
  try {
    const result = readCheck(await runScript($, s, isDeep ? ['--json', '--login'] : ['--json']), await $.clock.now())
    noteChanges(s, result.changes)
    await readFolder($, s)
    isBroken = isDeep && result.rows.some((row) => row.didSignInFail)
    const known = keepHeld(guardReads(isDeep ? result : keepFailures(result, s.last), s.connectors), s.last)
    s.last = lockAll(s, applyLocks(known, await readText($, here(s, 'network/health/lockout_state.json')), (name) => keepsParts(s.connectors, name)))
    await $.store.set('last:' + s.folder, s.last)
    // The check is newer than what the connectors' own tool said before
    s.said = {}
    await $.store.set('said:' + s.folder, s.said)
    const asked = forAgent(s.last.rows)
    s.note = asked.length === 0 ? 'Nothing left to look into.' : ''
    if (asked.length > 0 && s.sendsAgent) await sendAgent($, s, asked)
    if (!s.last.isSetUp) s.note = (s.has.setup ? 'Not set up yet. The Setup tab has the next step. ' : 'Not set up yet. Start /setup from All tools. ') + (asked.length > 0 ? s.note : '')
  } catch (error) {
    s.note = 'The check did not run: ' + clean(error?.message ?? error, 160)
  }
  if (isBroken && s.python) {
    s.failedAt = await $.clock.now()
    await $.store.set('failedAt:' + s.folder, s.failedAt)
  }
  s.phase = ''
  redraw($)
}

// While the file with the locks can't be read, each connector that keeps a lock stops before it signs in
function lockAll(s, result) {
  if (!s.locks.isBroken) return result
  const names = new Set(s.connectors.filter((connector) => connector.isActive && connector.canLock).map((connector) => connector.name))
  return { ...result, rows: result.rows.map((row) => (names.has(row.connector) && !row.off
    ? { ...row, light: 'red', word: 'The file with the locks is damaged', isLocked: true, isFileLock: true, mayRead: false } : row)) }
}

async function sendAgent($, s, asked) {
  const job = { prompt: agentPrompt(asked), description: 'Check ' + asked.length + (asked.length === 1 ? ' connection' : ' connections') }
  let started = await $.agent.spawn({ ...job, subagentType: 'network-diagnostician' }).catch((error) => ({ deny: String(error?.message ?? error) }))
  if (!started.agentId) started = await $.agent.spawn(job).catch((error) => ({ deny: String(error?.message ?? error) }))
  if (!started.agentId) {
    s.note = 'The agent did not start: ' + clean(started.deny, 120)
    return
  }
  s.checker = { id: started.agentId, asked: asked.map((row) => row.id) }
  addAgent(s, started.agentId, job.description)
  s.note = 'An agent is looking into ' + asked.length + (asked.length === 1 ? ' connection.' : ' connections.')
}

export function addAgent(s, id, what) {
  if (!id || s.agents.some((agent) => agent.id === id)) return
  s.agents = [...s.agents, { id, what: clean(what, 60) || 'Agent', isDone: false }].slice(-8)
}

// An agent has ended. When it is the check's own, its lines go into the lights.
export async function agentDone($, s, id, answer) {
  if (s.checker?.id !== id && !s.agents.some((agent) => agent.id === id)) return
  s.agents = s.agents.map((agent) => (agent.id === id ? { ...agent, isDone: true } : agent))
  if (s.checker?.id === id && s.last) {
    const { result, answered } = applyVerdicts(s.last, answer, s.checker.asked)
    const missing = s.checker.asked.length - answered
    s.checker = null
    s.last = result
    s.note = answered === 0 ? 'The agent ended without a clear answer. Its report is in the chat.'
      : 'The agent checked ' + answered + (answered === 1 ? ' connection' : ' connections') + (missing > 0 ? ' and gave no answer on ' + missing + '.' : '.')
    await $.store.set('last:' + s.folder, s.last)
  }
  redraw($)
}
