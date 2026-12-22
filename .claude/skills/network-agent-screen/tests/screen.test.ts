// The screen inside Claude Code's own engine:  claude plugin test <this folder>
// The kit has no way to write a file, so the Node tests write the list of drawn keys.
import { describe, expect, test } from 'claude-code/testing'
import { session } from './session'
import { CHECK, KEY, BARE, PUBLIC, SAID, fresh } from './fixture.js'

const LOCKED = { ...PUBLIC, 'network/health/lockout_state.json': '{"unifi-network": {"latched": true}}' }
const WIDTHS = [40, 80, 160]
const press = async (ui: any, ...keys: string[]) => { for (const key of keys) await ui.press({ key }) }
const has = async (ui: any, key: string) => (await ui.findAll({ key })).length > 0
const said = async (ui: any) => JSON.stringify(await ui.drawn())

describe('drawing', () => {
  for (const [edition, files, tabs] of [
    ['public', PUBLIC, ['home', 'setup', 'devices', 'connectors', 'tools', 'log']],
    ['bare', BARE, ['home', 'devices', 'tools', 'log']],
  ] as const) {
    for (const surface of ['terminal', 'desktop', 'vscode', 'mobile']) {
      test(edition + ': every tab at 40, 80 and 160 columns, ' + surface, { timeoutMs: 30_000 }, async ($, on) => {
        const { ui, mount, keys } = await session($, on, files as any, { surface, isBare: edition === 'bare' })
        await press(ui, 'check')
        await ui.unmount()
        for (const columns of WIDTHS) {
          const pane = await mount(columns, surface)
          expect((await keys(pane)).filter((key) => key.startsWith('tab-'))).toEqual(tabs.map((tab) => 'tab-' + tab))
          for (const tab of tabs) {
            await press(pane, 'tab-' + tab)
            const drawn = await keys(pane)
            expect(new Set(drawn).size).toBe(drawn.length)
            const hotkeys = (await pane.findAll({ type: 'Button' })).map((node: any) => node.props.hotkey).filter(Boolean)
            expect(new Set(hotkeys).size).toBe(hotkeys.length)
            for (const node of await pane.findAll({ type: 'Button' })) expect(String(node.props.label).length > 0).toBe(true)
          }
          await pane.unmount()
        }
      })
    }
  }
})

// Walks a tab: presses every button it finds, and every button that those presses bring up
async function pressAll($: any, on: any, files: any, tab: string, opener: string[], options: any) {
  const { ui, seen, keys } = await session($, on, files, options)
  await press(ui, 'tab-home', 'check', 'tab-' + tab, ...opener)
  const done = new Set<string>()
  let before: string[] = []
  for (let round = 0; round < 200; round += 1) {
    const buttons = (await ui.findAll({ type: 'Button' })).map((node: any) => node.key).filter(Boolean)
    // What the last press brought up comes first: another press can take it away again
    const open = buttons.filter((key: string) => !done.has(key) && !key.startsWith('tab-'))
    const next = open.find((key: string) => !before.includes(key)) ?? open[0]
    before = buttons
    if (!next) {
      // A press can hide its neighbours: open the tab again, and stop when that brings nothing new
      await press(ui, 'tab-' + tab)
      for (const key of opener) if (await has(ui, key)) await press(ui, key)
      const left = (await ui.findAll({ type: 'Button' })).map((node: any) => node.key).filter((key: string) => key && !done.has(key) && !key.startsWith('tab-'))
      if (left.length === 0) return { done, seen, keys }
      continue
    }
    done.add(next)
    await press(ui, next)
  }
  throw new Error('it did not end')
}

