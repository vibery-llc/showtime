// Local development build. The public replay command needs none of these packages.
import {createRequire} from 'node:module'
import {readFile, writeFile} from 'node:fs/promises'
import {resolve} from 'node:path'
import {pathToFileURL, fileURLToPath} from 'node:url'
import {replay} from './replay.mjs'

const [, , workspace, resolverFile, output] = process.argv
if (!output) throw Error('Expected package workspace, trusted resolver module and output HTML file')
const require = createRequire(resolve(workspace, 'package.json'))
const {build} = require('esbuild')
const {resolveActiveProjectDeterministic: resolver} = await import(pathToFileURL(resolve(resolverFile)).href)
if (typeof resolver !== 'function') throw Error('Project resolver unavailable')
const read = file => readFile(new URL(file, import.meta.url), 'utf8')
const projects = JSON.parse(await read('../scope.example.json'))
const events = (await read('../sample.jsonl')).trim().split('\n').map(line => JSON.parse(line))
const replays = [false, true].map(allow => replay(projects, events, resolver, allow))
const result = await build({
  entryPoints:[fileURLToPath(new URL('panel.tsx', import.meta.url))],
  nodePaths:[resolve(workspace, 'node_modules')],
  alias:Object.fromEntries(["react","react-dom"].map(name => [name, resolve(require.resolve(name + "/package.json"), "..")])),
  bundle:true, minify:true, write:false, platform:'browser',
  define:{REPLAYS:JSON.stringify(replays)},
})
const html = await read('index.html')
await writeFile(output, html.replace('<!--bundle-->', () =>
  '<script>' + result.outputFiles[0].text.replace(/<\/script/gi, '<\\/script') + '</script>'), {flag:'wx'})
