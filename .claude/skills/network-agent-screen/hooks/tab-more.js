// The two tabs that were here first: All tools and Log.
import { directCommands, flagged, lastEntries, lastLines, readFrontmatter, readWorkflow, sentCommands, toolPrompt } from './logic.js'
import { focusOn, here, readText, redraw, send } from './core.js'
import { COLOR } from './draw.js'

// Read from the folder each time, so a command added later is on the screen by itself.
export async function readTools($, s) {
  const found = []
  for (const entry of await $.fs.list(here(s, '.claude/commands')).catch(() => [])) {
    if (!entry.name.endsWith('.md')) continue
    const path = '.claude/commands/' + entry.name
    found.push({ ...readFrontmatter(await readText($, here(s, path)), entry.name.slice(0, -3)), name: entry.name.slice(0, -3), kind: 'command', path })
  }
  for (const entry of await $.fs.list(here(s, '.claude/skills')).catch(() => [])) {
    const path = '.claude/skills/' + entry.name + '/SKILL.md'
    const text = await readText($, here(s, path))
    if (text) found.push({ ...readFrontmatter(text, entry.name), kind: 'skill', path })
  }
  for (const entry of await $.fs.list(here(s, '.claude/workflows')).catch(() => [])) {
    if (!/\.m?js$/.test(entry.name)) continue
    const path = '.claude/workflows/' + entry.name
    found.push({ ...readWorkflow(await readText($, here(s, path)), entry.name.replace(/\.m?js$/, '')), kind: 'workflow', path })
  }
  return found.sort((a, b) => a.kind.localeCompare(b.kind) || a.name.localeCompare(b.name))
}

export async function readLog($, s) {
  const files = (await $.fs.list(here(s, 'network/changelog')).catch(() => [])).filter((entry) => entry.name.endsWith('.md'))
  const newest = files.sort((a, b) => b.mtimeMs - a.mtimeMs)[0]
  // Each edition keeps this file in its own place
  const warnings = await readText($, here(s, 'network/audit/hook_warnings.log')) + '\n' + await readText($, here(s, 'local/logs/hook_warnings.log'))
  const text = newest ? await readText($, here(s, 'network/changelog/' + newest.name)) : ''
  const entries = lastEntries(text, 6)
  const sent = s.has.reach ? [...sentCommands(await readText($, here(s, 'local/logs/reach.jsonl')), 8), ...directCommands(await readText($, here(s, 'local/logs/mutations.jsonl')), 8)] : []
  return {
    file: newest ? newest.name : '',
    entries,
    lines: entries.length > 0 ? [] : lastLines(text, 14),
    flags: flagged(warnings, 5),
    // Each line starts with its time, so both logs go together in order
    sent: sent.sort((a, b) => a.slice(0, 16).localeCompare(b.slice(0, 16))).slice(-8),
  }
}

export function toolsTab($, k) {
  const { s, Input, line, dim, head, column, button } = k
  return column([
    head('Every command, skill and workflow in this folder'),
    line('Press one to read what it does. It starts when you press Enter in its field.', { dimColor: true, wrap: 'wrap' }),
    ...(s.tools.length === 0 ? [dim('None found.')] : []),
    ...s.tools.flatMap((tool) => {
      const id = tool.kind + '-' + tool.name
      const isOpen = s.openTool === id
      return [
        button('tool-' + id, (tool.kind === 'command' ? '/' : '') + tool.name, () => {
          s.openTool = isOpen ? '' : id
          return isOpen ? redraw($) : focusOn($, 'args-' + id)
        }),
        column([
          line(tool.description || 'No description.', { dimColor: !isOpen, wrap: isOpen ? 'wrap' : 'truncate' }),
          ...(isOpen ? [Input({
            key: 'args-' + id,
            label: 'Add',
            placeholder: tool.hint || 'nothing needed, press Enter to start',
            value: '',
            submitLabel: 'start',
            onSubmit: (value) => send($, s, toolPrompt(tool, value), tool.name),
          })] : []),
        ], { paddingLeft: 2 }),
      ]
    }),
  ])
}

export function logTab($, k, pressAction) {
  const { s, line, dim, head, column, named, buttons, button } = k
  const { file, entries, lines, flags, sent } = s.log
  const undo = { label: 'Undo a change', commands: ['rollback'],
    text: 'Show me the last changes from network/changelog/ and the saved settings that can bring each one back, and ask me which one to undo. Then follow this folder\'s own rule for changes (.claude/rules/safety.md).' }
  return column([
    head(file ? 'Last changes, from ' + file : 'Last changes'),
    named('log-changes', entries.length > 0
      ? entries.map(({ title, text }) => column([line(title, { bold: true, wrap: 'wrap' }), ...(text ? [column([line(text, { wrap: 'wrap' })], { paddingLeft: 2 })] : [])]))
      : lines.length === 0 ? [dim('Nothing written down yet.')] : lines.map((text) => line(text, { wrap: 'wrap' }))),
    buttons([button('log-undo', 'Undo a change', () => pressAction(undo))]),
    head('Flagged actions, logged and not blocked'),
    named('log-flags', flags.length === 0 ? [dim('None.')] : flags.map((text) => line(text, { color: COLOR.yellow, wrap: 'wrap' }))),
    ...(s.has.reach ? [
      head('Last commands that Claude ran on devices'),
      named('log-sent', sent.length === 0 ? [dim('None.')] : sent.map((text) => line(text, { wrap: 'wrap' }))),
    ] : []),
  ])
}
