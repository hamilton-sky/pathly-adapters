import { describe, it, expect } from 'vitest'
import { recentCategory } from './recentCategory'

describe('recentCategory', () => {
  it.each(['consult', 'loop', 'single', 'flow'] as const)('keeps a stamped %s category', (cat) => {
    expect(recentCategory(cat, 'feature')).toBe(cat)
    expect(recentCategory(cat, 'project')).toBe(cat)
  })

  it('falls back to single for a project row with no category', () => {
    expect(recentCategory(null, 'project')).toBe('single')
    expect(recentCategory(undefined, 'project')).toBe('single')
    expect(recentCategory('', 'project')).toBe('single')
  })

  it('falls back to flow for a non-project row with no category', () => {
    expect(recentCategory(null, 'feature')).toBe('flow')
    expect(recentCategory(undefined, 'global')).toBe('flow')
    expect(recentCategory('', '')).toBe('flow')
  })

  it('treats an unknown category like a missing one', () => {
    expect(recentCategory('<run_category>', 'project')).toBe('single')
    expect(recentCategory('board', 'feature')).toBe('flow')
    expect(recentCategory('CONSULT', 'feature')).toBe('flow')
  })
})
