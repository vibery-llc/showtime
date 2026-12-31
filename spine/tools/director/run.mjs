import {readFile} from 'node:fs/promises'
import {createInterface} from 'node:readline'
import {resolve} from 'node:path'
import {pathToFileURL} from 'node:url'
import {createDirector} from './shadow.mjs'

async function main() {
  const [, , config, adapter] = process.argv
  if (!config || process.argv.length > 4) throw Error()
  const projects = JSON.parse(await readFile(config, 'utf8'))
  let resolver
  if (adapter) {
    const module = await import(pathToFileURL(resolve(adapter)).href)
    resolver = module.resolveActiveProjectDeterministic
    if (typeof resolver !== 'function') throw Error()
  }
  const observe = createDirector(projects, resolver)
  let sequence = 0
  for await (const line of createInterface({input:process.stdin, crlfDelay:Infinity})) {
    let event
    try { event = JSON.parse(line) } catch { event = null }
    const result = observe(event)
    console.log(JSON.stringify({sequence:++sequence, ...result}))
  }
}

main().catch(() => {
  console.error('Shadow replay stopped. Check the scope file and optional trusted resolver module.')
  process.exitCode = 1
})
