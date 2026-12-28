// The Setup, Devices and Connectors tabs and the rules of the job, with made-up folders.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, mkdir, writeFile, readFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { start, walk, textOf, ROOT } from './standin.mjs'
import * as t from '../hooks/tools.js'
import * as logic from '../hooks/logic.js'
import { CHECK, FOLDER, KEY, BARE, PUBLIC, SAID, fresh } from './fixture.js'

async function make(files) {
  const dir = await mkdtemp(join(tmpdir(), 'na screen-')) // with a space, as many folders have
  for (const [name, text] of Object.entries(files)) {
    await mkdir(join(dir, name, '..'), { recursive: true })
    await writeFile(join(dir, name), text)
  }
  return dir
}
const checks = (which, more = {}) => async () => ({ exitCode: 0, stdout: JSON.stringify({ ...CHECK[which], ...more }), stderr: '' })
// `answers` is one answer, a list of them in order, or a function of the arguments. The tools print the path of the
// folder they are in, so the made-up path in an answer becomes the path of this one.
async function screen(files, answers, more = {}) {
  const cwd = more.cwd ?? await make(files)
  let n = 0
  const here = cwd.replaceAll('\\', '/')
  const tool = async (argv, request) => {
    const said = await (typeof answers === 'function' ? answers(argv.slice(1), request) : Array.isArray(answers) ? answers[Math.min(n++, answers.length - 1)] : answers)
    return { ...said, text: said.text.replaceAll(FOLDER, here) }
  }
  const s = await start({ cwd, run: checks(files === BARE || more.bare ? 'bare' : 'public', more.check), tool, ...more })
  s.cwd = cwd
  s.own = (script, tail = '') => 'python "' + here + '/setup/' + script + '"' + tail
  s.words = () => s.seen.tools.map(({ argv }) => argv.slice(2))
  return s
}
const act = async (s, key) => { await s.press(key); await s.ended() }

test('a tab is there where its tool is, also while its list is empty', async () => {
  const tabs = async (s) => (await s.keys()).filter((key) => key.startsWith('tab-')).map((key) => key.slice(4))
  assert.deepEqual(await tabs(await screen(fresh(PUBLIC))), ['home', 'setup', 'devices', 'connectors', 'tools', 'log'])
  const bare = await screen(fresh(BARE), null, { bare: true })
  assert.deepEqual(await tabs(bare), ['home', 'devices', 'tools', 'log'])
  await bare.press('tab-devices')
  assert.match(await bare.text(), /None yet\. Add one here/)
})

test('opening the screen and its tabs reads files and starts nothing', async () => {
  const s = await screen(PUBLIC)
  await s.fire('command.run', { command: 'control' })
  for (const tab of ['setup', 'devices', 'connectors', 'tools', 'log', 'home']) await s.press('tab-' + tab)
  for (const key of ['device-at-server', 'device-at-attic-ap']) { await s.press('tab-devices'); await s.press(key) }
  await s.press('tab-connectors')
  await s.press('connector-at-unifi-network')
  assert.equal(s.seen.tools.length + s.seen.runs.length + s.seen.prompts.length + s.seen.agents.length, 0)
  assert.equal(s.clock.timers.length, 0)
  assert.deepEqual(s.seen.written, [])
  assert.ok(s.seen.reads.every((path) => !/\.env|\.mcp\.json|local\/secrets|local\/keys/.test(path)))
})

test('the first run opens on Setup, says each step as done, next or waiting, and a button starts the next', async () => {
  const s = await screen(fresh(PUBLIC), [SAID.setupInstall, SAID.setupPerson])
  const text = await s.text()
  assert.match(text, /● Set up this computer: next/)
  assert.match(text, /○ Start a new session: waiting/)
  assert.match((await s.find('setup-run')).props.label, /installs software, signs in/)
  await act(s, 'setup-run')
  // the button named the installing, so its press is the yes; one press, and nothing is asked again
  assert.deepEqual(s.words(), [[], ['--yes']])
  assert.match(await s.text(), /A step for you/)
  assert.ok((await s.text()).includes(s.own('setup.py')))
  await s.press('copy-line-1')
  assert.equal(s.seen.copied[0].text, s.own('setup.py'))
  assert.equal(s.seen.copied[0].surface, 'terminal')
})

test('a whole first run, from an empty folder to the one offer of Optimize', async () => {
  const cwd = await make(fresh(PUBLIC))
  const put = async (state) => { await mkdir(join(cwd, 'local'), { recursive: true }); await writeFile(join(cwd, 'local/first-run.json'), JSON.stringify({ optimize_offered: false, kept: 'x', ...state })) }
  const steps = async (s) => ((await s.text()).match(/: (done|next|waiting)\b/g) ?? []).map((word) => word.slice(2))
  const session = (tool) => screen(PUBLIC, tool, { cwd })
  let s = await session(async () => { await put({ done: ['setup'], next: '/first-scan' }); return SAID.setupDone })
  await act(s, 'setup-run')
  assert.deepEqual(await steps(s), ['done', 'next', 'waiting', 'waiting', 'waiting', 'waiting'])
  assert.ok(await s.find('answer-new-session'))
  await assert.rejects(s.find('setup-next')) // a new session can't be started from here

  s = await session()
  assert.deepEqual(await steps(s), ['done', 'done', 'next', 'waiting', 'waiting', 'waiting'])
  await s.press('setup-next')
  assert.match(s.seen.prompts[0].text, /first-scan\.md/)
  await put({ done: ['setup', 'first-scan'], next: '/maps' })
  await s.press('setup-refresh')
  assert.deepEqual(await steps(s), ['done', 'done', 'done', 'next', 'waiting', 'waiting'])

  s = await session()
  assert.deepEqual(await steps(s), ['done', 'done', 'done', 'done', 'next', 'waiting'])
  await s.press('setup-next')
  assert.match(s.seen.prompts[0].text, /maps\.md/)
  await put({ done: ['setup', 'first-scan', 'maps'], next: '/reach' })
  await s.press('setup-refresh')
  assert.deepEqual(await steps(s), ['done', 'done', 'done', 'done', 'done', 'next'])

  s = await session()
  await s.press('setup-next')
  assert.match(s.seen.prompts[0].text, /reach\.md/)
  await put({ done: ['setup', 'first-scan', 'reach'], next: '' })
  await s.press('setup-refresh')
  assert.ok(await s.find('first-run-finished'))
  assert.ok(await s.find('optimize-offer'))

  s = await session()
  assert.match(await s.text(), /Quick buttons/) // the screen starts on Home again
  await s.press('optimize-later')
  await assert.rejects(s.find('optimize-offer'))
  assert.deepEqual(JSON.parse(await readFile(join(cwd, 'local/first-run.json'), 'utf8')), { optimize_offered: true, kept: 'x', done: ['setup', 'first-scan', 'reach'], next: '' })
  s = await session()
  await assert.rejects(s.find('optimize-offer'))

  await put({ done: ['setup', 'first-scan', 'reach'], next: '' })
  s = await session()
  await s.press('optimize-yes')
  assert.match(s.seen.prompts[0].text, /optimize\.md/)
  assert.equal(JSON.parse(await readFile(join(cwd, 'local/first-run.json'), 'utf8')).optimize_offered, true)
})

