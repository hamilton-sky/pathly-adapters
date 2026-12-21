// From the preload (SKY_TOWER_FSM_HTTP_PORT), so Studio can run against a server on a port other
// than 8765. Falls back to the default where there is no preload (vitest, a plain browser).
export const SKY_TOWER_API_BASE: string =
  (typeof window !== 'undefined' && window.tower?.shell?.apiBase) || 'http://127.0.0.1:8765'

let _cachedSecret: string | null = null

async function _getSecret(): Promise<string> {
  if (_cachedSecret !== null) return _cachedSecret
  try {
    const cfg = await window.tower.shell.apiConfig()
    _cachedSecret = cfg.secret
  } catch {
    _cachedSecret = ''
  }
  return _cachedSecret!
}

/** Fetch wrapper that automatically prepends SKY_TOWER_API_BASE and injects X-Tower-Secret. */
export async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  const secret = await _getSecret()
  const existing = (init?.headers ?? {}) as Record<string, string>
  const headers: Record<string, string> = { 'X-Tower-Secret': secret, ...existing }
  return fetch(`${SKY_TOWER_API_BASE}${path}`, { ...init, headers })
}
