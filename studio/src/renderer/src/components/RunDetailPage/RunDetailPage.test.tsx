import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { RunDetailPage } from './RunDetailPage'
import type { RunDetail, RunDetailLanes } from './types'

const state = vi.hoisted(() => ({ detail: null as unknown }))

vi.mock('./hooks/useRunDetail', () => ({
  useRunDetail: () => ({
    detail: state.detail,
    loading: false,
    notFound: false,
    refresh: () => {},
  }),
}))
vi.mock('./RunControls/RunControls', () => ({ RunControls: () => null }))

const LANES: RunDetailLanes = {
  max_workers: 4,
  running: [
    { task_id: 'aaaaaaaa', text: 'one', place: 'shared', path: '.', branch: null },
    { task_id: 'bbbbbbbb', text: 'two', place: 'shared', path: '.', branch: null },
  ],
  merge_queue: [],
}

function detail(lanes: RunDetailLanes | null): RunDetail {
  return {
    run: {
      run_id: 'run-1',
      project_root: '/p',
      feature: 'f',
      board_scope: null,
      status: 'running',
      adapter: null,
      kind: 'loop',
      started_at: null,
      finished_at: null,
      stage_count: null,
      cost_usd: 0,
      tokens_total: 0,
    },
    stages: [],
    logs: [],
    board: [],
    artifacts: [],
    cost: { cost_usd: 0, tokens_total: 0, invocations: 0 },
    lanes,
  }
}

const page = (): JSX.Element => <RunDetailPage runId="run-1" onBack={() => {}} />
const lanesTab = (): HTMLElement | null => screen.queryByRole('tab', { name: /^Lanes/ })

const stagesTab = (): HTMLElement => screen.getByRole('tab', { name: /^Stages/ })
const selected = (): (string | null)[] =>
  screen
    .getAllByRole('tab')
    .filter((tab) => tab.getAttribute('aria-selected') === 'true')
    .map((tab) => tab.textContent)

describe('RunDetailPage lanes tab', () => {
  beforeEach(() => {
    state.detail = detail(LANES)
  })

  it('has no Lanes tab when the run has no lanes', () => {
    state.detail = detail(null)
    render(page())

    expect(lanesTab()).toBeNull()
  })

  it('shows the running count on the tab and the lanes in its panel', () => {
    render(page())

    expect(lanesTab()?.textContent).toBe('Lanes2')
    fireEvent.click(lanesTab() as HTMLElement)

    expect(screen.getByText('2 of 4 workers')).toBeTruthy()
  })

  it('falls back to Stages when the lanes end while their tab is open', () => {
    const view = render(page())
    fireEvent.click(lanesTab() as HTMLElement)

    state.detail = detail(null)
    view.rerender(page())

    expect(lanesTab()).toBeNull()
    expect(screen.queryByText('2 of 4 workers')).toBeNull()
    expect(stagesTab().hasAttribute('data-active')).toBe(true)
  })

  it('says which tab is selected', () => {
    render(page())

    expect(screen.getByRole('tablist')).toBeTruthy()
    expect(selected()).toEqual(['Stages'])
    fireEvent.click(lanesTab() as HTMLElement)

    expect(selected()).toEqual(['Lanes2'])
  })

  it('moves focus to Stages when the focused Lanes tab goes away', () => {
    const view = render(page())
    lanesTab()?.focus()
    fireEvent.click(lanesTab() as HTMLElement)

    state.detail = detail(null)
    view.rerender(page())

    expect(document.activeElement).toBe(stagesTab())
  })

  it('moves focus to the tab still selected when an unselected Lanes tab goes away', () => {
    const view = render(page())
    fireEvent.click(screen.getByRole('tab', { name: /^Cost/ }))
    lanesTab()?.focus()

    state.detail = detail(null)
    view.rerender(page())

    expect(document.activeElement).toBe(screen.getByRole('tab', { name: /^Cost/ }))
  })

  it('leaves focus where it is when the lanes end and their tab was not focused', () => {
    const view = render(page())
    fireEvent.click(lanesTab() as HTMLElement)
    const back = screen.getByRole('button', { name: /Monitor/ })
    back.focus()

    state.detail = detail(null)
    view.rerender(page())

    expect(document.activeElement).toBe(back)
  })
})
