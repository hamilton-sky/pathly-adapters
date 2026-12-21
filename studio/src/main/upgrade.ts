import { execFileSync } from 'child_process'
import { cpSync, existsSync, mkdirSync, mkdtempSync, renameSync, rmSync } from 'fs'
import { join } from 'path'

// Before API initialization (which would generate a replacement secret) and before
// Chromium opens its profile. The old profile remains available for rollback.
export function importProfile(appData: string, target: string, home: string, python: string, script: string): void {
  const state = join(home, '.sky-tower')
  if (existsSync(join(home, '.pathly')) && !existsSync(join(state, '.imported')) && !existsSync(join(state, 'tower.db'))) {
    execFileSync(python, ['-I', script], { timeout: 120_000 })
  }
  const old = (['Pathly Studio', 'pathly-studio'].map(name => join(appData, name)))
    .find(dir => existsSync(join(dir, 'Local Storage')))
  if (!old || existsSync(join(target, 'Local Storage'))) return
  mkdirSync(target, { recursive: true, mode: 0o700 })
  const temp = mkdtempSync(join(target, '.import-'))
  try {
    for (const name of ['IndexedDB', 'Local State', 'Preferences', 'Local Storage']) {
      if (!existsSync(join(old, name)) || existsSync(join(target, name))) continue
      cpSync(join(old, name), join(temp, name), { recursive: true })
      renameSync(join(temp, name), join(target, name))
    }
  } finally {
    rmSync(temp, { recursive: true, force: true })
  }
}
