export const meta = {
  name: 'investigate',
  description: 'Investigates one problem through several lenses, has every finding attacked by a refuter, and returns one verdict',
  whenToUse: 'From the solve skill, or directly, with args {problem, context?, acceptance?}. Read-only: the agents observe and research, and change nothing.',
  phases: [
    { title: 'Investigate', detail: 'four lenses: knowledge base and history, live state, outside research, failure modes' },
    { title: 'Refute', detail: 'one adversary for each finding' },
    { title: 'Synthesize', detail: 'verdict, gaps in the evidence, next actions' },
  ],
}

const problem = (args && args.problem) ? String(args.problem) : null
if (!problem) throw new Error('investigate needs args.problem')
const context = (args && args.context) ? String(args.context) : '(none given)'
const acceptance = (args && args.acceptance) ? String(args.acceptance) : '(not defined yet)'

const BASE = 'You are one of several agents investigating a problem on the user\'s network. Your working directory is the Network Agent folder. What is there: ENVIRONMENT.md (the kinds of path into the network), network/ (the knowledge base; start at INDEX.md), connectors/active/*/connector.json (the connectors that are switched on, with their notes and whether they lock after wrong sign-ins). Run `python scripts/startup_check.py` (python3 where python is not found) to see which paths answer now.\nPROBLEM: ' + problem + '\nCONTEXT: ' + context + '\nSOLVED MEANS: ' + acceptance + '\n\nHARD RULES: read only. Never call a tool that changes something, never pass confirm to anything, never retry a refused sign-in, and sign in to a device whose connector says lockout only if the problem is about that device, and then once. SSH only through `python setup/reach.py run <device> -- <command>`, with commands that only read. Evidence standard, .claude/rules/evidence.md: never conclude that something is absent without showing that the detector was armed; name a healthy control for every comparison; a 200 response proves nothing about what was applied.\n\n'

const FINDINGS_SCHEMA = {
  type: 'object',
  required: ['findings', 'dead_ends', 'evidence_gaps'],
  properties: {
    findings: { type: 'array', items: { type: 'object', required: ['claim', 'evidence', 'confidence'], properties: {
      claim: { type: 'string' },
      evidence: { type: 'string', description: 'specific: file and line, tool output, counter values, timestamps' },
      confidence: { type: 'string', enum: ['high', 'medium', 'low'] },
      implicated_system: { type: 'string' },
    } } },
    dead_ends: { type: 'array', items: { type: 'string' }, description: 'what was checked and ruled out, with the evidence' },
    evidence_gaps: { type: 'array', items: { type: 'string' }, description: 'what could not be checked from here, and what would check it' },
  },
}

const VERDICT_SCHEMA = {
  type: 'object',
  required: ['verdict', 'reasoning'],
  properties: {
    verdict: { type: 'string', enum: ['CONFIRMED', 'REFUTED', 'UNVERIFIABLE'] },
    reasoning: { type: 'string' },
    stronger_evidence_needed: { type: 'string' },
  },
}

phase('Investigate')
const lenses = [
  { key: 'history', prompt: 'LENS: KNOWLEDGE BASE AND HISTORY. Read network/INDEX.md, known-issues.md and its archive, the files for the systems involved, network/changelog/ and .claude/agent-memory/. Has this problem, or a cousin of it, been seen, solved or ruled out before? Which quirks and dead ends limit the answer? What changed lately that fits the timing?' },
  { key: 'live-state', prompt: 'LENS: LIVE STATE. Work out which systems the problem involves and what they depend on, then probe them read-only: the connectors\' reading tools (load them with ToolSearch), logs, counters, versions, timestamps. Give a healthy control for every abnormal reading. For something that passes through several devices (a call, a video stream, a name lookup), go through the chain link by link and say which link you could not see. A tool that says up or down does not measure quality.' },
  { key: 'research', prompt: 'LENS: OUTSIDE RESEARCH. Use WebSearch and WebFetch (load them with ToolSearch) for the failure\'s signature, the device model and firmware, community threads, vendor advisories and known fixes. Search by model, version and symptom only: put no address, name or other detail of this network in a search. Prefer evidence that tells rival causes apart over general advice. Cite sources.' },
  { key: 'failure-modes', prompt: 'LENS: FAILURE MODES. From first principles, network/topology.md and network/inventory.md, list the plausible causes layer by layer along the chain, the provider\'s side included. For each: which observable evidence would single it out, and which of that is already within reach? Rank them by how likely they were before any evidence.' },
]

