// The Devices tab: each link in local/links.json with its light, and what setup/reach.py can do with it.
import { clean } from './logic.js'
import { focusOn, readFolder, redraw, send, start } from './core.js'
import { answerBox, change, planBox } from './draw.js'
import { DEVICE_TYPES, REACH, addWords, devicePrompt, linkState, offers } from './tools.js'

const job = (title, words, more = {}) => ({ script: REACH, words, title, tab: 'devices', ...more })

export function devicesTab($, k, day) {
  const { s, line, dim, head, column, buttons, named, button, entry } = k
  const names = k.nameWidth(s.links.map((link) => link.device))
  return column([
    head('Devices that Claude signs in to by itself'),
    ...(s.isLinksBroken ? [named('devices-broken', [
      line('The list of devices, local/links.json, can\'t be read. Nothing in it is lost, and no device can be added until it is right again.', { wrap: 'wrap' }),
      button('devices-ask', 'Ask Claude to look at it', () => send($, s, 'On the control screen the user asked about local/links.json: it can\'t be read as a list. Look at it, tell me in plain words what is wrong with it and show me the smallest correction. Change it only after I said yes, and keep a copy of it as it is now.', 'Ask Claude to look at it')),
    ])] : s.links.length === 0 ? [named('devices-empty', [line('None yet. Add one here, or press Reach on Home: Claude then goes through all your devices with you.', { wrap: 'wrap' })])] : []),
    ...s.links.flatMap((link) => {
      const state = linkState(link, day)
      const isOpen = s.openDevice === link.device + '/' + (link.kind ?? '')
      return [
        entry('device-at-' + link.device + (link.kind && link.kind !== 'ssh' ? '-' + link.kind : ''), link.device, state.light, state.word, names, () => {
          s.openDevice = isOpen ? '' : link.device + '/' + (link.kind ?? '')
          s.isAdding = false
          redraw($)
        }),
        ...(isOpen ? [openDevice($, k, link, state)] : []),
      ]
    }),
    buttons([
      ...(offers(s.has.reach, 'add') && !s.isLinksBroken ? [button('device-new', s.isAdding ? 'Close the form' : 'Add a device', () => {
        s.isAdding = !s.isAdding
        s.openDevice = ''
        s.draft = {}
        return s.isAdding ? focusOn($, 'add-name') : redraw($)
      })] : []),
      button('devices-refresh', 'Look again', async () => {
        await readFolder($, s)
        s.note = 'Read again from the folder.'
        redraw($)
      }),
    ]),
    ...(s.isAdding && !s.isLinksBroken ? [addForm($, k)] : []),
    ...planBox($, k, 'devices'),
    ...answerBox($, k, 'devices'),
  ])
}

function put($, k, link, words, more = {}) {
  const from = k.s.draft.connector
  change($, k, {
    before: 'Claude has no key of its own on ' + link.device + '.',
    after: 'Claude\'s key is on it, and Claude can sign in there without a password.' + (words.includes('--from-connector=' + from) ? ' To put it there it signs in once with the stored password of the connector ' + from + '.' : ''),
    risk: 'nothing on the device stops or restarts. Whoever holds this computer can then reach the device too.',
    undo: 'open ' + link.device + ' here and press Remove.',
  }, job('Add ' + link.device, words, more))
}

