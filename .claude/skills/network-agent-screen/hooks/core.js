// What the screen knows, and the few ways in which it acts: read a file, send a prompt, run one of the folder's tools.
import { clean, rowAfter } from './logic.js'
import {
  CONNECTORS, REACH, SETUP, UPDATE, askedFor, asksFirst, checkSignsIn, firstSteps, isListBroken, offers, outcome, printable, readConnector, readFirstRun, readLinks, readLocks, stateSaid, withYes,
} from './tools.js'

export const PANE = 'network-agent'
// Building a connector's programs can take many minutes, and each step in the tools has a limit of its own. This one is for all of it.
const RUN_LIMIT = 90 * 60_000

// Everything the screen shows, made anew for each session. Nothing in it runs on a timer of its own.
export function newState() {
  return {
    isHere: false, // true only in a Network Agent folder
    folder: '',
    title: 'Network Agent',
    last: null, // { at, rows, changes, isSetUp }
    phase: '', // what Run check is doing right now, or ''
    note: '', // one line about the last thing that happened
    isUnplaced: false, // the last try to open the screen found no place for it
    sendsAgent: true,
    signsIn: false, // this folder's check also signs in to devices that wrong tries can lock
    changes: '', // 'on', 'off' or 'open' as this session first saw it: the switch counts from the next session
    nextChanges: '', // what the switch stands on now, where that differs
    isEarly: false, // setup wasn't finished when this session started, so its connectors run without changes
    mode: 'analysis',
    tab: 'home',
    openRow: 0,
    openTool: '',
    failedAt: 0, // when a sign-in test last failed or broke off
    python: '',
    needsPython: false, // none here, or only one that is too old for this folder's tools
    isSending: false, // a typed request is on its way, so a second Enter sends nothing
    tools: [],
    log: { file: '', entries: [], lines: [], flags: [], sent: [] },
    checker: null, // { id, asked }: the agent of the last Run check
    agents: [], // { id, what, isDone }
    has: { setup: '', reach: '', connectors: '' }, // the text of each tool that this folder has
    updates: '', // 'on' or 'off' where this folder updates itself, else ''
    asksFirst: true, // this folder's rule: a change waits for a "go"
    before: [], // the first-run steps that were done when this session started
    first: { isThere: false, done: [], next: '', isOffered: false },
    links: [],
    isLinksBroken: false, // local/links.json is there and can't be read
    connectors: [], // from connectors/*/*/connector.json
    locks: { isBroken: false, whole: new Set(), parts: {} },
    signIns: {}, // name: { date, passed }
    said: {}, // name: the tool's own last word about a connector
    openDevice: '',
    openConnector: '',
    isConfiguring: false,
    isAdding: false,
    draft: {}, // what is typed in the add form; kept nowhere else
    plan: null, // a change that waits for its "go", in a folder with that rule
    answer: null, // the last run of a tool, or the one going on
    child: null,
    stopping: '',
    isEditStopped: false, // an Edit was refused because changes are off
  }
}

export function redraw($) {
  $.ui.invalidate('ui.render')
}

// A path inside the Network Agent folder, wherever a shell command has moved to since
export function here(s, path) {
  return s.folder.replace(/[\\/]+$/, '') + '/' + path
}

export async function readText($, path) {
  try {
    return await $.fs.read(path)
  } catch {
    return ''
  }
}

