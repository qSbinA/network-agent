// Made-up folders and the real words of the folder's tools, for the Node tests and for `claude plugin test`.
// No device, name or address here belongs to anyone: 192.0.2.x is set aside for examples.

const connector = (name, title, more = {}) => JSON.stringify({ name, title, lockout: true, core: false, config: [
  { key: name.toUpperCase().replace(/-/g, '_') + '_HOST', question: 'Address of the device, for example 192.0.2.30', secret: false },
  { key: name.toUpperCase().replace(/-/g, '_') + '_PORT', question: 'Web port', secret: false, default: '80' },
  { key: name.toUpperCase().replace(/-/g, '_') + '_PASSWORD', question: 'Password of its web page', secret: true },
], ...more })

const COMMON = {
  VERSION: '1\n',
  'scripts/startup_check.py': '',
  '.claude/commands/snapshot.md': '---\ndescription: Save a snapshot\nargument-hint: (optional label)\n---\nx',
  '.claude/commands/reach.md': '---\ndescription: Ways in\n---\nx',
  '.claude/commands/rollback.md': '---\ndescription: Undo\n---\nx',
  '.claude/skills/solve/SKILL.md': '---\nname: solve\ndescription: Playbook\n---\n',
  '.claude/workflows/investigate.js': "export const meta = {\n  name: 'investigate',\n  description: 'Several looks at one problem',\n}\n",
}

const LINKS = JSON.stringify([
  { device: 'attic-ap', address: '192.0.2.22', kind: 'ssh', type: 'unifi', user: 'admin', port: 22, method: 'key', status: 'needs-user', note: 'waiting for the key in the Device SSH setting' },
  { device: 'old-printer', address: '192.0.2.60', kind: 'ssh', status: 'no-access', note: 'it has no SSH' },
  { device: 'server', address: '192.0.2.50', kind: 'ssh', type: 'server', user: 'agent', port: 22, method: 'key', status: 'works', note: '', last_ok: '2026-12-20' },
])

// The public edition: three tools, a first run and a switch for changes
export const PUBLIC = {
  ...COMMON,
  VERSION: '1.1 public\n',
  'scripts/startup_check.py': 'more = "; wrong sign-ins can lock it, so --login skips it"\nlogin = "--login" in sys.argv\n',
  '.claude/rules/safety.md': '# Safety\n## 2. The session is the permission\n',
  '.claude/commands/first-scan.md': 'x',
  '.claude/commands/maps.md': 'x',
  '.claude/commands/optimize.md': 'x',
  '.claude/commands/new-connector.md': 'x',
  'setup/setup_lib.py': 'p.add_argument("--answers")\np.add_argument("--dry-run")\np.add_argument("--check")\np.add_argument("--yes")\n',
  'setup/setup.py': 'import setup_lib as lib\np.add_argument("--changes", choices=("on", "off"))\n',
  'setup/reach.py': 'import setup_lib as lib\nfor name in ("add", "test", "run", "skip", "remove"): "list" "--address" "--user" "--port" "--type" "--kind" "--note" "--why" "--record-only"\n',
  'setup/connectors.py': 'import setup_lib as lib\n"list" ("activate", "archive", "configure", "test") "--set"\n',
  'connectors/archive/unifi-network/connector.json': connector('unifi-network', 'UniFi Network', { core: true }),
  'connectors/archive/ht813/connector.json': connector('ht813', 'Telephone adapter'),
  'connectors/archive/lamp/connector.json': connector('lamp', 'Lamp', { lockout: false }),
  'connectors/active/unifi-network/connector.json': connector('unifi-network', 'UniFi Network', { core: true }),
  'local/first-run.json': JSON.stringify({ done: ['setup', 'first-scan', 'reach'], next: '', optimize_offered: true }),
  'local/links.json': LINKS,
}

// A folder with only reach.py, whose rule is to show a change and wait for a "go"
export const BARE = {
  ...COMMON,
  'scripts/startup_check.py': 'login = "--login" in sys.argv\n',
  '.claude/rules/safety.md': '# Safety\n## 2. Ask before changing live state\nwait for his explicit "go"\n',
  '.claude/commands/learn-network.md': 'x',
  'setup/reach.py': 'for name in ("add", "test", "run", "skip", "remove"): "list" "--json" "--address" "--user" "--port" "--type" "--from-connector" "--answers" "--dry-run" "--record-only" "--why" "--timeout"\n',
  'local/links.json': LINKS,
}

export const fresh = (files) => {
  const { 'local/first-run.json': _1, 'local/links.json': _2, 'connectors/active/unifi-network/connector.json': _3, ...rest } = files
  return rest
}

// ---------- what the tools print, word for word, with a made-up folder ----------
const LINE = (script) => 'python "/home/you/my network/setup/' + script + '"'
export const FOLDER = '/home/you/my network'
export const KEY = ['ssh-rsa', 'AAAAB3NzaC1yc2EAAAADAQABAAABgQDmadeUpKeyForTestsOnly0123456789abcdefghijklmnop/qrstuv+wxyz==', 'network-agent'].join(' ') // made up; in pieces, so that no search for keys takes it for one