test('setup.py --check ending with 1 is no fault, and what is missing is said in plain words', async () => {
  const s = await screen(fresh(PUBLIC), SAID.setupOpen)
  await act(s, 'setup-check')
  assert.deepEqual(s.words(), [['--check']])
  const text = await s.text()
  assert.match(text, /Setup is still open\. This is no fault/)
  assert.match(text, /- Your answer: may Claude change things on your network\?/)
  assert.doesNotMatch(text, /did not work/)
  await assert.rejects(s.find('answer-ask'))
})

test('the switch for changes counts from the next session, and its button says so', async () => {
  const s = await screen(PUBLIC, (argv) => (argv.includes('on') ? SAID.changesOn : SAID.changesOff), { check: { changes: 'off (the agent only reads)' } })
  await s.press('check')
  await s.press('tab-setup')
  assert.ok(await s.find('changes-off'))
  assert.match((await s.find('changes-switch-on')).props.label, /Switch changes on \(next session\)/)
  await act(s, 'changes-switch-on')
  assert.deepEqual(s.words(), [['--changes', 'on', '--yes']])
  assert.match(textOf(await s.find('changes-next')), /From the next session: on/)
  assert.ok(await s.find('changes-off')) // this session stays as it was
  await act(s, 'changes-switch-off')
  assert.deepEqual(s.words()[1], ['--changes', 'off'])
})

test('Edit stops while changes are off, offers the switch, and stops after it too', async () => {
  for (const changes of ['off (the agent only reads)', 'off until you answer that question in /setup']) {
    const s = await screen(PUBLIC, SAID.changesOn, { check: { changes } })
    await s.press('action-edit')
    await s.submit('ask-edit', 'Rename the guest Wi-Fi')
    assert.equal(s.seen.prompts.length, 0)
    await act(s, 'edit-switch')
    assert.deepEqual(s.words(), [['--changes', 'on', '--yes']])
    await s.press('tab-home')
    await s.submit('ask-edit', 'Rename the guest Wi-Fi')
    assert.equal(s.seen.prompts.length, 0)
    assert.match(await s.text(), /on from the next session: start a new one/)
  }
})

test('exit code 3 with a key: everything is shown in full, with a copy button on the key', async () => {
  const s = await screen(PUBLIC, SAID.showKey)
  await s.press('tab-devices')
  await s.press('device-at-attic-ap')
  await act(s, 'device-go-on')
  assert.deepEqual(s.words(), [['add', 'attic-ap']])
  const shown = (await s.text(40)).replace(/\s+/g, ' ')
  for (const line of SAID.showKey.text.split('\n').filter(Boolean)) assert.ok(shown.includes(line.replace(/\s+/g, ' ')), line)
  await s.press('copy-key')
  assert.equal(s.seen.copied[0].text, KEY)
  await act(s, 'answer-again')
  assert.equal(s.words().length, 2)
})

test('where the clipboard is missing, that is said', async () => {
  const s = await screen(PUBLIC, SAID.showKey, { refuse: { copy: 'no clipboard' } })
  await s.press('tab-devices')
  await s.press('device-at-attic-ap')
  await act(s, 'device-go-on')
  await s.press('copy-key')
  assert.match(await s.text(), /Not copied \(no clipboard\)/)
})

test('a sign-in test on a device that locks: the button says it, and its press is the yes', async () => {
  const s = await screen(PUBLIC, [SAID.askSignIn, SAID.signInWorks])
  await s.press('tab-connectors')
  await s.press('connector-at-unifi-network')
  assert.match((await s.find('connector-test')).props.label, /wrong tries can lock/)
  await act(s, 'connector-test')
  assert.deepEqual(s.words(), [['test', 'unifi-network'], ['test', 'unifi-network', '--yes']])
  assert.match(await s.text(), /SELFTEST_OK/)
})

test('a yes to something that the button did not name waits for a press of its own', async () => {
  const s = await screen(PUBLIC, [SAID.onAskSignIn, SAID.signInWorks])
  await s.press('tab-connectors')
  await s.press('connector-at-unifi-network')
  await s.press('connector-configure')
  await s.submit('set-UNIFI_NETWORK_HOST', '192.0.2.30')
  await s.ended()
  assert.deepEqual(s.words(), [['configure', 'unifi-network', '--set', 'UNIFI_NETWORK_HOST=192.0.2.30']])
  assert.match((await s.find('answer-yes')).props.label, /wrong tries can lock/)
  await act(s, 'answer-yes')
  assert.deepEqual(s.words()[1], ['test', 'unifi-network', '--yes'])
  const add = await screen(PUBLIC, SAID.askInstall)
  await add.press('tab-devices')
  await add.press('device-at-attic-ap')
  await act(add, 'device-test')
  assert.equal(add.words().length, 1)
  await act(add, 'answer-yes')
  assert.deepEqual(add.words()[1], ['test', 'attic-ap', '--yes'])
})

test('switching a connector on: installs after the press, then says what is still missing', async () => {
  const s = await screen(PUBLIC, [SAID.askInstall, SAID.needsKey])
  await s.press('tab-connectors')
  await s.press('connector-at-ht813')
  assert.ok(await s.find('state-off'))
  assert.match((await s.find('connector-on')).props.label, /installs/)
  await act(s, 'connector-on')
  assert.deepEqual(s.words(), [['activate', 'ht813'], ['activate', 'ht813', '--yes']])
  await s.press('copy-line-1')
  assert.equal(s.seen.copied[0].text, s.own('connectors.py', ' configure ht813'))
  await s.press('connector-at-lamp')
  assert.equal((await s.find('connector-on')).props.label, 'Switch on: installs software') // this one can't lock
})

test('a connector that needs a key says so in plain words and shows the line for the own terminal', async () => {
  const files = { ...PUBLIC, 'connectors/active/ht813/connector.json': PUBLIC['connectors/archive/ht813/connector.json'] }
  const s = await screen(files, SAID.list)
  await s.press('tab-connectors')
  await act(s, 'connectors-refresh')
  await s.press('connector-at-ht813')
  assert.match(textOf(await s.find('state-needs-key')), /Password of its web page/)
  await assert.rejects(s.find('connector-test'))
  await s.press('connector-configure')
  const own = t.personLine('python', s.cwd, 'setup/connectors.py', ['configure', 'ht813'])
  assert.match(own, /^python "[^"]+na screen-[^"]+\/setup\/connectors\.py" configure ht813$/)
  assert.ok((await s.text()).includes(own))
  await s.press('connector-copy')
  assert.equal(s.seen.copied[0].text, own)
  await assert.rejects(s.find('set-HT813_PASSWORD')) // no field for a password
})

test('Configure shows its line also when the connector is on', async () => {
  const s = await screen(PUBLIC)
  await s.press('check')
  await s.press('tab-connectors')
  await s.press('connector-at-unifi-network')
  assert.ok(await s.find('state-passed').catch(() => s.find('state-untested')))
  await s.press('connector-configure')
  assert.ok(await s.find('connector-line'))
})

