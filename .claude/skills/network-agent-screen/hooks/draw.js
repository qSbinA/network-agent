// Small helpers for drawing, and the box that shows what a tool said.
import { actionPrompt } from './logic.js'
import { canSwitch, copy, isBusy, redraw, send, start, stop } from './core.js'
import { switchChanges } from './check.js'
import { CONNECTORS, REACH, SETUP, answerPrompt, isForClaude, lastStep, ownLine, publicKey, stillNeeded, withYes } from './tools.js'

export const COLOR = { green: 'success', yellow: 'warning', red: 'error' }

export function kit($, s, e) {
  const { Box, Text, Button, Input, Select } = $.ui.resolve(e)
  const width = Math.max(24, e.props.bodyColumns)
  const line = (text, props = {}) => Text({ ...props, children: [text] })
  const dim = (text) => line(text, { dimColor: true })
  const head = (text) => Box({ marginTop: 1, children: [line(text, { bold: true })] })
  const column = (children, props = {}) => Box({ flexDirection: 'column', ...props, children })
  const buttons = (children) => Box({ flexDirection: 'row', columnGap: 2, flexWrap: 'wrap', children })
  // A line that has a name of its own, so a test can find it
  const named = (key, children, props = {}) => column(children, { key, ...props })
  const button = (key, label, onPress, props = {}) => Button({ key, label, onPress, ...props })
  const light = (color, text) => Box({ flexDirection: 'row', children: [Box({ width: 2, flexShrink: 0, children: [line('●', { color: COLOR[color] })] }), line(text, { wrap: 'wrap' })] })

  // One entry of a list. VS Code draws the label alone, so the light's name is in it.
  const entry = (key, name, light, word, nameWidth, onPress) => Button({
    key,
    label: name + ': ' + light + ', ' + word,
    plain: true,
    onPress,
    children: [Box({
      flexDirection: 'row',
      children: [
        Box({ width: 2, flexShrink: 0, children: [line('●', { color: COLOR[light] })] }),
        Box({ width: nameWidth, flexShrink: 0, paddingRight: 1, children: [line(name, { wrap: 'truncate' })] }),
        line(word, { dimColor: true, wrap: 'truncate' }),
      ],
    })],
  })
  const nameWidth = (names, room = width) => Math.min(room < 60 ? 20 : room < 100 ? 32 : 42, Math.max(12, ...names.map((name) => name.length + 1)))
  return { s, Box, Text, Button, Input, Select, width, line, dim, head, column, buttons, named, button, light, entry, nameWidth, surface: e.surface }
}

const TERMINAL = 'Your own terminal is a separate window, not this chat. On Windows press Start, type PowerShell and press Enter. On a Mac press Cmd and Space, type Terminal and press Enter. A password that you type there stays invisible.'

// Claude Code draws 100,000 characters at most, and drops the buttons that come after them
const DRAWN = 60_000

// The text of a tool with a copy button on the key and on each line for the person's own terminal. `seen` counts them.
function answerText($, k, text, seen) {
  const { s, line, buttons, button } = k
  const parts = []
  let plain = [], isDim = false
  const flush = () => {
    if (plain.length > 0) parts.push(line(plain.join('\n'), { wrap: 'wrap', dimColor: isDim }))
    plain = []
  }
  for (const row of text.split('\n')) {
    const own = ownLine(row, s.folder, !s.has.setup)
    const key = !seen.hasKey && s.answer.job.script === REACH ? publicKey(row) : ''
    if (isForClaude(row) !== isDim) {
      flush()
      isDim = !isDim
    }
    plain.push(row)
    if (!own && !key) continue
    flush()
    if (own) {
      seen.lines += 1
      const n = seen.lines
      parts.push(buttons([button('copy-line-' + n, n > 1 ? 'Copy line ' + n : 'Copy this line', (press) => copy($, s, own, 'the line for your own terminal', press?.surface))]))
    } else {
      seen.hasKey = true
      parts.push(buttons([button('copy-key', 'Copy the key', (press) => copy($, s, key, 'the key', press?.surface))]))
    }
  }
  flush()
  return parts
}