describe('every button can be pressed', () => {
  const cases: [string, any, string, string[], any, string[]][] = [
    ['Home', PUBLIC, 'home', [], {}, ['check', 'agent-switch', 'action-scan', 'action-new-connector', 'mode-audit', 'row-1', 'fix-1']],
    ['Home of the other edition', BARE, 'home', [], { isBare: true }, ['action-snapshot', 'row-5', 'fix-4']],
    ['Setup', PUBLIC, 'setup', [], { answers: [SAID.changesOn] }, ['setup-check', 'setup-refresh', 'changes-switch-on', 'changes-switch-off']],
    ['Setup, first run', fresh(PUBLIC), 'setup', [], { answers: [SAID.setupPerson] }, ['setup-run', 'copy-line-1', 'answer-close']],
    ['Devices', PUBLIC, 'devices', ['device-at-attic-ap'], { answers: [SAID.showKey] }, ['device-go-on', 'copy-key', 'answer-again', 'device-new', 'add-go']],
    ['Devices, a working one', PUBLIC, 'devices', ['device-at-server'], { answers: [SAID.addPerson] }, ['device-test', 'device-add-again', 'device-look', 'device-remove', 'device-forget']],
    ['Devices of the other edition', BARE, 'devices', ['device-at-server'], { isBare: true, answers: [SAID.tested] }, ['device-remove', 'plan-go']],
    ['Connectors', PUBLIC, 'connectors', ['connector-at-unifi-network'], { answers: [SAID.signInFailed] }, ['connector-test', 'connector-configure', 'connector-copy', 'connector-archive', 'connectors-new', 'connectors-refresh']],
    ['Connectors, one that is off', PUBLIC, 'connectors', ['connector-at-ht813'], { answers: [SAID.needsKey] }, ['connector-on', 'copy-line-1']],
    ['Connectors, a locked one', LOCKED, 'connectors', ['connector-at-unifi-network'], { answers: [SAID.unlocked] }, ['connector-clear-lock', 'connector-configure']],
    ['All tools', PUBLIC, 'tools', [], {}, ['tool-command-snapshot', 'tool-skill-solve', 'tool-workflow-investigate']],
    ['Log', PUBLIC, 'log', [], {}, ['log-undo']],
  ]
  for (const [name, files, tab, opener, options, expected] of cases) {
    test(name, { timeoutMs: 30_000 }, async ($, on) => {
      const { done } = await pressAll($, on, files, tab, opener, options)
      for (const key of expected) expect([...done]).toContain(key)
    })
  }
})

test('a whole first run', { timeoutMs: 30_000 }, async ($, on) => {
  const { ui, seen, files } = await session($, on, fresh(PUBLIC), { answers: [SAID.setupInstall, SAID.setupPerson] })
  const put = (done: string[], next: string) => { files['local/first-run.json'] = JSON.stringify({ done, next, optimize_offered: false }) }
  expect(await has(ui, 'setup-run')).toBe(true) // the screen starts here
  await press(ui, 'setup-run')
  expect(seen.tools).toEqual([[], ['--yes']])
  await press(ui, 'copy-line-1')
  expect(seen.copied[0]).toBe('python "/home/you/my network/setup/setup.py"')
  put(['setup'], '/first-scan') // the person ran it in their own terminal
  await press(ui, 'setup-refresh')
  expect(await said(ui)).toContain('Set up this computer: done')
  expect(await said(ui)).toContain('Start a new session: next')
  put(['setup', 'first-scan'], '/reach')
  await press(ui, 'setup-refresh')
  put(['setup', 'first-scan', 'reach'], '')
  await press(ui, 'setup-refresh')
  expect(await has(ui, 'first-run-finished')).toBe(true)
  await press(ui, 'optimize-yes')
  expect(seen.prompts.length).toBe(1)
  expect(JSON.parse(files['local/first-run.json']).optimize_offered).toBe(true)
  expect(await has(ui, 'optimize-offer')).toBe(false)
})

test('a missing key: the state, the line for the own terminal, and no sign-in test', async ($, on) => {
  const { ui, seen } = await session($, on, { ...PUBLIC, 'connectors/active/ht813/connector.json': PUBLIC['connectors/archive/ht813/connector.json'] }, { answers: [SAID.list] })
  await press(ui, 'tab-connectors', 'connectors-refresh', 'connector-at-ht813')
  expect(await has(ui, 'state-needs-key')).toBe(true)
  expect(await has(ui, 'connector-test')).toBe(false)
  await press(ui, 'connector-configure', 'connector-copy')
  expect(seen.copied[0]).toContain('/setup/connectors.py" configure ht813')
})

