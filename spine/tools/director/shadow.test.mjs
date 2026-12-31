import test from 'node:test'
import assert from 'node:assert/strict'
import {createDirector} from './shadow.mjs'

const catalog = [
  {id: 'alpha', path: '/dev/alpha', repo: 'studio/alpha', allow: ['terminal', 'review']},
  {id: 'beta', path: '/dev/beta', repo: 'studio/beta', allow: []},
]
const report = {surface: 1, revision: 1, kind: 'browser', url: 'https://github.com/studio/alpha/pull/19', text: 'Three checks passed'}
const terminal = {surface: 2, revision: 1, kind: 'terminal', cwd: '/dev/alpha/app', text: 'build complete'}
const start = () => createDirector(catalog)

test('an approved window navigating to mail loses its previous picture', () => {
  const observe = start()
  assert.equal(observe(report).action, 'show')
  const result = observe({...report, revision: 2, url: 'https://mail.google.com/mail/u/0'})
  assert.equal(result.action, 'conceal')
  assert.equal(result.current, null)
  assert.equal(result.prompt, false)
})

test('approved project and category skip prompts, including a different window', () => {
  const observe = start()
  for (const observation of [report, terminal, {...report, surface: 3}]) {
    const result = observe(observation)
    assert.equal(result.project, 'alpha')
    assert.equal(result.action, 'show')
    assert.equal(result.prompt, false)
  }
})

test('a different project holds the safe revision and prompts once per exception', () => {
  const observe = start()
  observe(report)
  const other = {...terminal, cwd: '/dev/beta'}
  const result = observe(other)
  assert.equal(result.action, 'hold')
  assert.deepEqual(result.current, {surface: 1, revision: 1})
  assert.equal(result.prompt, true)
  assert.equal(observe({...other, revision: 2}).prompt, false)
  assert.equal(observe({...other, revision: 3, text: 'password = SAMPLE'}).action, 'conceal')
})

test('no URL tricks, unknown paths, missing inspection or unapproved category', () => {
  for (const url of ['https://github.com.example.org/studio/alpha/pull/1',
    'https://github.com@other.test/studio/alpha/pull/1', 'https://github.com/studio/alpha/settings',
    'https://github.com/studio/alpha/pull/1?token=sample', 'file:///private/notes']) {
    assert.notEqual(start()({...report, url}).action, 'show')
  }
  for (const patch of [{cwd:'/dev/alpha-other'}, {text:''}, {text:null}, {text:' '.repeat(50000)},
    {remote:'https://github.com/studio/beta'}, {remote:'https://github.com/other/unknown'},
    {cwd:'/dev/alpha/../beta'}, {kind:'email'}, {risk:'unknown'}, {risk:'sensitive'}]) {
    assert.notEqual(start()({...terminal, ...patch}).action, 'show')
  }
  const limited = createDirector([{...catalog[0], allow: ['terminal']}])
  assert.equal(limited(report).action, 'hold')
})

test('a late decision cannot restore revoked content or repeat a question', () => {
  const observe = start()
  observe(report)
  const changed = observe({...report, revision: 2, text: 'api_key = EXAMPLE_PRIVATE'})
  assert.equal(changed.action, 'conceal')
  assert.equal(observe(report).current, null)
  assert.equal(observe(report).prompt, false)
  assert.equal(observe({...report, revision: 2}).current, null)
  assert.equal(observe({...report, revision: 3}).action, 'show')
})

test('malformed input fails closed and results never echo page data', () => {
  const observe = start()
  observe(report)
  for (const bad of [null, [], {}, {...report, revision: '3'}, {...report, surface: 0}]) {
    assert.equal(observe(bad).current, null)
  }
  const out = observe({...terminal, text:'password = NEVER_LOG_ME'})
  assert.doesNotMatch(JSON.stringify(out), /NEVER_LOG_ME|dev\/alpha/)
})