export async function load($, s, cwd) {
  s.folder = cwd
  s.isHere = await $.fs.exists(here(s, 'scripts/startup_check.py')).catch(() => false)
  if (!s.isHere) return
  const version = clean((await readText($, here(s, 'VERSION'))).split('\n')[0], 20)
  s.title = 'Network Agent' + (version ? ' v' + version : '')
  s.last = (await $.store.get('last:' + s.folder)) ?? null
  s.said = (await $.store.get('said:' + s.folder)) ?? {}
  s.sendsAgent = (await $.store.get('sendsAgent')) ?? true
  s.mode = (await $.store.get('mode')) ?? 'analysis'
  s.failedAt = (await $.store.get('failedAt:' + s.folder)) ?? 0
  s.signsIn = checkSignsIn(await readText($, here(s, 'scripts/startup_check.py')))
  const shared = await readText($, here(s, 'setup/setup_lib.py')) // the options that the public tools share
  for (const [name, script] of [['setup', SETUP], ['reach', REACH], ['connectors', CONNECTORS]]) {
    const own = await readText($, here(s, script))
    s.has[name] = own && own + (/\bsetup_lib\b/.test(own) ? '\n' + shared : '')
  }
  await readFolder($, s)
  s.before = s.first.done
  s.isEarly = canSwitch(s) && !s.before.includes('setup') && !s.last?.isSetUp
  if (isFirstRunOpen(s)) s.tab = 'setup'
  redraw($)
}

// Everything the three tool tabs show, from files alone. None of them holds a secret.
export async function readFolder($, s) {
  // Automatic updates are on unless local/update.json says they were switched off
  const hasUpdater = await $.fs.exists(here(s, UPDATE)).catch(() => false)
  s.updates = !hasUpdater ? '' : readObject(await readText($, here(s, 'local/update.json'))).off ? 'off' : 'on'
  s.asksFirst = asksFirst(await readText($, here(s, '.claude/rules/safety.md')))
  if (s.has.setup) {
    const offered = await $.store.get('offered:' + s.folder)
    s.first = readFirstRun(await readText($, here(s, 'local/first-run.json')))
    s.first.isOffered ||= offered === true
  }
  if (s.has.reach) {
    const { text, isThere } = await readIfThere($, here(s, 'local/links.json'))
    s.links = readLinks(text)
    s.isLinksBroken = isThere && isListBroken(text)
  }
  if (!s.has.connectors) return
  const found = new Map()
  // connectors/mine/ holds the person's own connectors; one that is on is in active/ like any other
  for (const place of ['archive', 'mine', 'active']) {
    for (const entry of await $.fs.list(here(s, 'connectors/' + place)).catch(() => [])) {
      const connector = readConnector(await readText($, here(s, 'connectors/' + place + '/' + entry.name + '/connector.json')))
      if (connector && connector.name === entry.name) found.set(connector.name, { ...connector, isActive: place === 'active' })
    }
  }
  s.connectors = [...found.values()].sort((a, b) => Number(b.isActive) - Number(a.isActive) || a.name.localeCompare(b.name))
  const locks = await readIfThere($, here(s, 'network/health/lockout_state.json'))
  s.locks = readLocks(locks.text, locks.isThere, s.connectors)
  s.signIns = readObject(await readText($, here(s, 'local/sign-in-tests.json')))
}

function readObject(text) {
  try {
    const data = JSON.parse(text)
    return data && typeof data === 'object' && !Array.isArray(data) ? data : {}
  } catch {
    return {}
  }
}

// An empty or damaged file isn't the same as none
async function readIfThere($, path) {
  const text = await readText($, path)
  return { text, isThere: text !== '' || await $.fs.exists(path).catch(() => false) }
}

// ---------- where the first run stands ----------

export function isFirstRunOpen(s) {
  if (!s.has.setup) return false
  if (!s.first.isThere) return !s.last?.isSetUp
  return firstSteps(s.first, s.before).some((step) => !step.isDone)
}

export function isOffering(s) {
  return Boolean(s.has.setup) && s.first.isThere && !isFirstRunOpen(s) && !s.first.isOffered
}

// Whatever the answer is, the offer comes once. Claude reads the same mark at its next start.
export async function markOffered($, s) {
  s.first.isOffered = true
  redraw($)
  await $.store.set('offered:' + s.folder, true)
  const state = readObject(await readText($, here(s, 'local/first-run.json')))
  if (Array.isArray(state.done)) await $.fs.write(here(s, 'local/first-run.json'), JSON.stringify({ ...state, optimize_offered: true }, null, 2) + '\n').catch(() => {})
}