test('a failed check is said and the last lights stay', async ($, on) => {
  const { ui } = await session($, on, PUBLIC, { check: { rows: [] } })
  await press(ui, 'check')
  expect(await has(ui, 'line-unifi-network')).toBe(false)
  expect(await said(ui)).toContain('The check did not run')
})

test('a failed sign-in is red, and the check waits before the next sign-in', async ($, on) => {
  const { ui, seen } = await session($, on, BARE, { isBare: true, check: { rows: [{ path: '1 MCP lamp (Lamp)', status: 'not reachable', reason: '192.0.2.9:80 open, creds set, SELF-TEST FAILED: run lamp_selftest.py' }] } })
  await press(ui, 'check', 'check')
  expect(seen.runs.map((argv) => argv.includes('--login'))).toEqual([true, false])
  expect(await said(ui)).toContain('red')
})

test('exit code 3 with a key: all of it is shown and the key can be copied', async ($, on) => {
  const { ui, seen } = await session($, on, PUBLIC, { answers: [SAID.showKey] })
  await press(ui, 'tab-devices', 'device-at-attic-ap', 'device-go-on')
  const text = await said(ui)
  for (const line of SAID.showKey.text.split('\n').filter(Boolean)) expect(text).toContain(line)
  await press(ui, 'copy-key')
  expect(seen.copied).toEqual([KEY])
})

test('a yes that is needed: given by the button that named it, else asked with a button', async ($, on) => {
  const { ui, seen } = await session($, on, PUBLIC, { answers: [SAID.askSignIn, SAID.signInWorks, SAID.askInstall, SAID.tested] })
  await press(ui, 'tab-connectors', 'connector-at-unifi-network', 'connector-test')
  expect(seen.tools).toEqual([['test', 'unifi-network'], ['test', 'unifi-network', '--yes']])
  await press(ui, 'tab-devices', 'device-at-server', 'device-test')
  expect(seen.tools.length).toBe(3)
  await press(ui, 'answer-yes')
  expect(seen.tools[3]).toEqual(['test', 'server', '--yes'])
})

test('a double press is one run', async ($, on) => {
  let release = () => {}
  const waits = new Promise<void>((done) => { release = done })
  const { ui, seen } = await session($, on, PUBLIC, { answers: async () => { await waits; return SAID.list } })
  await press(ui, 'tab-connectors')
  const both = [ui.press({ key: 'connectors-refresh' }), ui.press({ key: 'connectors-refresh' })]
  release()
  await Promise.all(both)
  expect(seen.tools).toEqual([['list']])
})

test('with changes off Edit sends nothing and offers the switch', async ($, on) => {
  const { ui, seen } = await session($, on, PUBLIC, { check: { changes: 'off (the agent only reads)' }, answers: [SAID.changesOn] })
  await press(ui, 'mode-edit')
  await ui.input({ key: 'ask-edit', text: 'Rename the guest Wi-Fi', kind: 'submit' })
  expect(seen.prompts.length).toBe(0)
  await press(ui, 'edit-switch')
  expect(seen.tools).toEqual([['--changes', 'on', '--yes']])
  expect(await has(ui, 'changes-next')).toBe(true)
})

test('every row of a check is drawn with its light and a word', async ($, on) => {
  const { ui } = await session($, on, PUBLIC)
  await press(ui, 'check')
  const lights = (await ui.findAll({ type: 'Button' })).map((node: any) => node.props.label).filter((label: string) => /: (green|yellow|red), \S/.test(label))
  expect(lights.length).toBe(CHECK.public.rows.length)
})

test('where the rule is to wait for a go, a change on a device runs only after it', async ($, on) => {
  const { ui, seen } = await session($, on, BARE, { isBare: true, answers: [SAID.tested] })
  await press(ui, 'tab-devices', 'device-at-server', 'device-remove')
  expect(await has(ui, 'plan')).toBe(true)
  await press(ui, 'plan-cancel')
  expect(seen.tools.length).toBe(0)
  await press(ui, 'device-remove', 'plan-go')
  expect(seen.tools).toEqual([['remove', 'server']])
})
