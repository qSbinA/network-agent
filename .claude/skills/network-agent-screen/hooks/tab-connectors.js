// The Connectors tab: each connector with its light, and what setup/connectors.py can do with it.
import { ACTIONS } from './logic.js'
import { copy, findPython, redraw, start } from './core.js'
import { COLOR, answerBox } from './draw.js'
import { CONNECTORS, LAUNCH, connectorState, offers, personLine, readList, settingWords } from './tools.js'

const job = (title, words, more = {}) => ({ script: CONNECTORS, words, title, tab: 'connectors', ...more })

export function connectorsTab($, k, pressAction) {
  const { s, line, head, column, buttons, named, button, entry } = k
  const names = k.nameWidth(s.connectors.map((connector) => connector.short))
  return column([
    head('Connectors: what Claude can talk to'),
    ...(s.connectors.length === 0 ? [named('connectors-empty', [line('None in this folder yet. New connector lets Claude make one for a device of yours.', { wrap: 'wrap' })])] : []),
    ...s.connectors.flatMap((connector) => {
      const state = connectorState(connector, {
        isActive: connector.isActive, isLocked: s.locks.whole.has(connector.name), isLockFileBroken: s.locks.isBroken, said: s.said[connector.name] ?? '',
        row: s.last?.rows.find((row) => row.connector === connector.name), test: s.signIns[connector.name],
      })
      const isOpen = s.openConnector === connector.name
      return [
        entry('connector-at-' + connector.name, connector.short, state.light, state.word, names, () => {
          s.openConnector = isOpen ? '' : connector.name
          s.isConfiguring = false
          redraw($)
        }),
        ...(isOpen ? [openConnector($, k, connector, state)] : []),
      ]
    }),
    buttons([
      ...(offers(s.has.connectors, 'list') ? [button('connectors-refresh', 'Look again', () => start($, s, job('Connectors, as they stand', ['list'], { after: ({ code, text }) => {
        if (code === 0) s.said = { ...s.said, ...readList(text) }
      } })))] : []),
      button('connectors-new', 'New connector', () => pressAction(ACTIONS.find((action) => action.id === 'new-connector'))),
    ]),
    ...answerBox($, k, 'connectors'),
  ])
}

function openConnector($, k, connector, state) {
  const { s, line, dim, column, buttons, named, button } = k
  const { name, title, canLock } = connector
  const can = (word) => offers(s.has.connectors, word)
  const mine = (what, words, more = {}) => job(what + ' ' + connector.short, words, { name, canLock, ...more })
  const isOff = state.kind === 'off'
  // The words of a button name what its press agrees to: installing, and a sign-in where wrong ones can lock
  const switchOn = () => button('connector-on', (isOff ? 'Switch on: ' : state.kind === 'again' ? 'Switch on again: ' : 'Renew it: ') + (canLock ? 'installs, signs in once' : 'installs software'),
    () => start($, s, mine('Switch on', ['activate', name], { covers: canLock ? ['install', 'sign-in'] : ['install'] })), isOff ? { variant: 'primary' } : {})
  const isShut = state.kind === 'locked' || state.kind === 'lock-file'
  const hasAll = !isOff && !isShut && !['needs-key', 'again', 'half-off'].includes(state.kind)
  const parts = isShut ? [] : s.locks.parts[name] ?? []
  const unlock = (label) => button('connector-clear-lock', label, () => start($, s, { ...mine('Take the lock off', [name, '--clear-lockout']), script: LAUNCH }))
  return column([
    ...(title === connector.short ? [] : [dim(title)]),
    named('state-' + state.kind, [line(state.say, { wrap: 'wrap' })]),
    ...(parts.length > 0 ? [named('state-part-locked', [
      line('One part of it is locked, because its password was refused: ' + parts.join(', ') + '. The rest goes on working. Put that password right first, then unlock it.', { color: COLOR.yellow, wrap: 'wrap' }),
    ])] : []),
    buttons([
      ...(can('activate') && isOff ? [switchOn()] : []),
      ...(can('configure') && !isOff && state.kind !== 'half-off' ? [button('connector-configure', s.isConfiguring ? 'Close Configure' : 'Configure', async () => {
        s.isConfiguring = !s.isConfiguring
        await findPython($, s).catch(() => {}) // the line has to name it as this computer does
        redraw($)
      }, state.kind === 'needs-key' || state.kind === 'locked' ? { variant: 'primary' } : {})] : []),
      ...(can('test') && hasAll ? [button('connector-test', canLock ? 'Test sign-in: wrong tries can lock' : 'Test the sign-in',
        () => start($, s, mine('Sign-in test of', ['test', name], { covers: ['sign-in'] })))] : []),
      ...(isShut ? [unlock(state.kind === 'locked' ? 'Password is right: unlock it' : 'Start a new file with the locks')] : parts.length > 0 ? [unlock('It is put right: unlock that part')] : []),
      ...(can('activate') && !isOff && !isShut ? [switchOn()] : []),
      ...(can('archive') && !isOff ? [button('connector-archive', 'Switch off, forget its settings', () => start($, s, mine('Switch off', ['archive', name])))] : []),
    ]),
    ...(can('activate') && hasAll ? [dim('Renew it after an update of this folder. Where nothing is new, it changes nothing.')] : []),
    ...(s.isConfiguring && !isOff ? [configure($, k, connector)] : []),
  ], { paddingLeft: 3 })
}

// The line for the person's own terminal is always here, also when the connector is on. Only plain settings have a field.
function configure($, k, connector) {
  const { s, Input, line, dim, column, buttons, named, button } = k
  const own = personLine(s.python, s.folder, CONNECTORS, ['configure', connector.name])
  const plain = offers(s.has.connectors, '--set') ? connector.settings.filter((item) => !item.isSecret) : []
  return column([
    named('connector-line', [
      line('Its password and everything else: copy this line into your own terminal, press Enter and answer there. Then press Look again.', { wrap: 'wrap' }),
      line(own, { wrap: 'wrap', bold: true }),
      buttons([button('connector-copy', 'Copy this line', (press) => copy($, s, own, 'the line for your own terminal', press?.surface))]),
    ]),
    ...(plain.length > 0 ? [dim('Or one plain setting here. Press Enter to save it:')] : []),
    ...plain.map((item) => Input({
      key: 'set-' + item.key,
      label: item.question,
      placeholder: item.isNeeded ? 'needed' : item.usual ? 'usually ' + item.usual : 'may stay empty',
      value: '',
      submitLabel: 'save',
      onSubmit: (value) => {
        const { words, problem } = settingWords(connector, item, value)
        if (!problem) return start($, s, job('Configure ' + connector.short, words, { name: connector.name, canLock: connector.canLock }))
        s.note = problem
        redraw($)
      },
    })),
  ], { borderStyle: 'round', borderColor: 'inactive', paddingX: 1 })
}
