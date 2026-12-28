// The Setup tab: the first run step by step, what is still missing, and the switch for changes.
import { ACTIONS } from './logic.js'
import { canSwitch, isFirstRunOpen, isOffering, markOffered, readFolder, redraw, start } from './core.js'
import { switchChanges } from './check.js'
import { answerBox } from './draw.js'
import { SETUP, UPDATE, firstSteps, offers } from './tools.js'

const TELL = {
  setup: 'It checks this computer, makes its keys and the folder for its notes, and installs its programs inside this folder. Then it shows one line for your own terminal.',
  'session-after-setup': 'Close this session and start a new one in this folder. When Claude Code asks about the connector, approve it: only then does Claude have its tools.',
  scan: 'Claude looks for every device without changing anything on your network and writes the list down. Then it switches on the connectors that fit, which installs their programs inside this folder, and gives you a line for each password.',
  'session-after-scan': 'Close this session and start a new one in this folder. Approve the new connectors when Claude Code asks.',
  maps: 'Claude reads from your own devices where each option is and keeps it with your files, so that later it looks a setting up and doesn\'t guess. It changes nothing. It also offers a connector for a device that none fits.',
  reach: 'Claude makes its own way into each device that allows one, and collects the steps that only you can do. While changes are off it puts no key on any device.',
}
const ACCOUNT = 'In your own terminal, setup asks for the address of your UniFi console, shows how to make an account there for Claude, and takes its password. It also asks once whether Claude may change things.'
const MAPS = { id: 'maps', label: 'Maps', commands: ['maps'],
  text: 'For every connector that is on, build the map of where each option of its device is with refresh_map, then offer a connector for a device that none fits.' }
const MARK = { done: '✓', next: '●', waiting: '○' }

export function setupTab($, k, pressAction) {
  const { s, line, dim, head, column, named, buttons, button } = k
  const steps = firstSteps(s.first, s.before)
  const isOpen = isFirstRunOpen(s)
  // With the connector's name, a yes to the sign-in runs that test. A second whole setup would find the connector on
  // already and test nothing.
  const core = s.connectors.find((connector) => connector.isCore)?.name
  const run = (label, isMain) => button('setup-run', label, () => start($, s, {
    script: SETUP, words: [], title: 'Setup', tab: 'setup', name: core, covers: ['install', 'sign-in'],
  }), isMain ? { variant: 'primary' } : {})
  const ask = (label, id) => button('setup-next', label, () => pressAction(ACTIONS.find((action) => action.id === id)), { variant: 'primary' })
  const act = { maps: () => [button('setup-next', 'Build the maps', () => pressAction(MAPS), { variant: 'primary' })], setup: () => [named('setup-account', [line(ACCOUNT, { wrap: 'wrap' })]), run('Set up: installs software, signs in', true)], scan: () => [ask(s.has.connectors ? 'Find every device: installs what fits' : 'Find every device', 'scan')], reach: () => [ask('Make the ways in', 'reach')] }

  const list = isOpen || s.first.isThere ? steps.map((step) => named('step-' + step.id, [
    line(MARK[step.state] + ' ' + step.label + ': ' + step.state, { wrap: 'wrap', ...(step.state === 'next' ? { bold: true, color: 'suggestion' } : step.state === 'done' ? { color: 'success' } : { dimColor: true }) }),
    ...(step.state === 'next' ? [column([line(TELL[step.id], { wrap: 'wrap' }), ...(act[step.id]?.() ?? [])], { paddingLeft: 2 })] : []),
  ])) : []

  return column([
    head('First run'),
    ...list,
    ...(isOpen ? [] : [named('first-run-finished', [line('✓ The first run is finished.', { color: 'success' })])]),
    ...optimizeOffer($, k, pressAction),
    head('Setup itself'),
    buttons([
      ...(offers(s.has.setup, '--check') ? [button('setup-check', 'What is missing?', () => start($, s, { script: SETUP, words: ['--check'], title: 'What setup still needs', tab: 'setup', isCheck: true }))] : []),
      button('setup-refresh', 'Look again', async () => {
        await readFolder($, s)
        s.note = 'Read again from the folder.'
        redraw($)
      }),
      ...(steps[0].isDone || !isOpen ? [run('Run setup again: installs, signs in', false)] : []),
    ]),
    ...answerBox($, k, 'setup'),
    ...(canSwitch(s) ? changesPart($, k) : []),
    ...(s.updates ? updatesPart($, k) : []),
  ])
}

const UPDATES = {
  on: 'On: new releases from github.com/qSbinA/network-agent, with the packages your connectors need, are installed by themselves at the start of a session.',
  off: 'Off: nothing is looked up or installed by itself.',
}

function updatesPart($, k) {
  const { s, line, head, named, buttons, button } = k
  const to = s.updates === 'on' ? 'off' : 'on'
  return [
    head('Automatic updates'),
    named('updates-' + s.updates, [line(UPDATES[s.updates], { wrap: 'wrap' })]),
    buttons([button('updates-switch-' + to, 'Switch automatic updates ' + to, () => start($, s, {
      script: UPDATE, words: ['--' + to], title: 'Switch automatic updates ' + to, tab: 'setup',
      after: async ({ code }) => {
        if (code !== 0) return
        await readFolder($, s)
        redraw($)
      },
    }))]),
  ]
}

// After the first run Optimize is offered, once.
export function optimizeOffer($, k, pressAction) {
  const { s, line, named, buttons, button } = k
  if (!isOffering(s)) return []
  return [named('optimize-offer', [
    line('Everything is set up. Shall Claude look for what could be better on your network? It shows a list, and you pick.', { wrap: 'wrap' }),
    buttons([
      button('optimize-yes', 'Yes, look for it', () => pressAction(ACTIONS.find((action) => action.id === 'optimize')), { variant: 'primary' }),
      button('optimize-later', 'Not now', async () => {
        await markOffered($, s)
        s.note = 'Fine. Optimize stays among the quick buttons on Home.'
        redraw($)
      }),
    ]),
  ], { borderStyle: 'round', borderColor: 'suggestion', paddingX: 1, marginTop: 1 })]
}

const CHANGES = {
  on: 'On: when you ask for something in the chat, Claude does it.',
  off: 'Off: Claude only looks, explains and plans.',
  open: 'Not answered yet: until then Claude only looks.',
  '': 'Not looked at yet. Run check on Home shows it.',
}

function changesPart($, k) {
  const { s, line, head, named, buttons, button } = k
  const now = ['on', 'off', 'open'].includes(s.changes) ? s.changes : ''
  const to = s.nextChanges || now
  return [
    head('May Claude change things on your network?'),
    named('changes-' + (now || 'unknown'), [line('In this session. ' + CHANGES[now], { wrap: 'wrap' })]),
    ...(s.nextChanges ? [named('changes-next', [line('From the next session: ' + s.nextChanges + '. Start a new session for it to count. Only the Devices tab follows it at once.', { wrap: 'wrap', color: 'suggestion' })])] : []),
    buttons([
      ...(to === 'on' ? [] : [button('changes-switch-on', 'Switch changes on (next session)', () => switchChanges($, s, 'on', 'setup'))]),
      ...(to === 'off' ? [] : [button('changes-switch-off', 'Switch changes off (next session)', () => switchChanges($, s, 'off', 'setup'))]),
    ]),
  ]
}
