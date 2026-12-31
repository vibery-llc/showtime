// Purely advisory. A picture here is an immutable reference, never a live window.
import path from 'node:path'

const positive = n => Number.isSafeInteger(n) && n > 0
const repoName = /^[a-z0-9][a-z0-9-]*\/[a-z0-9_.-]+$/i
const categories = ['terminal', 'review']

function prepare(projects) {
  if (!Array.isArray(projects)) throw Error('Expected a project list')
  const catalog = projects.map(({id, repo, path: root, allow}) => {
    if (typeof id !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,63}$/i.test(id) ||
        typeof repo !== 'string' || !repoName.test(repo) || /\/\.{1,2}$/.test(repo) ||
        typeof root !== 'string' || !path.isAbsolute(root) || path.resolve(root) === '/' ||
        !Array.isArray(allow) || allow.some(c => !categories.includes(c))) {
      throw Error('Invalid project scope')
    }
    return {id, repo: repo.toLowerCase(), path: path.resolve(root), allow: [...allow]}
  })
  for (const field of ['id', 'repo', 'path']) {
    if (new Set(catalog.map(p => p[field])).size !== catalog.length) throw Error('Duplicate project scope')
  }
  return catalog
}

// Trust structured local metadata only. Page titles, prompts and prose cannot nominate a project.
function identify(event) {
  if (event.kind === 'terminal') {
    if (typeof event.cwd !== 'string' || !path.isAbsolute(event.cwd) || event.cwd.includes('\0')) return null
    const remote = event.remote
    let repo
    if (remote !== undefined) {
      if (typeof remote !== 'string') return null
      repo = /^(?:git@github\.com:|https:\/\/github\.com\/)([\w-]+\/[\w.-]+)$/i.exec(remote)?.[1]
      if (!repo) return null
      repo = repo.toLowerCase().replace(/\.git$/, '')
    }
    return {category:'terminal', cwd:path.resolve(event.cwd), repo}
  }
  if (event.kind !== 'browser' || typeof event.url !== 'string') return null
  const match = /^https:\/\/github\.com\/([\w-]+\/[\w.-]+)\/pull\/[1-9]\d*\/?$/i.exec(event.url)
  return match ? {category:'review', repo:match[1].toLowerCase()} : null
}

function classify(event, projects, resolve) {
  const signal = identify(event)
  if (!signal) return {reason:'unknown-surface'}
  const {category, cwd, repo} = signal
  const candidates = projects.filter(p => cwd
    ? cwd === p.path || cwd.startsWith(p.path + path.sep)
    : repo === p.repo)
  const project = candidates.length === 1 && (!repo || candidates[0].repo === repo) ? candidates[0] : null
  if (resolve) {
    // Run Vibery's deterministic stage only. No runtime catalog, model, telemetry or user text.
    const turn = {turnId:String(event.revision), messageText:'', repoPromptDir:cwd,
      gitRemote:repo ? 'https://github.com/' + repo : undefined}
    const catalog = projects.map(p => ({id:p.id, name:p.id, aliases:[], path:p.path,
      remoteUrl:'https://github.com/' + p.repo}))
    let result
    try { result = resolve(turn, catalog) } catch { return {reason:'resolver-unavailable'} }
    if (result?.status !== 'resolved' || !project || result.resolved !== project.id) {
      return {reason:'unresolved-project'}
    }
  }
  if (!project) return {reason:'unresolved-project'}
  return {project:project.id, category, reason:project.allow.includes(category) ? 'in-scope' : 'outside-scope'}
}

const sensitiveText = /\b(?:password|passphrase|authorization|api[ -]?key|token|secret|private key|bank account|credit card)\b|\b(?:gh[pousr]_|github_pat_|sk-)[a-z0-9_-]+|[\w.+-]@[\w.-]+\.[a-z]{2,}|:\/\/[^\s/?#@]+@/i
const privateSite = /^https?:\/\/(?:mail\.google\.com|accounts\.google\.com|outlook\.live\.com|(?:[\w-]+\.)*1password\.com)(?:[/:?#]|$)/i

// A risk signal can only narrow authority. Missing text never counts as clean.
function inspect(event) {
  if (event.risk === 'sensitive' || (typeof event.url === 'string' && privateSite.test(event.url))) return 'sensitive'
  if (typeof event.text !== 'string' || event.text.length > 65536) return 'uninspected'
  const text = event.text.normalize('NFKC').replace(/\p{Cf}/gu, '').trim()
  if (!text) return 'uninspected'
  if (sensitiveText.test(text) || sensitiveText.test(text.replaceAll('_', ' '))) return 'sensitive'
  return event.risk === undefined || event.risk === 'clear' ? null : 'uncertain'
}

export function createDirector(projects, resolve) {
  const policy = prepare(projects)
  const latest = new Map()
  const questions = new Set()
  let current = null
  return event => {
    const {surface, revision} = event ?? {}
    const decision = (action, reason, extra = {}) => ({
      shadow:true, action, reason, current:current && {...current}, prompt:false, ...extra,
    })
    if (!positive(surface) || !positive(revision)) {
      current = null
      return decision('conceal', 'invalid-observation')
    }
    const last = latest.get(surface) ?? 0
    if (revision < last) return decision('hold', 'stale')
    const risk = inspect(event)
    if (revision === last) {
      if (current?.surface === surface) {
        current = null
        return decision('conceal', risk ?? 'duplicate-revision')
      }
      return decision('hold', 'stale')
    }
    latest.set(surface, revision)
    // Never retain a reference to a changed tab/pane on the same surface.
    if (current?.surface === surface) current = null
    if (risk === 'sensitive') {
      current = null
      return decision('conceal', risk)
    }
    const proposal = risk ? {reason:risk} : classify(event, policy, resolve)
    if (proposal.reason === 'in-scope') {
      current = {surface, revision}
      return decision('show', proposal.reason, proposal)
    }
    const key = JSON.stringify([surface, proposal.reason, proposal.project, proposal.category])
    const prompt = !questions.has(key)
    questions.add(key)
    return decision('hold', proposal.reason, {...proposal, prompt})
  }
}