const sweeps = await parallel(lenses.map(l => () =>
  agent(BASE + l.prompt + '\n\nReturn structured findings. Be complete: later agents see only your output.', { label: 'lens:' + l.key, phase: 'Investigate', schema: FINDINGS_SCHEMA })
))

const candidates = []
sweeps.forEach((s, i) => ((s && s.findings) || []).forEach(f => candidates.push({ ...f, lens: lenses[i].key })))
const answered = sweeps.filter(Boolean)
log('Lenses done: ' + answered.length + ' of ' + lenses.length + ', findings to test: ' + candidates.length)

phase('Refute')
const judged = await parallel(candidates.map(c => () =>
  agent(BASE + 'You are the adversary. Another agent claims:\nCLAIM: ' + c.claim + '\nEVIDENCE: ' + c.evidence + '\nLENS: ' + c.lens + ' (confidence ' + c.confidence + ')\n\nTry to REFUTE it: derive it again from the primary sources (the same files, the same read-only probes), look for evidence against it, and test any reasoning from absence with the armed-detector rule. Answer REFUTED if the evidence does not support the claim as it is worded, and UNVERIFIABLE if it needs an instrument or a hand that is not available from here.', { label: 'refute:' + (c.claim || '').slice(0, 40), phase: 'Refute', schema: VERDICT_SCHEMA })
    .then(v => ({ ...c, verdict: v ? v.verdict : 'UNVERIFIABLE', verdict_reasoning: v ? v.reasoning : 'the adversary gave no answer', stronger: v ? v.stronger_evidence_needed : null }))
))
const surviving = judged.filter(Boolean)
const confirmed = surviving.filter(j => j.verdict === 'CONFIRMED')
log('Refute done: ' + confirmed.length + ' confirmed, ' + surviving.filter(j => j.verdict === 'REFUTED').length + ' refuted, ' + surviving.filter(j => j.verdict === 'UNVERIFIABLE').length + ' unverifiable')

phase('Synthesize')
const synthesis = await agent(BASE + 'You write the verdict. All findings, after the adversaries:\n' + JSON.stringify(surviving, null, 1) + '\n\nDead ends and gaps from the lenses:\n' + JSON.stringify(answered.map(s => ({ dead_ends: s.dead_ends, gaps: s.evidence_gaps })), null, 1) + '\n\nGive the most probable root causes, ranked, with confidence and the decisive evidence; what can\'t be settled in software, and the one physical action or instrument that would close each gap (as ONE plain instruction for the user); and the next actions, each with its kind: look (reads only), change (changes the network; the main agent makes it under .claude/rules/safety.md) or hands (only the user can do it). For each change, say what could break and how to undo it.', {
  label: 'synthesize', phase: 'Synthesize', effort: 'high',
  schema: {
    type: 'object',
    required: ['root_causes', 'unresolved_gaps', 'next_actions'],
    properties: {
      root_causes: { type: 'array', items: { type: 'object', required: ['cause', 'confidence', 'decisive_evidence'], properties: { cause: { type: 'string' }, confidence: { type: 'string' }, decisive_evidence: { type: 'string' } } } },
      unresolved_gaps: { type: 'array', items: { type: 'string' } },
      next_actions: { type: 'array', items: { type: 'object', required: ['action', 'kind'], properties: { action: { type: 'string' }, kind: { type: 'string', enum: ['look', 'change', 'hands'] } } } },
      one_line_for_the_user: { type: 'string', description: 'the single instruction for the user, when a physical test comes next' },
    },
  },
})

return { problem, confirmed_findings: confirmed, all_judged: surviving, synthesis }
