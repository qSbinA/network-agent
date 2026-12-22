// The Home tab: the lights, the quick buttons and the four work modes.
import { ACTIONS, MODES, bar, clockTime, count, headline, modePrompt, rowPrompt } from './logic.js'
import { canSwitch, focusOn, isBusy, readFolder, readText, redraw, send } from './core.js'
import { runCheck, seeChanges, switchChanges } from './check.js'
import { COLOR } from './draw.js'
import { optimizeOffer } from './tab-setup.js'
import { keyWords } from './tools.js'

// One Enter sends one request, also while the first is still looking whether changes are on
async function startMode($, s, text) {
  if (s.isSending) return
  s.isSending = true
  try {
    await sendMode($, s, text)
  } finally {
    s.isSending = false
  }
}

async function sendMode($, s, text) {
  const picked = MODES.find((m) => m.id === s.mode)
  s.isEditStopped = false
  if (picked.needsText && !text.trim()) {
    s.note = 'Type what you want first, then press Enter.'
    return focusOn($, 'ask-' + s.mode)
  }
  if (picked.id === 'edit') {
    if (!s.changes && isBusy($, s)) return
    await seeChanges($, s)
    if (s.changes === 'off' || s.changes === 'open') {
      s.isEditStopped = true
      s.note = s.isEarly && s.nextChanges === 'on' ? 'Not sent: setup wasn\'t finished when this session started. Finish it on the Setup tab, then start a new session.' : 'Not sent: ' + (s.changes === 'off' ? 'changes are switched off in this session.' : 'you haven\'t said yet whether Claude may change things, so changes are off in this session.')
        + ' ' + (s.nextChanges === 'on' ? 'They are on from the next session: start a new one.' : 'Switch them on, then start a new session.')
      return redraw($)
    }
  }
  const template = await readText($, $.plugin.root + '/modes/' + picked.file)
  if (!template) {
    s.note = 'The instructions for ' + picked.label + ' are missing.'
    return redraw($)
  }
  await send($, s, modePrompt(picked, template, text, s.last?.rows ?? []), picked.label)
}

