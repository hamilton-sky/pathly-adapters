import * as fs from 'fs'
import * as path from 'path'
import * as os from 'os'
import * as crypto from 'crypto'

let _apiSecret = ''

/** The FSM server base URL: SKY_TOWER_FSM_HTTP_PORT (the port the server is spawned on), else 8765. */
function _baseFromEnv(): string {
  return `http://127.0.0.1:${process.env['SKY_TOWER_FSM_HTTP_PORT'] || '8765'}`
}
let _apiBase = _baseFromEnv()

function _loadOrCreateSecret(): string {
  const secretFile = path.join(os.homedir(), '.sky-tower', 'server_secret.txt')
  const dir = path.dirname(secretFile)
  if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true })
  if (fs.existsSync(secretFile)) {
    const val = fs.readFileSync(secretFile, 'utf8').trim()
    if (val) return val
  }
  const val = crypto.randomBytes(32).toString('hex')
  fs.writeFileSync(secretFile, val, { encoding: 'utf8', mode: 0o600 })
  return val
}

export function initApiConfig(): void {
  _apiBase = _baseFromEnv()
  // Use || (not ??) so an empty-string env var falls back to the persisted file.
  _apiSecret = process.env['SKY_TOWER_API_SECRET'] || _loadOrCreateSecret()
  // Mirror into process.env so the spawned FSM server AND any duplicated bundle
  // copy of this module (see getApiSecret) resolve the same secret.
  process.env['SKY_TOWER_API_SECRET'] = _apiSecret
}

// Read process.env first. electron-vite's dev bundler can inline a second,
// never-initialized copy of this module whose private _apiSecret stays ''.
// process.env is the one shared singleton, so every copy resolves the real
// secret here regardless of which copy a given caller (e.g. db.ts) bound to.
export function getApiSecret(): string {
  return process.env['SKY_TOWER_API_SECRET'] || _apiSecret
}
// Same reasoning as getApiSecret: derive from process.env so a duplicated, never-initialized
// bundle copy still reaches the configured port instead of a stale 8765.
export function getApiBase(): string { return _baseFromEnv() || _apiBase }

function apiHeaders(): Record<string, string> {
  return {
    'Content-Type': 'application/json',
    'X-Tower-Secret': _apiSecret,
  }
}