// What the last run of a tool said, in full. Of a long answer of setup.py the step for the person comes first, with the
// buttons, and what it said before that comes below them.
export function answerBox($, k, tab) {
  const { s, line, dim, column, buttons, named, button, light } = k
  const answer = s.answer
  if (!answer || answer.tab !== tab) return []
  if (answer.isRunning) {
    const latest = answer.text.split('\n').filter((text) => text.trim()).slice(-6)
    return [named('answer', [
      line(answer.title, { bold: true }),
      light('yellow', s.stopping ? 'Stopping' : 'Working. Installing programs can take many minutes.'),
      ...latest.map((text) => dim(text)),
      buttons([button('answer-stop', 'Stop it', () => stop($, s, 'stopped'))]),
    ], { borderStyle: 'round', borderColor: COLOR.yellow, paddingX: 1, marginTop: 1 })]
  }

  const { code, asked, job } = answer
  const isCut = answer.text.length > DRAWN
  const text = isCut ? answer.text.slice(-DRAWN).replace(/^[^\n]*\n/, '') : answer.text
  const { step, before } = job.script === SETUP && (code === 0 || code === 3) ? lastStep(text) : { step: text, before: '' }
  const seen = { lines: 0, hasKey: false }
  const parts = answerText($, k, step, seen)
  const hasLine = seen.lines > 0
  const earlier = before ? answerText($, k, before, seen) : []

  const needs = job.isCheck || code === 3 ? stillNeeded(step) : []
  // Not the line that setup.py always prints, "Changes are off. To change that: ..."
  const isOff = canSwitch(s) && /^Changes are off(?: until [^,\n]*)?, so /m.test(answer.text)
  const again = () => start($, s, job)
  const yes = () => {
    const [script, ...words] = withYes([job.script, ...job.words], asked.act, job.name)
    start($, s, { ...job, script, words, covers: [] })
  }
  // One --yes covers both questions of a tool, so the button names both where both can come
  const install = job.canLock ? 'Yes: install, then sign in once' : 'Yes: install the software'
  const cutNote = named('answer-cut', [dim('It said more than this screen can show. The start is left out.')])
  return [named('answer', [
    line(answer.title, { bold: true }),
    light(answer.light, answer.word),
    ...(needs.length > 0 ? [named('setup-needs', [line('Still missing:'), ...needs.map((text) => line('- ' + text, { wrap: 'wrap' }))], { marginTop: 1 })] : []),
    ...(code === 4 ? [named('answer-stopped', [line('Nothing was sent to it. If you reset or replaced this device, remove it here and add it again. If not, something else may answer at its address: leave it alone.', { wrap: 'wrap' })])] : []),
    ...(isCut && !before ? [cutNote] : []),
    ...(step.trim() ? [column(parts, { marginTop: 1 })] : []),
    ...(hasLine && code !== 0 ? [named('answer-how', [line(TERMINAL, { dimColor: true, wrap: 'wrap' })], { marginTop: 1 })] : []),
    ...(/appear in a new session/.test(answer.text) ? [named('answer-new-session', [line('Next: close this session and start a new one in this folder. Approve the connector when Claude Code asks.', { wrap: 'wrap' })], { marginTop: 1 })] : []),
    ...(job.script === CONNECTORS && / is on already; nothing changed/.test(answer.text) ? [named('answer-on-already', [line('If Claude doesn\'t have its tools yet, start a new session in this folder and approve it when Claude Code asks.', { wrap: 'wrap' })], { marginTop: 1 })] : []),
    buttons([
      ...(asked ? [button('answer-yes', asked.act === 'install' ? install : asked.act === 'sign-in' ? 'Yes, test: wrong tries can lock' : 'Yes, do that', yes, { variant: 'primary' })] : []),
      ...(code === 3 && !asked && !isOff ? [button('answer-again', 'I did it, go on', again, { variant: 'primary' })] : []),
      ...(isOff && s.nextChanges !== 'on' ? [button('answer-switch', 'Switch changes on (next session)', () => switchChanges($, s, 'on', tab))] : []),
      ...(code === 'unstarted' && s.needsPython ? [button('answer-python', 'Let Claude help with Python', () => send($, s, actionPrompt({ label: 'Let Claude help with Python' }, 'setup'), 'Let Claude help with Python'), { variant: 'primary' })] : []),
      ...(code === 0 || (job.isCheck && code === 1) ? [] : [button('answer-ask', 'Ask Claude about this', () => send($, s, answerPrompt(answer.title, answer.word, answer.text), answer.title))]),
      button('answer-close', 'Close', () => {
        s.answer = null
        redraw($)
      }),
    ]),
    ...(earlier.length > 0 ? [named('answer-before', [line('Before that, it said:', { bold: true }), ...(isCut ? [cutNote] : []), ...earlier], { marginTop: 1 })] : []),
  ], { borderStyle: 'round', borderColor: COLOR[answer.light], paddingX: 1, marginTop: 1 })]
}

// In a folder whose rule is "show it, then wait for a go", a change on a device is shown first.
export function change($, k, plan, job) {
  const { s } = k
  if (isBusy($, s)) return
  if (!s.asksFirst) return start($, s, job)
  s.plan = { ...plan, job }
  redraw($)
}

export function planBox($, k, tab) {
  const { s, line, named, buttons, button } = k
  if (!s.plan || s.plan.job.tab !== tab) return []
  return [named('plan', [
    line(s.plan.job.title, { bold: true }),
    line('Before: ' + s.plan.before, { wrap: 'wrap' }),
    line('After: ' + s.plan.after, { wrap: 'wrap' }),
    line('What could break: ' + s.plan.risk, { wrap: 'wrap' }),
    line('To undo it: ' + s.plan.undo, { wrap: 'wrap' }),
    buttons([
      button('plan-go', 'Go', () => start($, s, s.plan.job), { variant: 'primary' }),
      button('plan-cancel', 'Leave it', () => {
        s.plan = null
        redraw($)
      }),
    ]),
  ], { borderStyle: 'round', borderColor: 'suggestion', paddingX: 1, marginTop: 1 })]
}
