import { expect, test } from 'claude-code/testing'

// Only what the eval seam changes; pane.test.ts covers the rest of register.ts.
function engine(on: any, evalLocal: string | undefined) {
  const seen = { urls: [] as string[], connects: 0 }
  on('session.id', () => ({ value: 's1' }))
  on('session.cwd', () => ({ value: '/w/quartz' }))
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  for (const event of ['SessionStart', 'UserPromptSubmit']) on(`classic.${event}`, () => ({}))
  const store = new Map<string, unknown>()
  on('store.get', (_: any, e: any) => ({ value: store.get(e.key) }))
  on('store.set', (_: any, e: any) => { store.set(e.key, e.value); return { value: undefined } })
  on('mcp.connect', () => { seen.connects += 1; return { value: { isConnected: true, server: 'memory-graph' } } })
  on('fs.exists', () => ({ value: true }))
  on('fs.read', () => ({ value: 'PROTOCOL' }))
  on('env.get', (_: any, e: any) => ({ value: e.name === 'EVAL_MEMORY_GRAPH_LOCAL' ? evalLocal : undefined }))
  on('process.run', (_: any, e: any) => {
    seen.urls.push(JSON.parse(e.init.stdin).remote.url)
    return { value: { exitCode: 0, stdout: JSON.stringify({ output: '' }), stderr: '' } }
  })
  return seen
}

test('EVAL_MEMORY_GRAPH_LOCAL sends hookrun no server URL and skips the MCP connect', async ($, on) => {
  const seen = engine(on, '1')
  await $.classic.SessionStart({ source: 'startup' })
  await $.classic.UserPromptSubmit({ prompt: 'hello there' })
  expect(seen.urls).toEqual(['', ''])
  expect(seen.connects).toBe(0)
})

test('without EVAL_MEMORY_GRAPH_LOCAL the server URL is unchanged', async ($, on) => {
  const seen = engine(on, undefined)
  await $.classic.SessionStart({ source: 'startup' })
  await $.classic.UserPromptSubmit({ prompt: 'hello there' })
  expect(seen.urls).toEqual(['http://127.0.0.1:8848', 'http://127.0.0.1:8848'])
  expect(seen.connects).toBe(1)
})