test('resolver receives only project signals and cannot authorize a conflict', () => {
  let inputs
  const observe = createDirector(catalog, (turn, projects) => {
    inputs = [turn, projects]
    return {status:'resolved', resolved:'beta'}
  })
  const result = observe(report)
  assert.equal(result.action, 'hold')
  assert.equal(result.reason, 'unresolved-project')
  assert.equal(inputs[0].messageText, '')
  assert.doesNotMatch(JSON.stringify(inputs), /Three checks|\/pull|allow/)
  assert.equal(createDirector(catalog, () => {throw Error('offline')})(report).action, 'hold')
})

test('a same-window unknown resets the picture even after a successful take', () => {
  const observe = start()
  observe(report)
  const result = observe({...report, revision: 2, url: 'https://example.com/'})
  assert.equal(result.action, 'hold')
  assert.equal(result.current, null)
  assert.equal(result.prompt, true)
})

test('conceal also blanks an unrelated previous snapshot', () => {
  const observe = start()
  observe(terminal)
  const result = observe({...report, text:'PRIVATE KEY'})
  assert.equal(result.action, 'conceal')
  assert.equal(result.current, null)
})

test('a project remote does not resolve an ambiguous nested checkout alone', () => {
  const observe = createDirector([...catalog, {id:'child', repo:'studio/child', path:'/dev/alpha/app', allow:[]}])
  const event = {...terminal, remote:'https://github.com/studio/alpha'}
  assert.equal(observe(event).action, 'hold')
})

test('a changed risk report at the same revision cannot leave an unsafe reference visible', () => {
  const observe = start()
  observe(report)
  assert.equal(observe({...report, risk:'sensitive'}).current, null)
})

test('developer credentials and invisible text defeat routine scope', () => {
  for (const text of ['AWS_SECRET_ACCESS_KEY=sample', 'GITHUB_TOKEN=sample',
    'DB_PASSWORD=sample', 'client_secret: sample', 'Authorization: Bearer sample',
    '-----BEGIN OPENSSH PRIVATE KEY-----', 'pass\u200bword=sample']) {
    assert.equal(start()({...terminal, text}).action, 'conceal', text)
  }
  assert.notEqual(start()({...terminal, text:'\u200b'}).action, 'show')
})

test('a repeated revision cannot change URL and carry the prior show result', () => {
  const observe = start()
  observe(report)
  assert.equal(observe({...report, url:'https://example.org'}).current, null)
})

test('long unbroken build output does not stall the decision loop', () => {
  const observe = start()
  const text = 'a'.repeat(32000)
  const began = performance.now()
  assert.equal(observe({...terminal, text}).action, 'show')
  assert.ok(performance.now() - began < 1000, 'inspection exceeded one second')
  assert.equal(observe({...terminal, revision:2, text:text + '@example.test'}).action, 'conceal')
})

test('embedded credentials in connection strings conceal the simulated frame', () => {
  for (const text of ['DATABASE_URL=postgres://admin:example@localhost:5432/db',
    'redis://:example@cache:6379', 'https://example@localhost/project']) {
    assert.equal(start()({...terminal, text}).action, 'conceal')
  }
})

test('a resolver failure cannot generate a misleading Archive question', async () => {
  const {readFile} = await import('node:fs/promises')
  const {replay} = await import('./rehearsal/replay.mjs')
  const read = file => readFile(new URL(file, import.meta.url), 'utf8')
  const events = (await read('./sample.jsonl')).trim().split('\n').map(line => JSON.parse(line))
  const scopes = JSON.parse(await read('./scope.example.json'))
  for (const allow of [false, true]) {
    assert.throws(() => replay(scopes, events, () => {throw Error('offline')}, allow), /Unexpected rehearsal/)
    assert.throws(() => replay(scopes, events, () => ({status:'missing'}), allow), /Unexpected rehearsal/)
    assert.equal(replay(scopes, events, undefined, allow).filter(e => e.prompt).length, allow ? 0 : 1)
  }
})
