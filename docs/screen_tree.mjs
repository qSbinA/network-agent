// Draws the control screen from its own code (hooks/ with the stand-in the tests use) and prints the drawing as JSON.
// Used by make_pictures.py. Every device and address here is made up; 192.0.2.x is set aside for examples.
//   node docs/screen_tree.mjs <made-up folder> <home|setup> <columns>
import { start } from '../.claude/skills/network-agent-screen/tests/standin.mjs'

const [folder, view, columns] = process.argv.slice(2)

const ROWS = [
  ['unifi-network: UniFi Network (gateway, switches, access points, clients)', 'works', '192.0.2.1:443 open; sign-in works'],
  ['hikvision: Hikvision recorder and cameras', 'works', '192.0.2.20:80 open; sign-in works'],
  ['unifi-protect: UniFi Protect (cameras, sensors, recordings)', 'answers, sign-in not tested', '192.0.2.1:443 open; wrong sign-ins can lock it, so --login skips it'],
  ['ht813: Grandstream HT813 (telephone adapter)', 'not enabled: needs HT813_PASSWORD', 'python setup/connectors.py configure ht813'],
  ['huawei-ont: Huawei fibre modem (GPON ONT)', 'answers, sign-in not tested', '192.0.2.254:80 open; wrong sign-ins can lock it, so --login skips it'],
  ['UniFi console (web)', 'answers, sign-in not tested', 'https://192.0.2.1:443 answers (UniFi OS)'],
  ['SSH links', 'answers, sign-in not tested', '3 of 4 answer; needs you: garage-switch'],
  ['Browser (Claude in Chrome)', 'works', 'the extension is there'],
  ['UniFi cloud (Site Manager API)', 'not enabled', 'optional, for when you\'re away'],
  ['Remote VPN (WireGuard)', 'not available here', 'optional, for when you\'re away'],
]

const run = async () => ({
  exitCode: 0, stderr: '',
  stdout: JSON.stringify({ version: '1.1.2 public', elapsed_s: 2, changes: 'on (the agent may change your network)', set_up: view === 'home',
    rows: ROWS.map(([path, status, details]) => ({ path, status, details })) }),
})

const screen = await start({ cwd: folder, run, tool: async () => ({ code: 0, text: '' }), store: { sendsAgent: false }, now: Date.UTC(2026, 0, 15, 14, 0) })
if (view === 'home') await screen.press('check')
else await screen.press('tab-setup')

const tree = await screen.draw('Pane', Number(columns))
const plain = (node) => typeof node === 'string' ? node
  : { type: node.type, props: Object.fromEntries(Object.entries(node.props).filter(([key, value]) => key !== 'children' && typeof value !== 'function')), children: node.children.map(plain) }
console.log(JSON.stringify(plain(tree)))
