import {createDirector} from '../shadow.mjs'

// The local panel has exactly one named decision. Never map a missing
// integration, changed fixture or unrelated prompt to that decision.
export function replay(projects, events, resolver, allowArchive) {
  const policy = structuredClone(projects)
  if (allowArchive) policy.find(p => p.id === 'archive').allow.push('terminal')
  const decisions = events.map(createDirector(policy, resolver))
  const expected = allowArchive
    ? 'show show conceal show show show conceal show'
    : 'show show conceal show hold hold conceal show'
  if (decisions.map(d => d.action).join(' ') !== expected ||
      decisions.some((d,i) => d.prompt !== (!allowArchive && i === 4) ||
        ([4,5].includes(i) && (d.project !== 'archive' || d.category !== 'terminal')))) {
    throw Error('Unexpected rehearsal decisions. Check the local resolver and sample scopes.')
  }
  return decisions
}
