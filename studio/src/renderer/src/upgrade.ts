// Run before Zustand hydrates. Copy under the new keys once, including per-board
// preferences. Preserve opaque values (tokens, notes, etc.) verbatim.
export function importPreferences(storage: Storage): void {
  const marker = 'tower:imported-v3'
  if (storage.getItem(marker)) return
  const keys = Array.from({ length: storage.length }, (_, i) => storage.key(i))
  for (const key of keys) {
    if (!key || !/^pathly[-.:_]/.test(key)) continue
    const dest = key.replace(/^pathly/, 'tower')
    const value = storage.getItem(key)
    if (value === null || storage.getItem(dest) !== null) continue
    storage.setItem(dest, key === 'pathly-studio-project'
      ? value.replace(/"pathlyRoot"\s*:/g, '"towerRoot":') : value)
  }
  storage.setItem(marker, '1')
}

if (typeof window !== 'undefined') importPreferences(window.localStorage)
