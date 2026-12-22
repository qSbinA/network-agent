// A small stand-in for Claude Code, so the screen can be tried with plain Node:
//   node --test tests/screen.test.mjs
// It checks behaviour only. `claude plugin test` and a real session are the real proof.
import { readFile, readdir, stat, access, writeFile } from 'node:fs/promises'
import { join, isAbsolute, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

export const ROOT = resolve(fileURLToPath(new URL('..', import.meta.url)))

// The props each element takes, from Claude Code's type file; anything else makes a drawing fail there.
const PROPS = {
  Box: 'key flexDirection flexGrow flexShrink flexWrap alignItems alignSelf justifyContent gap columnGap rowGap width height minWidth minHeight margin marginX marginY marginTop marginBottom marginLeft marginRight padding paddingX paddingY paddingTop paddingBottom paddingLeft paddingRight borderStyle borderColor borderDimColor backgroundColor overflow overflowX overflowY display children',
  Text: 'color backgroundColor dimColor bold italic underline strikethrough inverse wrap maxLines children',
  Button: 'key label hotkey plain dimColor variant autoFocus onPress children',
  Input: 'key label placeholder value submitLabel rows autoFocus onInput onSubmit',
  Select: 'key label options value autoFocus onSelect',
}
const COLORS = ['text', 'inverseText', 'inactive', 'subtle', 'suggestion', 'success', 'error', 'warning', 'claude', 'permission']

function element(type) {
  const allowed = PROPS[type].split(' ')
  return (props = {}) => {
    for (const [name, value] of Object.entries(props)) {
      if (!allowed.includes(name)) throw new Error(type + ' prop "' + name + '" is not allowed')
      if (/color$/i.test(name) && name !== 'dimColor' && !COLORS.includes(value)) throw new Error('unknown color ' + value)
      if (['autoFocus', 'plain'].includes(name) && value !== true) throw new Error(name + ' is true or left out')
    }
    if (type === 'Button' && props.hotkey && !/^[0-9a-z]$/.test(props.hotkey)) throw new Error('hotkey ' + props.hotkey)
    if ((type === 'Input' || type === 'Select') && !props.key) throw new Error('an ' + type + ' needs a key')
    if (type === 'Text' && props.key) throw new Error('a Text takes no key')
    for (const child of props.children ?? []) {
      if (typeof child !== 'string' && !child?.type) throw new Error(type + ' has a child that is no element')
      if (typeof child === 'string' && type === 'Box') throw new Error('a Box takes no bare text')
      if (type === 'Text' && typeof child !== 'string' && child.type !== 'Text') throw new Error('a Text holds text only')
    }
    return { type, props, children: props.children ?? [] }
  }
}
const ELEMENTS = Object.fromEntries(Object.keys(PROPS).map((type) => [type, element(type)]))

export function walk(node, visit) {
  if (!node || typeof node === 'string') return
  visit(node)
  node.children.forEach((child) => walk(child, visit))
}
export function textOf(node) {
  if (typeof node === 'string') return node
  const own = node.children.map(textOf).join(node.type === 'Text' ? '' : ' ')
  return node.type === 'Button' && node.children.length === 0 ? node.props.label : node.type === 'Input' ? node.props.label + ': ' + (node.props.placeholder ?? '') : node.type === 'Select' ? node.props.label + ': ' + node.props.options.map((option) => option.label).join(', ') : own
}

// A child as Claude Code streams it: pieces of text, then how it ended. `return()` kills it, also while a piece is awaited.
// `tool(argv, request, isKilled)` answers { code, text } or throws when the program can't start.
function child(tool, request) {
  let kill
  const killed = new Promise((done) => { kill = done })
  const answer = Promise.resolve().then(() => tool(request.argv, request)).then(({ code, text }) => ({ code, pieces: text.match(/[\s\S]{1,97}/g) ?? [] }))
  answer.catch(() => {})
  let at = 0, isOver = false
  return {
    next: async () => {
      if (isOver) return { done: true, value: undefined }
      const got = await Promise.race([answer, killed])
      if (!got || isOver) return { done: true, value: undefined }
      if (at < got.pieces.length) return { done: false, value: { stream: 'stdout', text: got.pieces[at++] } }
      isOver = true
      return { done: true, value: { code: got.code, signal: null } }
    },
    return: async () => {
      isOver = true
      kill(null)
      return { done: true, value: undefined }
    },
    [Symbol.asyncIterator]() { return this },
  }
}

let copies = 0
export async function start({ cwd, run, tool, now = Date.UTC(2026, 11, 22, 14, 0), store = {}, refuse = {}, missing = [], versions = {}, surface = 'terminal' }) {
  const hooks = []
  const seen = { prompts: [], agents: [], runs: [], tools: [], copied: [], written: [], opens: [], commands: [], logs: [], reads: [], focused: [], redraws: 0 }
  const at = (path) => (isAbsolute(path) ? path : join(cwd, path))
  const clock = { now, timers: [] }
  const $ = {
    plugin: { name: 'network-agent-screen', root: ROOT },
    clock: { now: async () => clock.now, after: (ms, fn) => {
      const timer = { ms, fn, isOn: true, cancel: () => { timer.isOn = false } }
      clock.timers.push(timer)
      return timer
    } },
    fs: {
      exists: async (path) => access(at(path)).then(() => true, () => false),
      read: async (path) => (seen.reads.push(path), readFile(at(path), 'utf8')),
      write: async (path, text) => { seen.written.push(path); await writeFile(at(path), text) },
      list: async (path) => Promise.all((await readdir(at(path), { withFileTypes: true })).map(async (d) => ({
        name: d.name, kind: d.isDirectory() ? 'directory' : 'file', mtimeMs: (await stat(join(at(path), d.name))).mtimeMs }))),
    },
    store: { get: async (key) => structuredClone(store[key]), set: async (key, value) => { store[key] = structuredClone(value) } },
    process: { run: async (argv, init) => {
      if (argv[1] === '--version') return missing.includes(argv[0]) ? Promise.reject(new Error('ENOENT')) : { exitCode: 0, stdout: 'Python ' + (versions[argv[0]] ?? '3.12.10') + '\n', stderr: '' }
      seen.runs.push(argv)
      return run(argv, init)
    }, spawn: (request) => {
      seen.tools.push({ argv: request.argv, request })
      return child(tool, request)
    } },
    agent: { spawn: async (args) => {
      seen.agents.push(args)
      if (refuse.agentType && args.subagentType) return { deny: 'no such agent' }
      return { model: 'm', agentId: 'agent-' + seen.agents.length }
    } },
    prompt: { submit: async (args) => {
      if (refuse.consent && 'consent' in args) throw new Error('prompt.submit does not know "consent"')
      seen.prompts.push(args)
      return refuse.prompt ? { drop: refuse.prompt } : {}
    } },
    command: { register: async (spec) => seen.commands.push(spec) },
    ui: {
      resolve: () => ELEMENTS,
      invalidate: () => { seen.redraws += 1 },
      log: (text) => seen.logs.push(text),
      copy: async (args) => {
        seen.copied.push(args)
        return refuse.copy ? { isCopied: false, reason: refuse.copy } : { isCopied: true }
      },
      focus: async (args) => { seen.focused.push(args.key) },
      open: async (args) => {
        if (refuse.full && 'placement' in args) throw new Error('ui.open does not know "placement"')
        seen.opens.push(args)
        return refuse.open ? { isPlaced: false, reason: refuse.open } : { isPlaced: true }
      },
    },
  }
  copies += 1 // a fresh module each time, as in a new session
  const { register } = await import('../hooks/register.js?' + copies)
  register((name, a, b) => hooks.push({ name, match: b ? a : {}, hook: b ?? a }))
  const fire = async (name, e, last = async () => ({})) => {
    const found = hooks.filter((h) => h.name === name && Object.entries(h.match).every(([k, v]) => e[k] === v))
    return found.reduceRight((next, h) => (event) => h.hook($, event, next), last)(e)
  }
  const draw = (component, columns) => fire('ui.render', { component, surface, requestId: component === 'Pane' ? 'network-agent' : undefined,
    viewport: { columns, rows: 50, isFullscreen: true }, props: { bodyColumns: columns, placement: 'dock' } }, async () => null)
  const find = async (key, columns = 120, component = 'Pane') => {
    let hit
    walk(await draw(component, columns), (node) => { if (node.props.key === key) hit = node })
    if (!hit) throw new Error('nothing on the screen has the key ' + key)
    return hit
  }
  const settle = () => new Promise((done) => setTimeout(done, 5))
  // Until the tool that runs has ended and its answer is on the screen
  const ended = async () => {
    for (let i = 0; i < 4000; i += 1) {
      await settle()
      let isRunning = false
      walk(await draw('Pane', 120), (node) => { if (node.props.key === 'answer-stop') isRunning = true })
      if (!isRunning) return
    }
    throw new Error('the tool did not end')
  }
  await fire('session.start', { cwd })
  return {
    seen, store, clock, fire, draw, find, settle, ended,
    press: async (key, columns, component) => { await (await find(key, columns, component)).props.onPress({ surface }); await settle() },
    submit: async (key, text) => { await (await find(key)).props.onSubmit(text, { surface }); await settle() },
    type: async (key, text) => { await (await find(key)).props.onInput(text, { surface }) },
    pick: async (key, value) => {
      const { options, onSelect } = (await find(key)).props
      if (!options.some((option) => option.value === value)) throw new Error('no option ' + value)
      await onSelect(value, { surface })
      await settle()
    },
    keys: async (columns = 120, component = 'Pane') => {
      const keys = []
      walk(await draw(component, columns), (node) => { if (node.props.key) keys.push(node.props.key) })
      return keys
    },
    text: async (columns = 120, component = 'Pane') => textOf(await draw(component, columns)),
  }
}
