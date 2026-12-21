import type { EngineCategory } from './types'

const KNOWN: readonly EngineCategory[] = ['flow', 'loop', 'single', 'consult']

/** A finished run's dock bucket: the row's stamped category when it is a known one, else the
 *  scope_tier rule (project -> single, anything else -> flow) for rows with no or an unknown stamp. */
export function recentCategory(category: string | null | undefined, scopeTier: string): EngineCategory {
  if (category && (KNOWN as readonly string[]).includes(category)) return category as EngineCategory
  return scopeTier === 'project' ? 'single' : 'flow'
}
