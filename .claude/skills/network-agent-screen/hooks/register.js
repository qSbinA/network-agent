// The control screen of Network Agent. What each file does:
//   core.js   what the screen knows, and how it reads files, sends prompts and runs a tool
//   check.js  Run check and its agent          draw.js   drawing helpers and the box with a tool's answer
//   tab-*.js  one file for each tab            logic.js, tools.js   plain functions, tested alone
import { actionPrompt, clean, count, localDay } from './logic.js'
import { PANE, focusOn, here, isOffering, load, markOffered, newState, open, readFolder, redraw, send } from './core.js'
import { addAgent, agentDone, runCheck } from './check.js'
import { COLOR, kit } from './draw.js'
import { homeTab } from './tab-home.js'
import { setupTab } from './tab-setup.js'
import { devicesTab } from './tab-devices.js'
import { connectorsTab } from './tab-connectors.js'
import { logTab, readLog, readTools, toolsTab } from './tab-more.js'

// `needs` names the tool without which a tab isn't there
const TABS = [
  { id: 'home', label: 'Home', hotkey: 'h' },
  { id: 'setup', label: 'Setup', hotkey: 'u', needs: 'setup' },
  { id: 'devices', label: 'Devices', hotkey: 'd', needs: 'reach' },
  { id: 'connectors', label: 'Connectors', hotkey: 'k', needs: 'connectors' },
  { id: 'tools', label: 'All tools', hotkey: 't' },
  { id: 'log', label: 'Log', hotkey: 'g' },
]

async function showTab($, s, id) {
  s.tab = id
  s.openRow = 0
  s.openTool = ''
  s.note = ''
  redraw($)
  if (id === 'tools') s.tools = await readTools($, s)
  else if (id === 'log') s.log = await readLog($, s)
  else await readFolder($, s)
  redraw($)
}

async function pressAction($, s, action) {
  if (action.view) return showTab($, s, action.view)
  if (action.mode) {
    s.mode = action.mode
    return focusOn($, 'ask-' + s.mode)
  }
  if (action.id === 'optimize' && isOffering(s)) await markOffered($, s)
  let command = ''
  for (const name of action.commands) if (!command && (await $.fs.exists(here(s, '.claude/commands/' + name + '.md')).catch(() => false))) command = name
  await send($, s, actionPrompt(action, command), action.label)
}

const NO_PLACE = 'The screen can\'t be shown here. Open this folder in the Claude app or in a terminal and type /control.'

async function openAll($, s) {
  await readFolder($, s)
  s.isUnplaced = (await open($, true))?.isPlaced === false
  redraw($)
}

export function register(on) {
  const s = newState()

  on('session.start', async ($, e, next) => {
    await load($, s, e.cwd)
    if (s.isHere) {
      try {
        await $.command.register({ name: 'control', description: 'Open the Network Agent control screen', immediate: true })
      } catch (error) {
        $.ui.log('the /control command is taken: ' + clean(error?.message, 100))
      }
    }
    return next(e)
  })

  on('command.run', { command: 'control' }, async ($) => {
    await openAll($, s)
    return s.isUnplaced ? { text: NO_PLACE } : {}
  })

  // Shows which agents work, whoever started them
  on('agent.spawn', async ($, e, next) => {
    const started = await next(e)
    if (s.isHere && !e.resume && started?.agentId) {
      addAgent(s, started.agentId, e.description)
      redraw($)
    }
    return started
  })

  on('turn.complete', async ($, e, next) => {
    if (s.isHere && e.agentId) await agentDone($, s, e.agentId, e.answer)
    return next(e)
  })

  // The health line above the prompt
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (!s.isHere) return next(e)
    const { Box, Text, Button } = $.ui.resolve(e)
    const rows = s.last?.rows ?? []
    const n = count(rows)
    const lights = ['green', 'yellow', 'red'].map((light) => Text({ color: COLOR[light], children: ['● ' + n[light] + ' ' + light] }))
    return Box({
      flexDirection: 'row',
      columnGap: 2,
      flexWrap: 'wrap',
      children: [
        ...(rows.length > 0 ? lights : [Text({ dimColor: true, children: ['Not checked yet'] })]),
        ...(s.phase ? [Text({ dimColor: true, children: ['checking'] })] : []),
        ...(s.answer?.isRunning ? [Text({ dimColor: true, children: ['working: ' + s.answer.title] })] : []),
        Button({ key: 'band-open', label: 'Control screen', onPress: () => openAll($, s) }),
        Button({ key: 'band-check', label: s.signsIn ? 'Run check: signs in too' : 'Run check', onPress: () => runCheck($, s) }),
        ...(s.isUnplaced ? [Text({ wrap: 'wrap', children: [NO_PLACE] })] : []),
      ],
    })
  })

  on('ui.render', { component: 'Pane' }, async ($, e, next) => {
    if (e.requestId !== PANE) return next(e)
    const k = kit($, s, e)
    const { Box, Button, line, column } = k
    const act = (action) => pressAction($, s, action)
    const tabs = Box({
      flexDirection: 'row',
      columnGap: 3,
      flexWrap: 'wrap',
      children: [
        line(s.title, { bold: true, color: 'claude' }),
        ...TABS.filter((tab) => !tab.needs || s.has[tab.needs]).map((tab) => Button({
          key: 'tab-' + tab.id, label: tab.label, hotkey: tab.hotkey, plain: true, dimColor: s.tab !== tab.id, onPress: () => showTab($, s, tab.id),
        })),
      ],
    })
    const now = await $.clock.now()
    const shown = s.tab === 'setup' ? setupTab($, k, act) : s.tab === 'devices' ? devicesTab($, k, localDay(now)) : s.tab === 'connectors' ? connectorsTab($, k, act)
      : s.tab === 'tools' ? toolsTab($, k) : s.tab === 'log' ? logTab($, k, act) : homeTab($, k, act, now)
    // Home shows both beside its lights
    return column([tabs, ...(s.phase && s.tab !== 'home' ? [line(s.phase + ' ...', { dimColor: true, wrap: 'wrap' })] : []), ...(s.note && s.tab !== 'home' ? [line(s.note, { color: 'suggestion', wrap: 'wrap' })] : []), shown])
  })
}
