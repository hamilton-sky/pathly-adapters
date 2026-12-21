import { expect, test } from 'vitest'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'
import { importProfile } from './upgrade'

test('copies a desktop profile once and leaves the original intact', () => {
  const root = mkdtempSync(join(tmpdir(), 'tower-profile-'))
  try {
    const old = join(root, 'pathly-studio', 'Local Storage')
    const target = join(root, 'sky-tower')
    const next = join(target, 'Local Storage', 'data')
    mkdirSync(old, { recursive: true })
    writeFileSync(join(old, 'data'), 'fixture')
    importProfile(root, target, root, '', '')
    expect(readFileSync(next, 'utf8')).toBe('fixture')
    writeFileSync(next, 'updated')
    importProfile(root, target, root, '', '')
    expect(readFileSync(next, 'utf8')).toBe('updated')
    expect(readFileSync(join(old, 'data'), 'utf8')).toBe('fixture')
  } finally {
    rmSync(root, { recursive: true, force: true })
  }
})