function openDevice($, k, link, state) {
  const { s, Input, line, dim, column, buttons, named, button } = k
  const isPage = link.kind === 'api' || link.kind === 'web'
  const isUp = !isPage && link.status === 'works'
  const usesPassword = link.method === 'password'
  // One name can have an SSH link and a page. The tool tests the SSH link then, and removes every entry of that name.
  const mine = s.links.filter((other) => other.device === link.device)
  const ssh = mine.find((other) => (other.kind ?? 'ssh') === 'ssh')
  const isTestingSsh = isPage && ssh && ssh.status !== 'no-access'
  // When remove goes to the device: the tool that knows several kinds of entry does it for every key that worked once,
  // also after a refusal; the other one only while the link works.
  const isKeyThere = offers(s.has.reach, '--kind') ? Boolean(ssh?.last_ok) : ssh?.status === 'works'
  const hasKey = isKeyThere && ssh.type !== 'unifi' && (ssh.method ?? 'key') === 'key'
  const forgetsPassword = ssh?.method === 'password'
  // The key of this line says the way in: key, password, web or api
  const way = isPage ? link.kind : usesPassword ? 'password' : 'key'
  const WAYS = { key: 'over SSH, with Claude\'s own key', password: 'over SSH, with a stored password', web: 'through its web page', api: 'through its interface for programs' }
  const can = (word) => offers(s.has.reach, word)
  const canTest = can('test') && state.kind !== 'no-access' && (!isPage || can('--kind'))
  const remove = (title, words) => change($, k, {
    before: 'Claude can sign in to ' + link.device + ' with its own key.',
    after: 'The key is off the device, and Claude has no way in any more.',
    risk: 'nothing on the device stops. Claude can\'t look at it or repair it over this way.',
    undo: 'add the device again.',
  }, job(title, words))
  return column([
    named('link-' + state.kind, [line(state.say, { wrap: 'wrap' })]),
    ...(state.kind === 'no-access' ? [] : [named('way-' + way, [line('Way in: ' + WAYS[way] + '.', { dimColor: true, wrap: 'wrap' })])]),
    ...(mine.length > 1 ? [named('device-entries', [line(link.device + ' has ' + mine.length + ' entries here. Removing or forgetting it takes all of them away.', { wrap: 'wrap' })])] : []),
    dim([link.address, link.user ? 'signs in as ' + link.user : '', link.port && link.port !== 22 ? 'port ' + link.port : ''].filter(Boolean).map((text) => clean(text, 100)).join(', ') || 'No address noted.'),
    ...(link.note ? [line('Note: ' + clean(link.note, 300), { dimColor: true, wrap: 'wrap' })] : []),
    buttons([
      ...(canTest ? [button('device-test', isTestingSsh ? 'Test its SSH link' : 'Test it', () => start($, s, job('Test ' + link.device, ['test', link.device])))] : []),
      ...(can('add') && !isPage && state.kind === 'needs-user' ? [button('device-go-on', 'Go on: put the key on it', () => put($, k, link, ['add', link.device]))] : []),
      ...(can('add') && state.kind === 'no-access' ? [button('device-add-again', 'Add it again', () => {
        s.isAdding = true
        s.openDevice = ''
        s.draft = { name: link.device, address: clean(link.address, 200) }
        return focusOn($, 'add-name')
      })] : []),
      ...(can('run') && isUp ? [button('device-look', 'Ask Claude how it is doing', () => send($, s, devicePrompt(link), link.device))] : []),
      ...(can('remove') ? [button('device-remove', hasKey ? 'Remove: take the key off it' : forgetsPassword ? 'Remove it, forget its password' : 'Remove it from this list', () => (hasKey
        ? remove('Remove ' + link.device, ['remove', link.device])
        : start($, s, job('Remove ' + link.device, ['remove', link.device]))))] : []),
      ...(can('remove') && can('--record-only') && hasKey ? [button('device-forget', 'Forget it, the key stays on it', () => start($, s, job('Forget ' + link.device, ['remove', link.device, '--record-only'])))] : []),
    ]),
    ...(can('skip') && !isPage && state.kind === 'needs-user' ? [Input({
      key: 'device-why',
      label: 'Leave it out, because',
      placeholder: 'it has no way in',
      value: '',
      submitLabel: 'leave it out',
      onSubmit: (value) => start($, s, job('Leave out ' + link.device, ['skip', link.device, '--why=' + (clean(value, 200) || 'it has no way in')])),
    })] : []),
  ], { paddingLeft: 3 })
}

function addForm($, k) {
  const { s, Input, Select, line, column, buttons, button } = k
  const can = (word) => offers(s.has.reach, word)
  const draft = s.draft
  const types = DEVICE_TYPES.filter((type) => !type.isPage || (can('--kind') && can('--note')))
  const isPage = DEVICE_TYPES.find((type) => type.value === draft.type)?.isPage === true
  // It signs in with that connector's stored password, so none whose password was refused or that wrong tries lock
  const isFit = (row) => row.connector && !row.off && !row.isTouchy && !row.isLocked && !row.didSignInFail
  const connectors = can('--from-connector') ? [...new Set((s.last?.rows ?? []).filter(isFit).map((row) => row.connector))] : []
  const fields = [
    ['name', 'Name', 'garage-ap'],
    ['address', 'Address', isPage ? 'https://192.0.2.20' : '192.0.2.20'],
    ...(isPage ? [['note', 'What it is for', 'its settings page']] : [['user', 'User name there', draft.type === 'console' ? 'root' : 'the name you sign in with'], ['port', 'Port', '22, leave it empty for the usual one']]),
  ]
  const add = () => {
    const { words, problem } = addWords(draft)
    if (problem) {
      s.note = problem
      return redraw($)
    }
    const link = { device: draft.name.trim() }
    if (isPage) start($, s, job('Add ' + link.device, words))
    else put($, k, link, words, { after: ({ code }) => { if (code === 0 || code === 3) s.isAdding = false } })
  }
  return column([
    Select({ key: 'add-type', label: 'What is it?', options: types.map(({ value, label }) => ({ value, label })), value: draft.type || 'server', onSelect: (value) => {
      draft.type = value
      redraw($)
    } }),
    ...fields.map(([name, label, placeholder], i) => Input({
      key: 'add-' + name,
      label,
      placeholder,
      value: draft[name] ?? '',
      submitLabel: i === fields.length - 1 ? 'add' : 'next',
      onInput: (value) => { draft[name] = value },
      onSubmit: (value) => {
        draft[name] = value
        return i === fields.length - 1 ? add() : focusOn($, 'add-' + fields[i + 1][0])
      },
    })),
    ...(connectors.length > 0 && !isPage ? [Select({ key: 'add-from', label: 'Use the sign-in of', options: [{ value: '', label: 'none, I type it myself' }, ...connectors.map((name) => ({ value: name, label: 'the connector ' + name }))], value: draft.connector || '', onSelect: (value) => {
      draft.connector = value
      redraw($)
    } })] : []),
    line('No password here. If the device wants one, you get a line for your own terminal.', { dimColor: true, wrap: 'wrap' }),
    buttons([button('add-go', isPage ? 'Note it' : 'Add: put Claude\'s key on it', add, { variant: 'primary' })]),
  ], { borderStyle: 'round', borderColor: 'inactive', paddingX: 1, marginTop: 1 })
}
