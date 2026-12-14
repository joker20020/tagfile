import { readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parseArgs } from 'node:util'
import { stageAssets } from '@serpens-app/cli/src/assets.mjs'
import { execute } from '@serpens-app/cli/src/commands.mjs'

export function allowLocalMedia(html) {
  const meta = /(<meta http-equiv="Content-Security-Policy" content=")([^"]+)(">)/g
  const policies = [...html.matchAll(meta)]
  if (policies.length !== 1) throw new Error('Expected a single Serpens document policy')
  const [, start, policy, end] = policies[0]
  const directives = policy.split('; ')
  const imageRule = directives.findIndex(rule => rule.startsWith('img-src '))
  if (imageRule < 0 || directives.some(rule => rule.startsWith('media-src '))) {
    throw new Error('Unexpected Serpens image or media policy')
  }
  if (!directives[imageRule].split(' ').includes('blob:')) directives[imageRule] += ' blob:'
  directives.push('media-src blob:')
  return html.replace(meta, () => start + directives.join('; ') + end)
}

function main(action, args) {
  const root = fileURLToPath(new URL('../', import.meta.url))
  if (!['dev', 'build'].includes(action) || args.some(arg => ['--help', '-h'].includes(arg))) {
    const cli = fileURLToPath(new URL(import.meta.resolve('@serpens-app/cli/bin/serpens.mjs')))
    execute(process.execPath, [cli, ...process.argv.slice(2)], { cwd: root })
    return
  }
  const { values, tokens } = parseArgs({
    args, allowPositionals: true, strict: false, tokens: true,
    options: { project: { type: 'string' }, output: { type: 'string' }, mode: { type: 'string' } },
  })
  const project = resolve(process.cwd(), values.project ?? root)
  const desktop = project.endsWith('src-serpens') ? project : join(project, 'src-serpens')
  const frontend = resolve(desktop, '..')
  const interpreter = join(desktop, '.venv', ...(process.platform === 'win32' ? ['Scripts', 'python.exe'] : ['bin', 'python']))
  const settings = JSON.parse(execute(interpreter, [
    '-I', '-c', 'import json, sys; from pathlib import Path; from serpens.config import ProjectConfig; ' +
      'print(json.dumps(ProjectConfig.load(Path.cwd(), mode=sys.argv[1] or None).frontend_settings()))',
    values.mode ?? '',
  ], { cwd: desktop, capture: true }))
  execute(process.execPath, [process.env.npm_execpath, 'run', 'build'], { cwd: frontend })
  stageAssets(join(frontend, settings.frontendDist), desktop, settings)
  const index = join(desktop, settings.mode, 'index.html')
  writeFileSync(index, allowLocalMedia(readFileSync(index, 'utf8')), 'utf8')

  const handled = new Set()
  for (const token of tokens) {
    if (token.kind !== 'option' || !['project', 'output'].includes(token.name)) continue
    handled.add(token.index)
    if (!token.inlineValue) handled.add(token.index + 1)
  }
  const options = args.filter((_, index) => !handled.has(index))
  if (action === 'build' || values.output) {
    options.push('--output', values.output ? resolve(process.cwd(), values.output) : join(frontend, '.artifacts', 'dist'))
  }
  execute(interpreter, ['-I', '-m', 'serpens', action, ...options], { cwd: desktop })
}

if (import.meta.main) {
  try {
    const [action, ...args] = process.argv.slice(2)
    main(action, args)
  } catch (error) {
    console.error(`Tagfile: ${error.message}`)
    process.exitCode = error.exitCode ?? 1
  }
}