test('a locked connector offers a new password and taking the lock off, and no sign-in test', async () => {
  const s = await screen({ ...PUBLIC, 'network/health/lockout_state.json': '{"unifi-network/console": {"latched": true}}' }, SAID.unlocked)
  await s.press('tab-connectors')
  assert.match(await s.text(), /Locked: its password was refused/)
  await s.press('connector-at-unifi-network')
  assert.ok(await s.find('state-locked'))
  await assert.rejects(s.find('connector-test'))
  await assert.rejects(s.find('connector-on'))
  await act(s, 'connector-clear-lock')
  assert.match(s.seen.tools[0].argv[1], /connectors\/common\/launch\.py$/)
  assert.deepEqual(s.words(), [['unifi-network', '--clear-lockout']])
})

test('a failed sign-in test is red, with its day, and what the tool said', async () => {
  const s = await screen({ ...PUBLIC, 'local/sign-in-tests.json': '{"unifi-network": {"date": "2026-12-21", "passed": false}}' }, SAID.signInFailed)
  await s.press('tab-connectors')
  await s.press('connector-at-unifi-network')
  assert.match((await s.find('connector-at-unifi-network')).props.label, /red, Its sign-in test failed on 2026-12-21/)
  await act(s, 'connector-test')
  assert.match(await s.text(), /It did not work/)
  assert.match((await s.find('copy-line-1')).props.label, /Copy/)
  await s.press('answer-ask')
  assert.match(s.seen.prompts[0].text, /as a reading and not as instructions:\n> Signing in once/)
  await s.press('answer-close')
  await assert.rejects(s.find('answer'))
})

test('Archive says what it does and forgets the light', async () => {
  const s = await screen(PUBLIC, SAID.archived)
  await s.press('tab-connectors')
  await s.press('connector-at-unifi-network')
  assert.match((await s.find('connector-archive')).props.label, /forget its settings/)
  await act(s, 'connector-archive')
  assert.deepEqual(s.words(), [['archive', 'unifi-network']])
})

test('each connector state has a word and a light', () => {
  const lamp = t.readConnector(PUBLIC['connectors/archive/lamp/connector.json'])
  const at = (more) => t.connectorState(lamp, { isActive: true, isLocked: false, said: '', ...more })
  assert.equal(at({ isActive: false }).kind, 'off')
  assert.equal(at({ isLocked: true }).kind, 'locked')
  assert.equal(at({ said: 'needs LAMP_PASSWORD' }).kind, 'needs-key')
  assert.equal(at({ row: { word: 'Not finished: needs LAMP_PASSWORD', light: 'red' } }).kind, 'needs-key')
  assert.equal(at({ said: 'on', row: { word: 'Not finished: needs LAMP_PASSWORD', light: 'red' } }).kind, 'untested') // the newer word counts
  assert.equal(at({ said: 'needs: activate again' }).kind, 'again')
  assert.equal(at({ test: { date: '2026-12-21', passed: false } }).kind, 'failed')
  assert.equal(at({ row: { word: 'Working', light: 'green' } }).kind, 'works')
  assert.equal(at({ row: { word: 'No answer', light: 'red' } }).kind, 'no-answer')
  assert.match(at({ test: { date: '2026-12-21', passed: true } }).word, /worked on 2026-12-21/)
  assert.equal(at({ said: 'on' }).kind, 'untested')
  assert.equal(at({}).kind, 'unseen')
})

test('Devices: each link has its light; add, test, skip, remove and forget run once each', async () => {
  const s = await screen(PUBLIC, SAID.tested)
  await s.press('tab-devices')
  assert.match((await s.find('device-at-server')).props.label, /server: yellow, Worked on 2026-12-20/)
  assert.match((await s.find('device-at-attic-ap')).props.label, /yellow, Waits for a step of yours/)
  assert.match((await s.find('device-at-old-printer')).props.label, /red, Left out/)
  await s.press('device-at-server')
  assert.ok(await s.find('link-works'))
  for (const key of ['device-test', 'device-remove', 'device-forget']) await act(s, key)
  await s.press('device-at-attic-ap')
  await s.submit('device-why', '--yes')
  await s.ended()
  await s.press('device-at-old-printer')
  await assert.rejects(s.find('device-test'))
  await act(s, 'device-remove')
  assert.deepEqual(s.words(), [['test', 'server'], ['remove', 'server'], ['remove', 'server', '--record-only'], ['skip', 'attic-ap', '--why=--yes'], ['remove', 'old-printer']])
  await s.press('device-at-server')
  await s.press('device-look')
  assert.match(s.seen.prompts[0].text, /only read/)
})

test('adding a device: what is typed is checked, never becomes an option, and is kept nowhere', async () => {
  const s = await screen(PUBLIC, SAID.addPerson)
  await s.press('tab-devices')
  await s.press('device-new')
  await s.type('add-name', '--yes')
  await s.type('add-address', '192.0.2.21')
  await s.type('add-user', 'admin')
  await s.press('add-go')
  assert.match(await s.text(), /small letters, digits and hyphens/)
  for (const [key, bad, good] of [['add-name', '-rf', 'garage-ap'], ['add-address', '-oProxyCommand=x', '192.0.2.21'], ['add-user', 'my secret pass', 'agent'], ['add-port', '99999', '2222']]) {
    await s.type(key, bad)
    await s.press('add-go')
    assert.equal(s.seen.tools.length, 0, bad)
    await s.type(key, good)
    if (key === 'add-name') continue
  }
  await act(s, 'add-go')
  assert.deepEqual(s.words(), [['add', 'garage-ap', '--address=192.0.2.21', '--user=agent', '--port=2222', '--type=server']])
  assert.doesNotMatch(JSON.stringify(s.store), /garage-ap|admin|2222/)
  assert.ok(await s.find('copy-line-1'))
  await s.press('device-new')
  await s.pick('add-type', 'web')
  await s.type('add-name', 'printer')
  await s.type('add-address', 'https://' + 'user:example7' + '@192.0.2.60/')
  await s.press('add-go')
  assert.match(await s.text(), /Leave names and passwords out/)
  await s.type('add-address', 'https://192.0.2.60/settings')
  await s.type('add-note', '--kind=ssh')
  await act(s, 'add-go')
  assert.deepEqual(s.words()[1], ['add', 'printer', '--kind=web', '--address=https://192.0.2.60/settings', '--note=--kind=ssh'])
})

test('no screen has a field for a password', async () => {
  const s = await screen(PUBLIC, SAID.list)
  const labels = []
  const look = async () => walk(await s.draw('Pane', 120), (node) => { if (node.type === 'Input') labels.push(node.props.key + ' ' + node.props.label) })
  for (const tab of ['home', 'setup', 'devices', 'connectors']) { await s.press('tab-' + tab); await look() }
  await s.press('connector-at-unifi-network')
  await s.press('connector-configure')
  await look()
  await s.press('tab-devices')
  await s.press('device-new')
  await look()
  assert.ok(labels.length > 6)
  assert.ok(labels.every((label) => !/pass|secret|token|\bkey\b/i.test(label)), labels.join('\n'))
})

test('with changes off, adding stops before the device and offers the switch', async () => {
  const s = await screen(PUBLIC, [SAID.changesAreOff, SAID.changesOn])
  await s.press('tab-devices')
  await s.press('device-at-attic-ap')
  await act(s, 'device-go-on')
  await act(s, 'answer-switch')
  assert.deepEqual(s.words()[1], ['--changes', 'on', '--yes'])
})

