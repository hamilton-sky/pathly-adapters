// @vitest-environment jsdom
import { expect, test } from 'vitest'
import { importPreferences } from './upgrade'

test('preserves projects and credentials and respects newer preferences', () => {
  localStorage.clear()
  localStorage.setItem('pathly-studio-project', '{"state":{"pathlyRoot":"/p","projects":[{"path":"/p"}]}}')
  localStorage.setItem('pathly:credential', 'pathly:opaque')
  localStorage.setItem('pathly-home-view', 'grid')
  localStorage.setItem('tower-home-view', 'list')
  importPreferences(localStorage)
  expect(JSON.parse(localStorage.getItem('tower-studio-project')!).state).toEqual({
    towerRoot: '/p', projects: [{ path: '/p' }]
  })
  expect(localStorage.getItem('tower:credential')).toBe('pathly:opaque')
  expect(localStorage.getItem('tower-home-view')).toBe('list')
  localStorage.removeItem('tower:credential')
  importPreferences(localStorage)
  expect(localStorage.getItem('tower:credential')).toBeNull()
})