export function homeTab($, k, pressAction, now) {
  const { s, Box, Text, Button, Input, width, line, dim, head, column, buttons, button, named, entry } = k
  const isWide = width >= 100
  const half = isWide ? Math.floor((width - 3) / 2) : width
  const rows = s.last?.rows ?? []
  const n = count(rows)
  const picked = MODES.find((m) => m.id === s.mode)

  const card = (key, label, hotkey, hint, isPicked, onPress, cardWidth) => Button({
    key,
    label: label + (isPicked ? ' (picked)' : ''),
    hotkey,
    plain: true,
    onPress,
    children: [Box({
      flexDirection: 'column',
      borderStyle: 'round',
      borderColor: isPicked ? 'suggestion' : 'inactive',
      paddingX: 1,
      width: cardWidth,
      children: [line(hotkey + '  ' + label, isPicked ? { bold: true, color: 'suggestion' } : { bold: true }), line(hint, hint === 'Makes changes' ? { color: COLOR.yellow } : { dimColor: true })],
    })],
  })

  const health = column([
    line(headline(rows), { bold: true }),
    Box({ flexDirection: 'row', children: bar(rows, Math.min(half - 4, 60)).map((part) => line('█'.repeat(part.cells), { color: COLOR[part.light] })) }),
    ...(rows.length > 0 ? [buttons([
      line('● ' + n.green + ' green', { color: COLOR.green }),
      line('● ' + n.yellow + ' yellow', { color: COLOR.yellow }),
      line('● ' + n.red + ' red' + (n.off > 0 ? ', ' + n.off + ' of them off' : ''), { color: COLOR.red }),
    ])] : []),
    dim(s.phase || (s.last ? 'Checked ' + clockTime(s.last.at, now) : 'Press c to check everything.')),
    buttons([
      button('check', s.signsIn ? 'Run check: signs in too (c)' : 'Run check (c)', () => runCheck($, s), { hotkey: 'c', variant: 'primary' }),
      button('agent-switch', s.sendsAgent ? 'Agent after the check: on (a)' : 'Agent after the check: off (a)', async () => {
        s.sendsAgent = !s.sendsAgent
        redraw($)
        await $.store.set('sendsAgent', s.sendsAgent)
      }, { hotkey: 'a', dimColor: true }),
    ]),
    ...(s.note ? [line(s.note, { color: 'suggestion', wrap: 'wrap' })] : []),
    ...(s.isEditStopped && canSwitch(s) && s.nextChanges !== 'on' ? [button('edit-switch', 'Switch changes on (next session)', () => {
      s.isEditStopped = false
      s.tab = 'setup' // what the tool says shows there
      switchChanges($, s, 'on', 'setup')
    }, { variant: 'primary' })] : []),
  ], { borderStyle: 'round', borderColor: n.red > n.off ? COLOR.red : n.yellow > 0 ? COLOR.yellow : rows.length > 0 ? COLOR.green : 'inactive', paddingX: 1, width: half })

  const perRow = half >= 66 ? 3 : 2
  const actionWidth = Math.floor((half - (perRow - 1) - perRow) / perRow)
  const actions = Box({
    flexDirection: 'row',
    flexWrap: 'wrap',
    columnGap: 1,
    width: half,
    children: ACTIONS.map((action) => card('action-' + action.id, action.label, action.hotkey, action.id === 'scan' && s.has.connectors ? 'find all, install what fits' : action.hint, false, () => pressAction(action), actionWidth)),
  })

  const modeWidth = Math.floor((half - 3) / 2)
  const work = column([
    Box({
      flexDirection: 'row',
      flexWrap: 'wrap',
      columnGap: 1,
      width: half,
      children: MODES.map((m) => card('mode-' + m.id, m.label, m.hotkey, m.effect, m.id === s.mode, async () => {
        s.mode = m.id
        await focusOn($, 'ask-' + s.mode)
        await $.store.set('mode', s.mode)
      }, modeWidth)),
    }),
    line(picked.about, { wrap: 'wrap' }),
    line('Instructions: ' + picked.size.toLowerCase() + '. ' + picked.agents + '.', { dimColor: true, wrap: 'wrap' }),
    Input({
      key: 'ask-' + picked.id,
      label: picked.label,
      placeholder: picked.ask,
      value: '',
      submitLabel: 'start',
      onSubmit: (value) => startMode($, s, value),
    }),
  ], { width: half })

  const working = s.agents.length === 0 ? [] : [head('Agents'), ...s.agents.map((agent) => Box({
    flexDirection: 'row',
    columnGap: 1,
    children: [line(agent.isDone ? '✓' : '●', { color: agent.isDone ? COLOR.green : 'suggestion' }), line(agent.what, { dimColor: agent.isDone }), dim(agent.isDone ? 'done' : 'working')],
  }))]

  const nameWidth = k.nameWidth(rows.map((row) => row.name), half)
  const connections = column([
    ...(rows.length === 0 ? [dim('The lights appear after the first check.')] : []),
    ...rows.map((row) => {
      const isOpen = s.openRow === row.id
      const connector = s.connectors.find((item) => item.name === row.connector)
      const isAsking = Boolean(row.needs && connector)
      const word = isAsking ? 'Needs something from you' : row.word
      return named('line-' + (row.slug ?? row.id), [
        entry('row-' + row.id, row.name, row.light, word + (row.byAgent ? ' (agent)' : ''), nameWidth, () => {
          s.openRow = isOpen ? 0 : row.id
          redraw($)
        }),
        ...(isOpen ? [column([
          line(word, { wrap: 'wrap' }),
          line(isAsking ? 'Still missing: ' + keyWords(connector, row.needs).join('; ') + '.' : row.why, { dimColor: true, wrap: 'wrap' }),
          ...(row.light === 'green' ? [] : [buttons([button('fix-' + row.id, row.off ? 'Help me switch it on' : 'Look into it', () => send($, s, rowPrompt(row), row.name)),
            ...(connector ? [button('open-' + row.id, 'Open it on Connectors', async () => {
              s.tab = 'connectors'
              s.openConnector = connector.name
              s.isConfiguring = false
              s.note = ''
              await readFolder($, s)
              redraw($)
            })] : [])])]),
        ], { paddingLeft: 3 })] : []),
      ])
    }),
  ], { width: half })

  const left = [health, ...optimizeOffer($, k, pressAction), head('Quick buttons'), actions, head('Work mode'), work]
  const right = [isWide ? line('Connections', { bold: true }) : head('Connections'), connections, ...working]
  return isWide
    ? Box({ flexDirection: 'row', columnGap: 3, children: [column(left, { width: half }), column(right, { width: half })] })
    : column([...left, ...right])
}
