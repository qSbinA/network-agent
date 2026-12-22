// A made-up session for `claude plugin test`: a folder in memory, tools that answer from fixture.js, and a mounted pane.
import { mock } from 'claude-code/testing'
import { CHECK, SAID } from './fixture.js'

export const CWD = '/home/you/my network'
const NOW = Date.UTC(2026, 11, 22, 14, 0)

type Answer = { code: number; text: string }
type Files = Record<string, string>

export async function session($: any, on: any, files: Files, options: {
  answers?: Answer[] | ((words: string[]) => Answer | Promise<Answer>), check?: object, surface?: string, columns?: number, isBare?: boolean,
} = {}) {
  const seen = { tools: [] as string[][], runs: [] as string[][], prompts: [] as any[], copied: [] as string[], agents: 0, focused: [] as string[] }
  const all: Files = { ...files }
  const inside = (path: string) => {
    const at = path.replace(/\\/g, '/').indexOf('/my network/')
    return at < 0 ? '' : path.replace(/\\/g, '/').slice(at + '/my network/'.length)
  }
  let turn = 0
  mock.clock(on, { now: NOW })
  mock.store(on, {})
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  on('command.register', () => ({ value: undefined }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.focus', (_: any, e: any) => { seen.focused.push(e.key); return { value: undefined } })
  on('ui.copy', (_: any, e: any) => { seen.copied.push(e.text); return { value: { isCopied: true } } })
  on('fs.exists', (_: any, e: any) => ({ value: inside(e.path) in all }))
  on('fs.read', (_: any, e: any, next: any) => {
    const path = inside(e.path)
    if (path in all) return { value: all[path] }
    return /network-agent-screen/.test(e.path.replace(/\\/g, '/')) ? next(e) : { deny: 'missing: ' + e.path }
  })
  on('fs.write', (_: any, e: any) => { all[inside(e.path)] = String(e.data ?? e.text ?? e.content); return { value: undefined } })
  on('fs.list', (_: any, e: any) => {
    const folder = inside(e.path + '/')
    const names = [...new Set(Object.keys(all).filter((name) => name.startsWith(folder)).map((name) => name.slice(folder.length).split('/')[0]))]
    return names.length === 0 ? { deny: 'missing' } : { value: names.map((name) => ({ name, kind: folder + name in all ? 'file' : 'directory', size: 1, mtimeMs: 1, isLink: false })) }
  })
  on('process.run', (_: any, e: any) => {
    if (e.argv[1] !== '--version') seen.runs.push([...e.argv])
    const stdout = e.argv[1] === '--version' ? 'Python 3.12' : JSON.stringify({ ...(options.isBare ? CHECK.bare : CHECK.public), ...options.check })
    return { value: { exitCode: 0, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('process.spawn', async function* (_: any, e: any) {
    const words = [...e.argv].slice(2)
    seen.tools.push(words)
    const answer = typeof options.answers === 'function' ? await options.answers(words)
      : (options.answers ?? [SAID.list])[Math.min(turn++, (options.answers ?? [SAID.list]).length - 1)]
    for (const text of answer.text.match(/[\s\S]{1,200}/g) ?? []) yield { stream: 'stdout', text }
    return { value: { code: answer.code, signal: null } }
  })
  on('agent.spawn', () => { seen.agents += 1; return { model: 'm', agentId: 'agent-' + seen.agents } })
  on('prompt.submit', (_: any, e: any) => { seen.prompts.push(e); return { text: e.text } })

  await $.session.start({ cwd: CWD, source: 'startup' })
  const mount = (columns = options.columns ?? 120, surface = options.surface ?? 'terminal') => $.ui.mount({
    plugin: 'network-agent-screen', surface, component: 'Pane', requestId: 'network-agent', viewport: { columns, rows: 50 },
    props: { title: 'Network Agent', isFocused: true, bodyColumns: columns, placement: 'inline', scroll: { offset: 0, bodyRows: 40 }, view: {} },
  })
  const ui = await mount()
  const keys = async (drawing = ui) => (await drawing.findAll({})).map((node: any) => node.key ?? node.props?.key).filter(Boolean) as string[]
  return { ui, seen, files: all, mount, keys }
}