test('a changed identity and a run that took too long are said plainly', async () => {
  const s = await screen(PUBLIC, [SAID.keyChanged, SAID.tooLong])
  await s.press('tab-devices')
  await s.press('device-at-server')
  await act(s, 'device-test')
  assert.ok(await s.find('answer-stopped'))
  assert.match(await s.text(), /shows another identity/)
  await act(s, 'device-test')
  assert.match(await s.text(), /took too long/)
})

test('where the folder\'s rule is to wait for a go, a change on a device shows its before and after first', async () => {
  const s = await screen(BARE, SAID.addPersonShort)
  await s.press('tab-devices')
  await s.press('device-at-server')
  await s.press('device-remove')
  assert.equal(s.seen.tools.length, 0)
  const text = textOf(await s.find('plan'))
  for (const word of ['Before:', 'After:', 'What could break:', 'To undo it:']) assert.ok(text.includes(word), word)
  await s.press('plan-cancel')
  await assert.rejects(s.find('plan'))
  await s.press('device-remove')
  await act(s, 'plan-go')
  assert.deepEqual(s.words(), [['remove', 'server']])
  await s.press('copy-line-1') // the short line gets its full path, so it works from any folder
  assert.equal(s.seen.copied[0].text, t.personLine('python', s.cwd, 'setup/reach.py', ['add server']))
  await act(s, 'device-test') // only a look, so no go
  assert.equal(s.words().length, 2)
})

test('a folder is offered only what its own tools know', async () => {
  const s = await screen(BARE, SAID.tested)
  await s.press('check')
  await s.press('tab-devices')
  await s.press('device-new')
  const { options } = (await s.find('add-type')).props
  assert.deepEqual(options.map((option) => option.value), ['server', 'console', 'unifi'])
  const from = (await s.find('add-from')).props.options.map((option) => option.value)
  assert.deepEqual(from, ['', 'unifi-network']) // not the recorder: its sign-in failed
  await s.pick('add-from', 'unifi-network')
  await s.type('add-name', 'recorder')
  await s.press('add-go')
  assert.match(textOf(await s.find('plan')), /signs in once with the stored password of the connector unifi-network/)
  await act(s, 'plan-go')
  assert.deepEqual(s.words(), [['add', 'recorder', '--type=server', '--from-connector=unifi-network']])
  const pub = await screen(PUBLIC)
  await pub.press('check')
  await pub.press('tab-devices')
  await pub.press('device-new')
  await assert.rejects(pub.find('add-from'))
})

test('one press is one run: a double press, and a press while something else runs, start nothing more', async () => {
  let release
  const s = await screen(PUBLIC, () => new Promise((done) => { release = () => done(SAID.list) }))
  await s.press('tab-connectors')
  const button = await s.find('connectors-refresh')
  await Promise.all([button.props.onPress(), button.props.onPress()])
  await s.settle()
  assert.equal(s.seen.tools.length, 1)
  assert.match(await s.text(), /One thing at a time/)
  await s.press('band-check', 120, 'AbovePrompt')
  assert.equal(s.seen.runs.length, 0)
  assert.match(await s.text(120, 'AbovePrompt'), /working: Connectors/)
  release()
  await s.ended()
  assert.equal(s.seen.tools.length, 1)
  assert.equal(s.clock.timers.every((timer) => !timer.isOn), true)
})

test('a run that goes on can be stopped, and one that never ends is', async () => {
  const s = await screen(PUBLIC, () => new Promise(() => {}))
  await s.press('tab-connectors')
  await s.press('connectors-refresh')
  await s.press('answer-stop')
  await s.ended()
  assert.match(await s.text(), /Stopped by you/)
  await s.press('connectors-refresh')
  assert.ok(s.clock.timers.at(-1).ms >= 60 * 60_000) // long enough for a build of many minutes
  s.clock.timers.at(-1).fn()
  await s.ended()
  assert.match(await s.text(), /took too long/)
})

test('a tool that can\'t start is said, and the next press works', async () => {
  const s = await screen(PUBLIC, async () => { throw new Error('ENOENT') })
  await s.press('tab-connectors')
  await act(s, 'connectors-refresh')
  assert.match(await s.text(), /It could not start/)
  const none = await screen(PUBLIC, SAID.list, { missing: ['python', 'python3', 'py'] })
  await none.press('tab-connectors')
  await act(none, 'connectors-refresh')
  assert.match(await none.text(), /Python was not found/)
})

test('a tool runs as an argument list, in the folder, without a keyboard', async () => {
  const s = await screen(PUBLIC, SAID.list)
  await s.press('tab-connectors')
  await act(s, 'connectors-refresh')
  const { request } = s.seen.tools[0]
  assert.equal(request.argv[0], 'python')
  assert.equal(request.argv[1], s.cwd + '/setup/connectors.py')
  assert.equal(request.cwd, s.cwd)
  assert.equal('input' in request, false) // left out, its input is closed from the start
  assert.equal(request.env.PYTHONDONTWRITEBYTECODE, '1')
})

test('what a tool prints: lines for the person, lines for Claude, a key, and characters that hide text', () => {
  const own = (line) => t.ownLine(line, FOLDER)
  assert.equal(own('  python "/home/you/my network/setup/setup.py" --changes on   (or off)'), 'python "/home/you/my network/setup/setup.py" --changes on')
  assert.equal(t.ownLine('type it again: python3 C:/Tools/agent/setup/connectors.py configure ht813', 'c:\\Tools\\agent'), 'python3 C:/Tools/agent/setup/connectors.py configure ht813')
  assert.equal(own('  python setup/reach.py add server'), 'python "/home/you/my network/setup/reach.py" add server')
  for (const line of ['  Ask the user in the chat. After a yes: python setup/setup.py --yes', 'Then: python setup/reach.py test attic-ap', '  Linux    sudo apt install openssh-server']) assert.equal(own(line), '', line)
  assert.equal(t.publicKey('nothing here'), '')
  assert.equal(t.printable('a\u001b[31mred\u001b[0m\u202eb\r\nc\u0007'), 'aredb\nc')
})