export const SAID = {
  setupOpen: { code: 1, text: 'HOME_AGENT_HMAC_KEY          MISSING\nAGENT_MAY_CHANGE             MISSING\nnetwork/                     MISSING\nlocal/keys/agent_key         MISSING\nSSH library                  MISSING\nNo connector is switched on.\nSetup is not finished.\n' },
  checkFailedTest: { code: 0, text: 'unifi-network: on\n  UNIFI_NETWORK_HOST               set\nSetup is finished, but the last sign-in test of unifi-network failed on 2026-12-22.\n' },
  setupInstall: { code: 3, text: 'Network Agent v1.1 public, setup\n\n== 1. This computer\nThis has to be installed.\n  - uv 0.11.26, the program that builds the environments\nThis asks first: Install what is missing?\n  Ask the user in the chat. After a yes: python setup/setup.py --yes\n' },
  setupPerson: { code: 3, text: '== Not finished\nStill needed: UNIFI_NETWORK_HOST, UNIFI_NETWORK_PASSWORD\nWhat is done is kept. To go on, the user runs this in their own terminal:\n  ' + LINE('setup.py') + '\n' },
  // What setup.py prints from its first line to the step for the person, with the table of the startup check in it
  setupLong: { code: 3, text: [
    'Network Agent v1.1 public, setup', '', '== 1. This computer', 'ok       Python 3.12.10', 'ok       the hooks find it as: python, python3, py', 'ok       uv', 'missing  the SSH library (paramiko), for the agent\'s links to devices',
    '', '== 2. The agent\'s own files', 'Made the token key in .env.', 'The knowledge base is in network/ (22 new files).', 'Made the agent\'s own SSH key in local/keys/.',
    '', '== 3. Your UniFi console', 'Copying it to connectors/active/unifi-network/.', 'unifi-network waits for the user: UNIFI_NETWORK_PASSWORD, UNIFI_NETWORK_HOST, UNIFI_NETWORK_USERNAME.',
    '', '== 4. One question', 'Changes are off. To change that: ' + LINE('setup.py') + ' --changes on   (or off)',
    '', '== 5. The connection table', 'Changes: off (the agent only reads)',
    'path                                                                     | status                                 | details',
    'unifi-network: UniFi Network (gateway, switches, access points, clients) | not enabled: needs UNIFI_NETWORK_HOST  | python setup/connectors.py configure unifi-network',
    'Console SSH                                                              | not enabled                            | no console address yet',
    'SSH links                                                                | not enabled                            | none yet; /reach makes them',
    'Not set up yet: type /setup in Claude Code.',
    '', '== Not finished', 'Still needed: UNIFI_NETWORK_PASSWORD, UNIFI_NETWORK_HOST, UNIFI_NETWORK_USERNAME', 'What is done is kept. To go on, the user runs this in their own terminal:', '  ' + LINE('setup.py'), '',
  ].join('\n') },
  setupAskSignIn: { code: 0, text: 'unifi-network is on: its block is in .mcp.json, and its 5 tools are on the allow list.\nThis asks first: Sign in to UniFi Network once, as a test? Many wrong passwords can lock the account there.\n  Ask the user in the chat. After a yes: python setup/connectors.py test unifi-network --yes\nIts tools appear in a new session. Approve unifi-network when Claude Code asks.\n\n== Setup is finished\n1. Close this Claude Code session and start a new one in this folder.\n' },
  halfOff: { code: 1, text: 'unifi-network is off, but connectors/active/unifi-network is still in use. Close the Claude Code session that uses it, then run this again.\n' },
  changesAlready: { code: 0, text: 'Changes are on already. It counts from the next session; for putting the agent\'s key on a device or taking it off, at once.\n' },
  setupDone: { code: 0, text: 'Its tools appear in a new session. Approve unifi-network when Claude Code asks.\n\n== Setup is finished\n1. Close this Claude Code session and start a new one in this folder.\n' },
  changesOn: { code: 0, text: 'Changes are on. It counts from the next session; for putting the agent\'s key on a device or taking it off, at once.\n' },
  changesOff: { code: 0, text: 'Changes are off. It counts from the next session; for putting the agent\'s key on a device or taking it off, at once.\n' },
  needsKey: { code: 3, text: 'ht813 is not on yet. It needs HT813_PASSWORD, HT813_HOST.\nThe user runs this in their own terminal, and types it there:\n  ' + LINE('connectors.py') + ' configure ht813\n' },
  askInstall: { code: 3, text: 'Copying it to connectors/active/ht813/.\nThis asks first: Install what is missing?\n  Ask the user in the chat. After a yes: python setup/connectors.py activate ht813 --yes\nNothing was installed, so ht813 can\'t be used yet.\n' },
  onAskSignIn: { code: 0, text: 'ht813 is on: its block is in .mcp.json, and its 9 tools are on the allow list.\nThis asks first: Sign in to Telephone adapter once, as a test? Many wrong passwords can lock the account there.\n  Ask the user in the chat. After a yes: python setup/connectors.py test ht813 --yes\nIts tools appear in a new session. Approve ht813 when Claude Code asks.\n' },
  askSignIn: { code: 3, text: 'This asks first: Sign in to UniFi Network once, as a test? Many wrong passwords can lock the account there.\n  Ask the user in the chat. After a yes: python setup/connectors.py test unifi-network --yes\n' },
  signInWorks: { code: 0, text: 'Signing in once ...\n  SELFTEST_OK\n' },
  signInFailed: { code: 1, text: 'Signing in once ...\n  the sign-in was refused\nThe self-test of unifi-network failed. If the password was refused, type it again: ' + LINE('connectors.py') + ' configure unifi-network\n' },
  archived: { code: 0, text: 'unifi-network is off. Its block, its tools on the allow list, its saved settings and secrets, and its environment are gone.\n' },
  unlocked: { code: 0, text: 'unifi-network: the sign-in lock is cleared.\n' },
  list: { code: 0, text: 'unifi-network  | on                         | UniFi Network\nht813          | needs HT813_PASSWORD       | Telephone adapter\nlamp           | off                        | Lamp\n' },
  showKey: { code: 3, text: 'One setting covers every access point and switch. In UniFi Network, open UniFi Devices > Device Updates and Settings >\nDevice SSH Settings. Switch on Device SSH Authentication, add the public key below to its SSH keys, and save.\n\n' + KEY + '\n\nThe user does this. Then: python setup/reach.py test attic-ap\n' },
  addPerson: { code: 3, text: 'server needs a person once: it doesn\'t know the agent\'s key yet.\nThe user runs this in their own terminal and types the password there:\n  ' + LINE('reach.py') + ' add server\n' },
  addPersonShort: { code: 3, text: 'server needs a person once: it doesn\'t know the agent\'s key yet.\nAsk them to run this in their own terminal and type the password there, then say done:\n  python setup/reach.py add server\n' },
  changesAreOff: { code: 3, text: 'Changes are off, so no key was put anywhere and garage-ap wasn\'t contacted.\nThe user switches them on in their own terminal:\n  ' + LINE('setup.py') + ' --changes on\nOr, after they said yes to it in the chat: python setup/setup.py --changes on --yes\nThen: python setup/reach.py add garage-ap\n' },
  keyChanged: { code: 4, text: 'STOPPED: server now shows a different host key than before. Either the device was reset or replaced, or something else answers at its address. If you know why, run remove and then add again.\n' },
  tooLong: { code: 124, text: '(stopped: the time or output limit was reached)\n' },
  tested: { code: 0, text: 'server works (key sign-in).\n' },
  forgot: { code: 0, text: 'Forgot server.\n' },
  skipped: { code: 0, text: 'attic-ap is noted as no-access: it has no way in\n' },
}