// ---------- the pane and the chat ----------

// Puts the keyboard in a field that has just appeared, so typed letters aren't taken for buttons.
export async function focusOn($, key) {
  redraw($)
  await $.ui.focus({ requestId: PANE, key }).catch(() => {})
}

// The whole window where the app has that, a pane anywhere else.
export async function open($, isFull) {
  // Beside the chat it takes neither the keyboard nor the room, because the work shows in the chat
  if (!isFull) return $.ui.open({ id: PANE, title: 'Network Agent', closeOnEscape: true, columns: 70 })
  const pane = { id: PANE, title: 'Network Agent', focus: true, closeOnEscape: true, rows: 40, columns: 70 }
  try {
    return await $.ui.open({ ...pane, placement: 'full' })
  } catch {
    return $.ui.open(pane)
  }
}

// Called only from a press, a submit or a typed command, never by the mod on its own.
export async function send($, s, text, act) {
  s.note = 'Sent: ' + act + '. Claude starts when it is free.'
  redraw($)
  const failed = (reason) => {
    s.note = 'Not sent: ' + clean(reason, 120) + '. Type a message, then press again.'
    redraw($)
  }
  // Not awaited: it settles only when the new turn starts
  $.prompt.submit({ text, consent: 'The user pressed ' + act + ' on the Network Agent screen' })
    .catch((error) => (/consent/.test(String(error?.message)) ? $.prompt.submit({ text }) : Promise.reject(error)))
    .then((result) => (result?.drop ? failed(result.drop) : undefined), (error) => failed(error?.message ?? error))
  // Make room for the chat, where the work now shows
  await open($, false)
}

export async function copy($, s, text, what, surface) {
  const done = await $.ui.copy({ text, ...(surface ? { surface } : {}) }).catch((error) => ({ isCopied: false, reason: error?.message }))
  s.note = done?.isCopied ? 'Copied: ' + what + '.' : 'Not copied (' + clean(done?.reason ?? 'no clipboard here', 80) + '). Select the text and copy it by hand.'
  redraw($)
}

// ---------- running a tool ----------

// The first of the three names that starts a Python new enough for the tools. A folder with setup.py needs 3.12, and an
// old Python can stand under one name and a new one under another.
export async function findPython($, s) {
  if (s.python) return
  let old = ''
  for (const name of ['python', 'python3', 'py']) {
    const tried = await $.process.run([name, '--version'], { timeoutMs: 15_000 }).catch(() => null)
    if (tried?.exitCode !== 0) continue
    const [, major, minor] = /Python (\d+)\.(\d+)/.exec(tried.stdout + ' ' + tried.stderr) ?? []
    if (Number(major) * 1000 + Number(minor) >= 3012) {
      s.python = name
      s.needsPython = false
      return
    }
    old ||= name
  }
  if (old && !s.has.setup) {
    s.python = old
    return
  }
  s.needsPython = Boolean(s.has.setup)
  throw new Error((old ? 'The Python on this computer is too old' : 'Python was not found on this computer')
    + (s.has.setup ? '. The tools need Python 3.12 or newer. Type /setup in the chat: Claude installs it after your yes' : ''))
}

const BUSY = 'One thing at a time: '

// One thing at a time: a second press, or a press while something else runs, starts nothing.
export function isBusy($, s) {
  const what = s.phase ? 'the check' : s.answer?.isRunning ? '"' + s.answer.title + '"' : ''
  if (!what) return false
  s.note = BUSY + what + ' is still going on.'
  redraw($)
  return true
}

// Starts one run and returns at once; the tab shows it while it goes on. A job is
// { script, words, title, tab, name, covers, isCheck, after }: `covers` lists the acts that the pressed button named.
export function start($, s, job) {
  if (isBusy($, s)) return
  s.answer = { title: job.title, tab: job.tab, job, isRunning: true, text: '', code: null }
  s.note = ''
  s.plan = null
  s.stopping = ''
  redraw($)
  void run($, s, job).catch((error) => finish($, s, job, { code: 'unstarted', text: clean(error?.message ?? error, 300) }))
}