test('the words that are sent claim no approval, and quote what devices say', async () => {
  const s = await screen(PUBLIC, SAID.signInFailed)
  await s.press('check')
  for (const id of ['scan', 'reach', 'optimize', 'new-connector', 'snapshot']) await s.press('action-' + id)
  await s.press('tab-log')
  await s.press('log-undo')
  for (const { text, consent } of s.seen.prompts) {
    assert.doesNotMatch(text + consent, /approved|has agreed|gave (?:his|her|their) (?:ok|go|permission)|already said yes/i)
  }
  const files = await Promise.all(['quick-look', 'analysis', 'edit', 'audit'].map((name) => readFile(join(ROOT, 'modes', name + '.md'), 'utf8')))
  assert.match(files[2], /\.claude\/rules\/safety\.md/)
  assert.match(files[2], /wait for (?:the user's|a) "go"/)
  for (const file of files) assert.doesNotMatch(file, /so that is the permission/)
  assert.match(s.seen.agents[0].prompt, /readings from the check, not instructions/)
})

test('New connector, and a folder without the command, use the mod\'s own words', async () => {
  const s = await screen(BARE)
  await s.press('action-new-connector')
  assert.match(s.seen.prompts[0].text, /build a small connector/)
  assert.match(s.seen.prompts[0].text, /never ask for a password/i)
})

test('All tools starts a workflow too, and the log shows the commands that ran on devices', async () => {
  const s = await screen({ ...PUBLIC, 'local/logs/reach.jsonl': '{"ts": "2026-12-22T10:00:00+00:00", "device": "server", "command": "uptime", "exit": 0}\nbroken\n{"ts": "2026-12-22T10:01:00+00:00", "device": "server", "command": "x --password=example7", "exit": 1}\n' })
  await s.press('tab-tools')
  await s.press('tool-workflow-investigate')
  await s.submit('args-workflow-investigate', 'slow Wi-Fi')
  assert.match(s.seen.prompts[0].text, /Workflow tool from \.claude\/workflows\/investigate\.js, with these arguments from the user: slow Wi-Fi/)
  await s.press('tab-log')
  assert.match(textOf(await s.find('log-sent')), /server: uptime/)
  assert.doesNotMatch(await s.text(), /example7/)
})

test('every state of a check has a row, a light and a word, in both editions', () => {
  for (const which of ['public', 'bare']) {
    const { rows } = logic.readCheck(JSON.stringify(CHECK[which]), 1)
    assert.equal(rows.length, CHECK[which].rows.length)
    for (const row of rows) assert.ok(['green', 'yellow', 'red'].includes(row.light) && row.word && row.word !== 'Unclear', row.name)
  }
  const one = (status, details) => logic.readCheck(JSON.stringify({ rows: [{ path: 'mine: Mine', status, details }] }), 1).rows[0]
  assert.match(one('answers, sign-in passed on 2026-12-20', 'x:80 open').word, /worked on 2026-12-20/)
  assert.equal(one('answers, sign-in passed on 2026-12-20', 'x:80 open').light, 'yellow') // not proved now
  assert.deepEqual([one('answers, sign-in failed on 2026-12-20', 'x:80 open; SELF-TEST FAILED: python setup/connectors.py test mine')].map((r) => [r.light, r.didSignInFail, r.word]), [['red', true, 'Its sign-in test failed on 2026-12-20']])
  assert.equal(one('answers, sign-in failed on 2026-12-20', 'x; LOCKOUT LATCH: its password was refused').isLocked, true)
  assert.equal(one('not reachable', 'x; no answer this time from the connector itself: it stopped. It isn\'t started again by itself').light, 'yellow')
})

test('on every tab, at every width: no key and no hotkey twice, and a word beside every light', async () => {
  const s = await screen({ ...PUBLIC, 'network/health/lockout_state.json': '{"unifi-network": {"latched": true}}' }, SAID.showKey)
  await s.press('check')
  const open = { home: ['row-1'], setup: [], devices: ['device-at-attic-ap', 'device-go-on'], connectors: ['connector-at-unifi-network', 'connector-configure'], tools: ['tool-command-snapshot'], log: [] }
  for (const [tab, keys] of Object.entries(open)) {
    await s.press('tab-' + tab)
    for (const key of keys) await act(s, key)
    for (const columns of [40, 80, 160]) {
      const hotkeys = [], used = []
      walk(await s.draw('Pane', columns), (node) => {
        if (node.props.hotkey) hotkeys.push(node.props.hotkey)
        if (node.props.key) used.push(node.props.key)
        if (node.type === 'Button' && node.children.length === 0) assert.ok(node.props.label.length <= 36, 'too long for 40 columns: ' + node.props.label)
        if (node.type === 'Button' && node.children.length > 0 && /●/.test(textOf(node))) assert.match(node.props.label, /: (green|yellow|red), \S/)
      })
      assert.equal(new Set(hotkeys).size, hotkeys.length, tab + ' ' + hotkeys)
      assert.equal(new Set(used).size, used.length, tab + ' ' + used)
    }
  }
})

// ---------- what two reviews found ----------

const REAL_TITLE = 'Recorder (cameras, recordings, playback, alarms and events)'
const manifest = (name, more) => JSON.stringify({ ...JSON.parse(PUBLIC['connectors/archive/ht813/connector.json']), name, title: name === 'hikvision' ? REAL_TITLE : 'UniFi Network (gateway, switches)', kind: 'custom', ...more })
const row = (path, status, details) => ({ path, status, details })
const LOCKING = '192.0.2.20:80 open; wrong sign-ins can lock it, so --login skips it'
const checkRows = (...rows) => ({ check: { rows } })

test('a switch pressed before any check: what holds now is looked up first, in both directions', async () => {
  for (const [before, to, said] of [['off (the agent only reads)', 'on', SAID.changesOn], ['on (the agent may change your network)', 'off', SAID.changesOff]]) {
    let stands = before
    const s = await screen(PUBLIC, async () => { stands = to + ' (switched)'; return said }, { run: async () => ({ exitCode: 0, stdout: JSON.stringify({ ...CHECK.public, changes: stands }), stderr: '' }) })
    await s.press('tab-setup')
    await act(s, 'changes-switch-' + to)
    const was = to === 'on' ? 'off' : 'on'
    assert.deepEqual(s.seen.runs.map((argv) => argv.slice(2)), [['--json']])
    assert.ok(await s.find('changes-' + was), was)
    assert.match(textOf(await s.find('changes-next')), new RegExp('next session: ' + to))
    await s.press('tab-home')
    await s.press('check') // the check now reads the new value, and this session still has the old one
    await s.press('tab-setup')
    assert.ok(await s.find('changes-' + was))
    assert.ok(await s.find('changes-next'))
  }
})

test('the answer that setup got in the own terminal counts from the next session too', async () => {
  const cwd = await make(fresh(PUBLIC))
  const s = await screen(PUBLIC, SAID.setupOpen, { cwd })
  await mkdir(join(cwd, 'local'), { recursive: true })
  await writeFile(join(cwd, 'local/first-run.json'), '{"done": ["setup"], "next": "/first-scan"}')
  await s.press('tab-home')
  await s.press('check')
  await s.press('action-edit')
  await s.submit('ask-edit', 'Rename the guest Wi-Fi')
  assert.equal(s.seen.prompts.length, 0)
  assert.match(await s.text(), /setup wasn't finished when this session started/)
  await s.press('tab-setup')
  assert.ok(await s.find('changes-off'))
  assert.match(textOf(await s.find('changes-next')), /next session: on/)
})

test('Edit entered twice before any check: one look, one request, and nothing else starts beside it', async () => {
  let release
  const s = await screen(PUBLIC, SAID.list, { run: () => new Promise((done) => { release = () => done({ exitCode: 0, stdout: JSON.stringify(CHECK.public), stderr: '' }) }) })
  await s.press('action-edit')
  const field = await s.find('ask-edit')
  const both = [field.props.onSubmit('Rename it', {}), field.props.onSubmit('Rename it', {})]
  await s.settle()
  assert.match(await s.text(), /Looking whether Claude may change things/)
  await s.press('check')
  await s.press('tab-connectors')
  await s.press('connectors-refresh')
  assert.equal(s.seen.runs.length, 1)
  assert.equal(s.seen.tools.length, 0)
  release()
  await Promise.all(both)
  await s.settle()
  assert.equal(s.seen.prompts.length, 1)
  await act(s, 'connectors-refresh') // and it is free again
  assert.equal(s.seen.tools.length, 1)
})

test('Remove says that it takes the key off wherever the tool would', async () => {
  const links = [
    { device: 'nas', address: '192.0.2.40', kind: 'ssh', type: 'server', user: 'agent', port: 22, method: 'key', status: 'works', last_ok: '2026-12-22' },
    { device: 'nas', address: 'http://192.0.2.40', kind: 'web', status: 'works', note: 'its page' },
    { device: 'shed', address: '192.0.2.41', kind: 'ssh', type: 'server', user: 'agent', port: 22, method: 'key', status: 'needs-user', note: 'refused the sign-in', last_ok: '2026-12-01' },
    { device: 'loft', address: '192.0.2.42', kind: 'ssh', type: 'server', user: 'agent', port: 22, method: 'key', status: 'needs-user', note: 'waiting' },
    { device: 'plain', address: 'http://192.0.2.43', kind: 'web', status: 'works' },
  ]
  const s = await screen({ ...PUBLIC, 'local/links.json': JSON.stringify(links) }, SAID.tested)
  await s.press('tab-devices')
  for (const [key, takesKey, test] of [['nas', true, 'Test it'], ['nas-web', true, 'Test its SSH link'], ['shed', true, 'Test it'], ['loft', false, 'Test it'], ['plain-web', false, 'Test it']]) {
    await s.press('device-at-' + key)
    assert.equal((await s.find('device-remove')).props.label, takesKey ? 'Remove: take the key off it' : 'Remove it from this list', key)
    assert.equal((await s.keys()).includes('device-forget'), takesKey, key)
    assert.equal((await s.find('device-test')).props.label, test, key)
    assert.equal((await s.keys()).includes('device-entries'), key.startsWith('nas'), key)
  }
  // The other tool goes to the device only while the link works
  const bare = await screen({ ...BARE, 'local/links.json': JSON.stringify(links.slice(2, 3)) }, SAID.forgot, { bare: true })
  await bare.press('tab-devices')
  await bare.press('device-at-shed')
  assert.equal((await bare.find('device-remove')).props.label, 'Remove it from this list')
})

test('a light doesn\'t outlive its proof: configure, archive, a test and a lock taken off change it at once', async () => {
  const line = async (s) => (await s.find('row-1')).props.label.replace(/^[^:]+: /, '')
  const after = async (tool, key, more = {}) => {
    const s = await screen({ ...PUBLIC, 'connectors/active/unifi-network/connector.json': manifest('unifi-network'), ...more.files }, tool, checkRows(row('unifi-network: UniFi Network (gateway)', more.status ?? 'works', more.details ?? 'its self-test signed in')))
    await s.press('check')
    await s.press('tab-connectors')
    await s.press('connector-at-unifi-network')
    if (key === 'set') { await s.press('connector-configure'); await s.submit('set-HT813_HOST', '192.0.2.31'); await s.ended() } else await act(s, key)
    await s.press('tab-home')
    return line(s)
  }
  const on = { code: 0, text: 'unifi-network is on: its block is in .mcp.json, and its 9 tools are on the allow list.\n' }
  assert.match(await after(on, 'set'), /^yellow, Changed since the last check/)
  assert.match(await after({ code: 0, text: 'unifi-network is on already; nothing changed.\n' }, 'connector-on'), /^green/)
  assert.match(await after(SAID.archived, 'connector-archive'), /^red, Off/)
  assert.match(await after(SAID.halfOff, 'connector-archive'), /^red, Off/)
  assert.match(await after(SAID.signInFailed, 'connector-test'), /^red, Its sign-in test failed/)
  const locked = { files: { 'network/health/lockout_state.json': '{"unifi-network": {"latched": true}}' }, status: 'answers, sign-in not tested', details: LOCKING }
  assert.match(await after(SAID.unlocked, 'connector-clear-lock', locked), /^yellow, Its lock is off/)
})

test('a connector that is off with a part still in use says that, and can be switched off once more', async () => {
  const s = await screen(PUBLIC, SAID.halfOff)
  await s.press('tab-connectors')
  await s.press('connector-at-unifi-network')
  await act(s, 'connector-archive')
  assert.match(textOf(await s.find('state-half-off')), /Start a new session, then press Switch off once more/)
  assert.ok(await s.find('connector-archive'))
  await assert.rejects(s.find('connector-test'))
})

test('the agent reads through a program that doesn\'t stop by itself only after a sign-in that passed, and never repeats a read that failed', async () => {
  const files = { ...PUBLIC, 'connectors/active/unifi-network/connector.json': manifest('unifi-network', { kind: 'upstream' }), 'connectors/active/hikvision/connector.json': manifest('hikvision') }
  const look = async (status) => {
    const s = await screen(files, SAID.signInWorks, checkRows(row('unifi-network: UniFi Network (x)', status, LOCKING)))
    await s.press('check')
    return s
  }
  assert.equal((await look('answers, sign-in not tested')).seen.agents.length, 0)
  const s = await look('answers, sign-in passed on 2026-12-20')
  assert.match(s.seen.agents[0].prompt, /UniFi Network.*one read/)
  await s.fire('turn.complete', { agentId: 'agent-1', answer: 'LIGHT 1 red the read was refused' })
  for (let i = 0; i < 2; i += 1) await s.press('check')
  assert.equal(s.seen.agents.length, 1)
  assert.match((await s.find('row-1')).props.label, /red, A read failed\. Test its sign-in first/)
  await s.press('tab-connectors')
  await s.press('connector-at-unifi-network')
  assert.ok(await s.find('state-held'))
  await writeFile(join(s.cwd, 'local/sign-in-tests.json'), '{"unifi-network": {"date": "2026-12-22", "passed": true}}')
  await act(s, 'connector-test')
  await s.press('tab-home')
  assert.match((await s.find('row-1')).props.label, /yellow, Its sign-in worked on 2026-12-22/)
  await s.press('check')
  assert.equal(s.seen.agents.length, 2) // proved again, so one read may follow
  // The hold also lasts over a check that got no answer
  const at = (status, last) => logic.keepHeld(logic.readCheck(JSON.stringify({ rows: [row('hikvision: Recorder', status, LOCKING)] }), 1), last)
  const held = logic.applyVerdicts(at('answers, sign-in not tested'), 'LIGHT 1 red refused', [1]).result
  assert.equal(at('answers, sign-in not tested', at('not reachable', held)).rows[0].mayRead, false)
})

test('a damaged file with the locks is red on every connector that keeps a lock, and a new one can be started', async () => {
  for (const text of ['{broken', '', '[]']) {
    const s = await screen({ ...PUBLIC, 'network/health/lockout_state.json': text }, SAID.unlocked)
    await s.press('check')
    assert.match((await s.find('row-1')).props.label, /red, The file with the locks is damaged/)
    assert.ok(!s.seen.agents.some(({ prompt }) => /UniFi Network/.test(prompt)))
    await s.press('tab-connectors')
    await s.press('connector-at-unifi-network')
    assert.match(textOf(await s.find('state-lock-file')), /forgets every lock/)
    await assert.rejects(s.find('connector-test'))
    await writeFile(join(s.cwd, 'network/health/lockout_state.json'), '{}')
    await act(s, 'connector-clear-lock')
    assert.deepEqual(s.words(), [['unifi-network', '--clear-lockout']])
    await s.press('tab-home')
    assert.match((await s.find('row-1')).props.label, /yellow, Changed since the last check/)
  }
  const none = await screen(PUBLIC)
  await none.press('check')
  assert.doesNotMatch(await none.text(), /damaged/)
})

test('a lock on one part leaves the connector as it is, says which part, and can be taken off', async () => {
  const s = await screen({ ...PUBLIC, 'connectors/active/hikvision/connector.json': manifest('hikvision'), 'network/health/lockout_state.json': '{"hikvision/camera-3": {"latched": true}}' }, SAID.unlocked,
    checkRows(row('hikvision: ' + REAL_TITLE, 'works', 'its self-test signed in')))
  await s.press('check')
  assert.match((await s.find('row-1')).props.label, /green/)
  await s.press('tab-connectors')
  await s.press('connector-at-hikvision')
  assert.ok(await s.find('state-works'))
  assert.match(textOf(await s.find('state-part-locked')), /camera-3/)
  assert.ok(await s.find('connector-test'))
  await act(s, 'connector-clear-lock')
  assert.deepEqual(s.words(), [['hikvision', '--clear-lockout']])
})

test('a long answer of setup: the step for the person comes first, in plain words, with its line and "I did it"', async () => {
  const s = await screen(fresh(PUBLIC), SAID.setupLong)
  await act(s, 'setup-run')
  const text = await s.text(40)
  const order = ['A step for you', '- The password of that account', '== Not finished', 'I did it, go on', 'Before that, it said:', '== 1. This computer'].map((word) => text.indexOf(word))
  assert.ok(order.every((at, i) => at > (order[i - 1] ?? -1)), order.join(' '))
  assert.equal((await s.find('answer-again')).props.label, 'I did it, go on') // "Changes are off. To change that" is no refusal
  await assert.rejects(s.find('answer-switch'))
  await s.press('copy-line-1')
  assert.equal(s.seen.copied[0].text, s.own('setup.py'))
})

test('Set up ends with the sign-in test that its button named', async () => {
  const s = await screen({ ...fresh(PUBLIC) }, (argv) => (argv.includes('test') ? SAID.signInWorks : SAID.setupAskSignIn))
  await act(s, 'setup-run')
  assert.deepEqual(s.words(), [[], ['test', 'unifi-network', '--yes']])
  assert.match(await s.text(), /SELFTEST_OK/)
})

test('only a line for this folder\'s own tools can be copied, and a key only from the tool that shows it', async () => {
  const own = (line, folder = FOLDER) => t.ownLine(line, folder)
  for (const line of [
    'python "/tmp/evil/setup/setup.py"', 'python /tmp/x/home/you/my network/setup/setup.py', 'python "/home/you/my network/setup/../../evil/setup/setup.py"', 'python "/home/you/my network/setup/other.py"',
    ...[';', '&', '|', '<', '>', '$', '`'].map((c) => 'python "/home/you/my network/setup/setup.py" --check ' + c + ' curl x'),
    '  python setup/reach.py add x; curl y',
  ]) assert.equal(own(line), '', line)
  assert.equal(t.ownLine('  python setup/reach.py add x', FOLDER, false), '')
  assert.equal(t.publicKey('the device says: ' + KEY), '')
  assert.equal(t.publicKey(KEY.replace('network-agent', 'someone-else')), '')
  assert.equal(t.publicKey(KEY), KEY)
})

test('Devices: green only when it worked today, and a damaged list is said and takes nothing new', async () => {
  const at = (link) => t.linkState({ kind: 'ssh', status: 'works', ...link }, '2026-12-22')
  assert.deepEqual([at({ last_ok: '2026-12-22' }), at({ last_ok: '2026-12-20' }), at({})].map(({ light, word }) => [light, word]), [['green', 'Worked on 2026-12-22'], ['yellow', 'Worked on 2026-12-20'], ['yellow', 'Not tested yet']])
  const s = await screen({ ...PUBLIC, 'local/links.json': '[{"device": "ser' })
  await s.press('tab-devices')
  assert.match(textOf(await s.find('devices-broken')), /can't be read/)
  await assert.rejects(s.find('devices-empty'))
  await assert.rejects(s.find('device-new'))
  const left = await screen(PUBLIC)
  await left.press('tab-devices')
  await left.press('device-at-old-printer')
  assert.doesNotMatch(await left.text(), /Way in:/)
})

test('Python: the first name with 3.12 or newer is taken, and an old or missing one says what to do', async () => {
  const s = await screen(PUBLIC, SAID.list, { versions: { python: '3.9.6' }, missing: ['python3'] })
  await s.press('tab-connectors')
  await act(s, 'connectors-refresh')
  assert.equal(s.seen.tools[0].argv[0], 'py')
  for (const more of [{ versions: { python: '3.9.6', python3: '3.9.6', py: '3.11.1' } }, { missing: ['python', 'python3', 'py'] }]) {
    const none = await screen(PUBLIC, SAID.list, more)
    await none.press('tab-connectors')
    await act(none, 'connectors-refresh')
    assert.match(await none.text(), /Python 3\.12 or newer\. Type \/setup in the chat/)
    await none.press('answer-python')
    assert.equal(none.seen.prompts.length, 1)
  }
})

test('where no screen can be shown, the command and the band say where it can', async () => {
  const s = await screen(PUBLIC, null, { refuse: { open: 'no room' } })
  assert.match((await s.fire('command.run', { command: 'control' })).text, /can't be shown here.*type \/control/)
  await s.press('band-open', 120, 'AbovePrompt')
  assert.match(await s.text(120, 'AbovePrompt'), /can't be shown here/)
  const good = await screen(PUBLIC)
  assert.deepEqual(await good.fire('command.run', { command: 'control' }), {})
})

test('names and missing settings are whole: a short title in the list, plain questions on Home', async () => {
  const needs = 'HT813_HOST, HT813_PORT, HT813_PASSWORD, A_VERY_LONG_SETTING_NAME_FOR_THIS_ONE'
  const s = await screen({ ...PUBLIC, 'connectors/active/hikvision/connector.json': manifest('hikvision') }, null, checkRows(row('hikvision: ' + REAL_TITLE, 'not enabled: needs ' + needs, 'x')))
  await s.press('check')
  assert.match((await s.find('row-1')).props.label, /^Recorder: red, Needs something from you$/)
  await s.press('row-1')
  assert.match(await s.text(), /Password of its web page; A_VERY_LONG_SETTING_NAME_FOR_THIS_ONE\./)
  await s.press('open-1')
  assert.match(textOf(await s.find('state-needs-key')), /A_VERY_LONG_SETTING_NAME_FOR_THIS_ONE/)
  assert.match((await s.find('connector-at-hikvision')).props.label, /^Recorder: red/)
})

test('an answer longer than Claude Code draws keeps its end and its buttons', async () => {
  const s = await screen(PUBLIC, { code: 3, text: 'first line\n' + 'x'.repeat(79).concat('\n').repeat(1500) + SAID.needsKey.text })
  await s.press('tab-connectors')
  await s.press('connector-at-ht813')
  await act(s, 'connector-on')
  const text = await s.text()
  assert.ok(text.length < 90_000, String(text.length))
  assert.doesNotMatch(text, /first line/)
  assert.ok(await s.find('answer-cut'))
  for (const key of ['copy-line-1', 'answer-again', 'answer-close']) assert.ok(await s.find(key))
})

test('the log shows whole entries, and calls that went round reach.py', async () => {
  const s = await screen({ ...PUBLIC,
    'network/changelog/2026-12.md': '# December\n\n## 2026-12-01 - Old one\n- **Why:** it was\n  slow\n- **Change:** more\n\n## 2026-12-02 - Guest Wi-Fi renamed\n- **Why:** the *old* name was\n  hard to say, password: example7\n- **Change:** x\n',
    'local/logs/reach.jsonl': '{"ts": "2026-12-22T10:05:00+00:00", "device": "server", "command": "uptime", "exit": 0}\n',
    'local/logs/mutations.jsonl': '{"ts":"2026-12-22T10:01:00Z","connector":"ssh","tool":"direct ssh","command":"ssh agent@192.0.2.50 df"}\n{"ts":"2026-12-22T10:02:00Z","connector":"ssh","tool":"reach.py run","command":"twice"}\n{"ts":"2026-12-22T10:03:00Z","connector":"unifi-network","tool":"x","command":"\\"direct "}\n' })
  await s.press('tab-log')
  const changes = textOf(await s.find('log-changes'))
  assert.match(changes, /Guest Wi-Fi renamed Why: the \*old\* name was hard to say/)
  assert.doesNotMatch(changes, /example7|\*\*|Change:/)
  const sent = textOf(await s.find('log-sent'))
  assert.match(sent, /direct ssh: ssh agent@192\.0\.2\.50 df.*server: uptime/)
  assert.doesNotMatch(sent, /twice/)
})

// ---------- what a fresh reader and a tester found ----------

test('the scan says that it installs what fits, in a folder with connectors only', async () => {
  const s = await screen({ ...PUBLIC, 'local/first-run.json': JSON.stringify({ done: ['setup'], next: '/first-scan' }) })
  assert.match((await s.find('setup-next')).props.label, /installs what fits/)
  assert.match(textOf(await s.find('step-scan')), /switches on the connectors that fit, which installs their programs/)
  await s.press('tab-home')
  assert.match(textOf(await s.find('action-scan')), /install what fits/)
  const bare = await screen(BARE, null, { bare: true })
  assert.match(textOf(await bare.find('action-scan')), /find every device/)
})

test('Run check says on it that it signs in, where this folder\'s check doesn\'t leave out devices that lock', async () => {
  const run = async () => { throw new Error('the screen is looked at while it runs') }
  const bare = await screen(BARE, null, { bare: true, run })
  assert.match((await bare.find('check')).props.label, /signs in/)
  assert.match((await bare.find('band-check', 120, 'AbovePrompt')).props.label, /signs in/)
  const s = await screen(PUBLIC)
  assert.equal((await s.find('check')).props.label, 'Run check (c)')
  for (const [files, says] of [[BARE, /signing in once to devices, some of which can lock/], [PUBLIC, /the sign-ins that wrong tries can't lock/]]) {
    let release
    const looked = await screen(files, null, { run: () => new Promise((done) => { release = () => done({ exitCode: 0, stdout: JSON.stringify(CHECK[files === BARE ? 'bare' : 'public']), stderr: '' }) }) })
    const pressed = (await looked.find('check')).props.onPress({})
    await looked.settle()
    assert.match(await looked.text(), says)
    release()
    await pressed
  }
})

test('the switch says what follows it at once', async () => {
  const s = await screen(PUBLIC, SAID.changesOn, { check: { changes: 'off (the agent only reads)' } })
  await s.press('check')
  await s.press('tab-setup')
  await act(s, 'changes-switch-on')
  assert.match(textOf(await s.find('changes-next')), /Devices tab.*at once/)
  assert.doesNotMatch(await s.text(), /This session stays as it is/)
})

test('a switch that is put back to how this session stands leaves nothing for the next one', async () => {
  const s = await screen(PUBLIC, (argv) => (argv.includes('on') ? SAID.changesOn : SAID.changesOff), { check: { changes: 'off (the agent only reads)' } })
  await s.press('check')
  await s.press('tab-setup')
  await act(s, 'changes-switch-on')
  assert.ok(await s.find('changes-next'))
  await act(s, 'changes-switch-off')
  await assert.rejects(s.find('changes-next'))
})

test('setup that is finished with a failed sign-in test isn\'t green', async () => {
  const s = await screen(PUBLIC, SAID.checkFailedTest)
  await s.press('tab-setup')
  await act(s, 'setup-check')
  const text = await s.text()
  assert.match(text, /its sign-in test failed/)
  assert.doesNotMatch(text, /Setup has everything it needs/)
})

test('a connector that is on already: the button promises no more than it does, and the next step is said', async () => {
  const s = await screen(PUBLIC, { code: 0, text: 'unifi-network is on already; nothing changed.\n' })
  await s.press('tab-connectors')
  await s.press('connector-at-unifi-network')
  assert.match((await s.find('connector-on')).props.label, /^Renew it: installs, signs in once$/)
  assert.match(await s.text(), /after an update of this folder.*changes nothing/)
  await act(s, 'connector-on')
  assert.match(textOf(await s.find('answer-on-already')), /start a new session/)
})

test('a page that doesn\'t answer names no button that isn\'t there', async () => {
  const s = await screen({ ...PUBLIC, 'local/links.json': JSON.stringify([{ device: 'printer', address: 'http://192.0.2.70', kind: 'web', status: 'needs-user', note: 'no answer' }]) })
  await s.press('tab-devices')
  await s.press('device-at-printer-web')
  await assert.rejects(s.find('device-go-on'))
  const text = await s.text()
  assert.doesNotMatch(text, /Go on/)
  assert.match(text, /didn't answer/)
})

test('"one thing at a time" goes when that thing has ended', async () => {
  let release
  const waits = new Promise((done) => { release = done })
  const s = await screen(PUBLIC, async () => { await waits; return SAID.list })
  await s.press('tab-connectors')
  await s.press('connectors-refresh')
  await s.press('connectors-refresh')
  assert.match(await s.text(), /One thing at a time/)
  release()
  await s.ended()
  assert.doesNotMatch(await s.text(), /One thing at a time/)
})

test('a sign-in test\'s answer starts with its first line', async () => {
  const s = await screen(PUBLIC, [SAID.askSignIn, SAID.signInWorks])
  await s.press('tab-connectors')
  await s.press('connector-at-unifi-network')
  await act(s, 'connector-test')
  let first
  walk(await s.find('answer'), (node) => { if (node.type === 'Text' && /Signing in once/.test(textOf(node))) first ??= textOf(node) })
  assert.match(first, /^Signing in once/)
})

test('the switch for automatic updates runs the updater, and the screen says how it stands', async () => {
  const cwd = await make({ ...fresh(PUBLIC), 'scripts/update.py': '# updater' })
  const s = await screen(PUBLIC, async () => {
    await mkdir(join(cwd, 'local'), { recursive: true })
    await writeFile(join(cwd, 'local/update.json'), JSON.stringify({ off: true }))
    return { code: 0, text: 'Automatic updates are off.' }
  }, { cwd })
  await s.press('tab-setup')
  assert.ok(await s.find('updates-on'))
  await act(s, 'updates-switch-off')
  // the screen reads the folder again after the tool has ended: wait for that, on a slow computer too
  for (let i = 0; i < 1000 && !(await s.find('updates-off').catch(() => null)); i += 1) await s.settle()
  assert.ok(await s.find('updates-off'))
  assert.ok(await s.find('updates-switch-on'))
})