// One row for each state that a check can give a connection, in both editions' words
export const CHECK = {
  public: { version: '1.1 public', changes: 'on (the agent may change your network)', set_up: true, rows: [
    { path: 'unifi-network: UniFi Network (gateway, switches, access points, clients)', status: 'answers, sign-in passed on 2026-12-20', details: '192.0.2.10:443 open; wrong sign-ins can lock it, so --login skips it' },
    { path: 'UniFi console (web)', status: 'answers, sign-in not tested', details: 'https://192.0.2.10:443 answers (UniFi OS)' },
    { path: 'Console SSH', status: 'not enabled', details: 'port 22: refused; SSH is off until you switch it on (ENVIRONMENT.md)' },
    { path: 'SSH links', status: 'answers, sign-in not tested', details: '1 of 3 answer; needs you: attic-ap' },
    { path: 'Browser (Claude in Chrome)', status: 'answers, sign-in not tested', details: 'the extension is there; confirm with list_connected_browsers' },
    { path: 'UniFi cloud (Site Manager API)', status: 'works', details: 'the key is accepted' },
    { path: 'Remote VPN (WireGuard)', status: 'not available here', details: 'optional, for when you\'re away' },
  ] },
  bare: { elapsed_s: 2, deep: false, rows: [
    { path: '1 MCP unifi-network (UniFi Network app)', status: 'answers', reason: '192.0.2.10:443 open, creds set, sign-in passed on 2026-12-20' },
    { path: '2 MCP hikvision (NVR/cameras)', status: 'answers', reason: '192.0.2.20:80 open, creds set, SELF-TEST FAILED on 2026-12-21: correct it, then run startup_check.py --login' },
    { path: '3 Claude in Chrome', status: 'answers', reason: 'extension installed + Chrome running; confirm with list_connected_browsers' },
    { path: '4 SSH links (setup/reach.py)', status: 'not enabled', reason: 'no links yet: /reach. Console SSH port is closed (refused)' },
    { path: '5 UniFi console (local web/API)', status: 'works', reason: 'https://192.0.2.10 answers (UniFi OS)' },
  ] },
}