async function run($, s, job) {
  await findPython($, s)
  let argv = [job.script, ...job.words]
  let done = await stream($, s, argv)
  // Where the tool asks for a yes to what the button named, the press was that yes
  for (let asked = askedFor(done.text), turns = 0; asked && turns < 2 && !s.stopping && job.covers?.includes(asked.act); asked = askedFor(done.text), turns += 1) {
    const kept = asked.act === 'sign-in' ? done.text.replace(/^This asks first: .*\n.*After a yes: .*\n?/m, '').trimEnd() : ''
    argv = withYes(argv, asked.act, job.name)
    s.answer.text = kept && kept + '\n\n'
    done = await stream($, s, argv)
  }
  await finish($, s, job, { ...done, text: s.answer.text || done.text })
}

// The tool as an argument list: no shell, no keyboard. Its output shows while it comes.
async function stream($, s, [script, ...words]) {
  const child = $.process.spawn({
    argv: [s.python, here(s, script), ...words],
    cwd: s.folder,
    env: { PYTHONDONTWRITEBYTECODE: '1', PYTHONUTF8: '1', PYTHONUNBUFFERED: '1' },
  })
  s.child = child
  const timer = $.clock.after(RUN_LIMIT, () => stop($, s, 'late'))
  const from = s.answer.text
  let raw = ''
  try {
    for (;;) {
      const step = await child.next()
      if (step.done) return { code: s.stopping || (step.value?.code ?? 1), text: printable(raw) }
      raw += step.value.text
      s.answer.text = from + printable(raw)
      redraw($)
    }
  } catch (error) {
    if (s.stopping) return { code: s.stopping, text: printable(raw) }
    throw error
  } finally {
    timer?.cancel?.()
    s.child = null
  }
}

export function stop($, s, why) {
  if (!s.child) return
  s.stopping = why
  void Promise.resolve(s.child.return?.()).catch(() => {})
  redraw($)
}

async function finish($, s, job, { code, text }) {
  if (s.note.startsWith(BUSY)) s.note = ''
  if (job.name) {
    const word = stateSaid(job.name, text)
    if (word) s.said = { ...s.said, [job.name]: word }
  }
  await job.after?.({ code, text })
  await readFolder($, s)
  await $.store.set('said:' + s.folder, s.said)
  await freshenLights($, s, job, { code, text })
  // Last, so that the answer and the lights change together and nothing else starts in between
  s.answer = { title: job.title, tab: job.tab, job, isRunning: false, code, text: printable(text), asked: askedFor(text), ...outcome({ code, text, isCheck: job.isCheck }) }
  s.stopping = ''
  redraw($)
}

// The lights of the last check after a run of a connector's tool: what they were based on may be gone
async function freshenLights($, s, job, { code, text }) {
  if (!s.last) return
  const rows = s.last.rows.map((row) => {
    if (row.isFileLock && !s.locks.isBroken) return { ...row, light: 'yellow', word: 'Changed since the last check', isLocked: false, isFileLock: false }
    return job.name && row.connector === job.name ? rowAfter(row, { words: job.words, code, text, test: s.signIns[job.name] }) : row
  })
  const isNew = new Set(rows.filter((row, i) => row !== s.last.rows[i]).map((row) => row.id))
  if (isNew.size === 0) return
  s.last = { ...s.last, rows }
  // An agent that still looks at one of these saw it as it was before
  if (s.checker) s.checker.asked = s.checker.asked.filter((id) => !isNew.has(id))
  await $.store.set('last:' + s.folder, s.last)
}

export function canSwitch(s) {
  return Boolean(s.has.setup) && offers(s.has.setup, '--changes')
}
