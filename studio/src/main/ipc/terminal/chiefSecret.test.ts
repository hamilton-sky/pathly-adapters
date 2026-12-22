import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

vi.mock('../../apiConfig', () => ({
  getApiBase: () => 'http://127.0.0.1:9999',
  getApiSecret: () => 'made-up-api-secret',
}))

import { join } from 'node:path'
import { admitThenClaimChiefSecret, claimChiefHookSecret, chiefSecretForSpawn, isChiefClaudeSpawn, CLAIM_TIMEOUT_MS } from './chiefSecret'

// Made-up values only: no real secret is ever used in a test.
const SECRET = 'made-up-hook-secret-abc123'
const CHIEF = 'chief-0123456789ab'

function answer(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

describe('claimChiefHookSecret', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  beforeEach(() => {
    fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => { vi.unstubAllGlobals() })

  it('posts the run id, tokenless, to /chief/hook-secret and returns the secret on 200', async () => {
    fetchMock.mockResolvedValue(answer(200, { hook_secret: SECRET }))
    await expect(claimChiefHookSecret(CHIEF)).resolves.toBe(SECRET)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('http://127.0.0.1:9999/chief/hook-secret')
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({ run_id: CHIEF })
    const headers = init.headers as Record<string, string>
    expect(headers['X-Tower-Secret']).toBe('made-up-api-secret')
    expect(Object.keys(headers).map((h) => h.toLowerCase())).not.toContain('x-tower-run-token')
  })

  it('returns null when the claim answers 409 (a second claim: the server closed the chief)', async () => {
    fetchMock.mockResolvedValue(answer(409, { error: 'claimed twice' }))
    await expect(claimChiefHookSecret(CHIEF)).resolves.toBeNull()
  })

  it.each([403, 404, 500])('returns null for a %i', async (status) => {
    fetchMock.mockResolvedValue(answer(status, { error: 'no' }))
    await expect(claimChiefHookSecret(CHIEF)).resolves.toBeNull()
  })

  it('returns null when the request fails', async () => {
    fetchMock.mockRejectedValue(new TypeError('fetch failed'))
    await expect(claimChiefHookSecret(CHIEF)).resolves.toBeNull()
  })

  it.each([{}, { hook_secret: '' }, { hook_secret: 42 }, 'not json'])('returns null for a 200 with no usable secret (%j)', async (body) => {
    fetchMock.mockResolvedValue(typeof body === 'string' ? new Response(body, { status: 200 }) : answer(200, body))
    await expect(claimChiefHookSecret(CHIEF)).resolves.toBeNull()
  })

  it('never logs the secret', async () => {
    const spies = (['log', 'info', 'warn', 'error', 'debug'] as const).map((m) => vi.spyOn(console, m).mockImplementation(() => undefined))
    fetchMock.mockImplementation(async () => answer(200, { hook_secret: SECRET }))
    await claimChiefHookSecret(CHIEF)
    await chiefSecretForSpawn(CHIEF, ['claude'], true)
    for (const spy of spies) {
      expect(JSON.stringify(spy.mock.calls)).not.toContain(SECRET)
      spy.mockRestore()
    }
  })
})

describe('isChiefClaudeSpawn', () => {
  it('is true only for an interactive claude tab whose run id is a chief run id', () => {
    expect(isChiefClaudeSpawn(CHIEF, ['claude', '--session-id', 'x'], true)).toBe(true)
    expect(isChiefClaudeSpawn(CHIEF, ['codex'], true)).toBe(false)
    expect(isChiefClaudeSpawn(CHIEF, ['claude', '-p', 'x'], false)).toBe(false)
    expect(isChiefClaudeSpawn(CHIEF, undefined, true)).toBe(false)
    expect(isChiefClaudeSpawn(undefined, ['claude'], true)).toBe(false)
    expect(isChiefClaudeSpawn('run-0123456789ab', ['claude'], true)).toBe(false)
    expect(isChiefClaudeSpawn('chief-0123456789AB', ['claude'], true)).toBe(false)
    expect(isChiefClaudeSpawn('chief-0123456789ab0', ['claude'], true)).toBe(false)
    expect(isChiefClaudeSpawn('xchief-0123456789ab', ['claude'], true)).toBe(false)
  })
})

describe('chiefSecretForSpawn', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  beforeEach(() => {
    fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => { vi.unstubAllGlobals() })

  it('claims nothing for a spawn that is not a claude chief', async () => {
    await expect(chiefSecretForSpawn('run-0123456789ab', ['claude'], true)).resolves.toBeUndefined()
    await expect(chiefSecretForSpawn(CHIEF, ['codex'], true)).resolves.toBeUndefined()
    await expect(chiefSecretForSpawn(CHIEF, ['claude'], false)).resolves.toBeUndefined()
    await expect(chiefSecretForSpawn(undefined, ['claude'], true)).resolves.toBeUndefined()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('returns the claimed value for a claude chief', async () => {
    fetchMock.mockResolvedValue(answer(200, { hook_secret: SECRET }))
    await expect(chiefSecretForSpawn(CHIEF, ['claude'], true)).resolves.toBe(SECRET)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('refuses the chief spawn when the claim answers 409', async () => {
    fetchMock.mockResolvedValue(answer(409, { error: 'claimed twice' }))
    await expect(chiefSecretForSpawn(CHIEF, ['claude'], true)).rejects.toThrow(/hook secret/i)
  })

  it('refuses the chief spawn when the claim fails', async () => {
    fetchMock.mockRejectedValue(new TypeError('fetch failed'))
    await expect(chiefSecretForSpawn(CHIEF, ['claude'], true)).rejects.toThrow(/hook secret/i)
  })
})

describe('the claim waits at most CLAIM_TIMEOUT_MS', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  beforeEach(() => {
    vi.useFakeTimers()
    // A server that never answers: the request ends only when its signal aborts.
    fetchMock = vi.fn().mockImplementation((_url: string, init: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
    }))
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })

  it('is 5 seconds', () => {
    expect(CLAIM_TIMEOUT_MS).toBe(5000)
  })

  it('refuses the chief spawn when the server does not answer within the timeout', async () => {
    const spawn = chiefSecretForSpawn(CHIEF, ['claude'], true)
    const outcome = spawn.then(() => 'started', (e: Error) => e.message)
    await vi.advanceTimersByTimeAsync(CLAIM_TIMEOUT_MS - 1)
    let settled = false
    void outcome.then(() => { settled = true })
    await Promise.resolve()
    expect(settled).toBe(false)
    await vi.advanceTimersByTimeAsync(1)
    await expect(outcome).resolves.toMatch(/hook secret/i)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})

describe('admitThenClaimChiefSecret', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  beforeEach(() => {
    fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => { vi.unstubAllGlobals() })

  it('never claims for a chief spawn refused as over cap', async () => {
    fetchMock.mockImplementation(async () => answer(200, { hook_secret: SECRET }))
    const release = vi.fn()
    const overCap = (): void => { throw new Error('Too many engines running (8/8). Close a session before opening another.') }
    await expect(admitThenClaimChiefSecret(overCap, release, CHIEF, ['claude'], true)).rejects.toThrow(/Too many engines/)
    expect(fetchMock).not.toHaveBeenCalled()
    expect(release).not.toHaveBeenCalled()
  })

  it('claims only after the spawn is admitted, and returns the secret', async () => {
    const order: string[] = []
    fetchMock.mockImplementation(async () => { order.push('claim'); return answer(200, { hook_secret: SECRET }) })
    const admit = async (): Promise<void> => { order.push('admit') }
    await expect(admitThenClaimChiefSecret(admit, vi.fn(), CHIEF, ['claude'], true)).resolves.toBe(SECRET)
    expect(order).toEqual(['admit', 'claim'])
  })

  it('gives back the admitted slot and refuses the spawn when the claim fails', async () => {
    fetchMock.mockImplementation(async () => answer(409, { error: 'claimed twice' }))
    const release = vi.fn()
    await expect(admitThenClaimChiefSecret(vi.fn(), release, CHIEF, ['claude'], true)).rejects.toThrow(/hook secret/i)
    expect(release).toHaveBeenCalledTimes(1)
  })

  it('admits a spawn that is not a chief without claiming', async () => {
    const admit = vi.fn()
    await expect(admitThenClaimChiefSecret(admit, vi.fn(), 'run-0123456789ab', ['claude'], true)).resolves.toBeUndefined()
    expect(admit).toHaveBeenCalledTimes(1)
    expect(fetchMock).not.toHaveBeenCalled()
  })
})

// The renderer side: the refusal crosses IPC as a rejected `terminal:spawn` invoke, and
// TerminalSpawnListener turns it into a toast. The renderer module is loaded by path at run
// time (the main tsconfig does not include renderer files; the web typecheck covers them).
const RENDERER = join(__dirname, '..', '..', '..', 'renderer', 'src')
vi.mock('../../../renderer/src/components/Terminal/xtermRegistry', () => ({ dispose: vi.fn() }))

interface ToastStoreLike { getState: () => { toasts: { message: string; variant: string }[] }; setState: (s: { toasts: [] }) => void }
interface ListenerLike { toastRefusedChiefSpawn: (runId: string, err: unknown) => void }

/** What Electron hands the renderer when a main-process `ipcMain.handle` throws. */
const asInvokeError = (e: Error): Error => new Error(`Error invoking remote method 'terminal:spawn': Error: ${e.message}`)

describe('a refused chief spawn reaches the renderer as a toast', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  let toasts: ToastStoreLike
  let listener: ListenerLike
  beforeEach(async () => {
    fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    toasts = ((await import(/* @vite-ignore */ join(RENDERER, 'store', 'toastStore.ts'))) as { useToastStore: ToastStoreLike }).useToastStore
    listener = (await import(/* @vite-ignore */ join(RENDERER, 'components', 'TerminalSpawnListener.tsx'))) as ListenerLike
    toasts.setState({ toasts: [] })
  })
  afterEach(() => { vi.unstubAllGlobals() })

  it('shows the failed claim, in plain words, as an error toast', async () => {
    fetchMock.mockImplementation(async () => answer(409, { error: 'claimed twice' }))
    const refusal = await chiefSecretForSpawn(CHIEF, ['claude'], true).then(() => null, (e: Error) => e)
    expect(refusal).toBeInstanceOf(Error)
    listener.toastRefusedChiefSpawn(CHIEF, asInvokeError(refusal as Error))
    const shown = toasts.getState().toasts
    expect(shown).toHaveLength(1)
    expect(shown[0].variant).toBe('error')
    expect(shown[0].message).toMatch(/chief could not open/i)
    expect(shown[0].message).toContain((refusal as Error).message)
    expect(shown[0].message).not.toContain('Error invoking remote method')
  })

  it('shows an over-cap refusal with its reason', () => {
    const overCap = new Error('Too many engines running (8/8). Close a session before opening another.')
    listener.toastRefusedChiefSpawn(CHIEF, asInvokeError(overCap))
    const shown = toasts.getState().toasts
    expect(shown).toHaveLength(1)
    expect(shown[0].message).toContain(overCap.message)
  })

  it('shows nothing for a tab that is not a chief', () => {
    listener.toastRefusedChiefSpawn('run-0123456789ab', asInvokeError(new Error('Too many engines running')))
    expect(toasts.getState().toasts).toHaveLength(0)
  })
})
