import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { RunDetailLanes } from '../types'
import { LanesTab } from './LanesTab'

const LANES: RunDetailLanes = {
  max_workers: 4,
  running: [
    {
      task_id: 'a1b2c3d4e5f6',
      text: 'Add the parser endpoint',
      place: 'shared',
      path: '.',
      branch: null,
    },
    {
      task_id: 'c9d0e1f2a3b4',
      text: 'Rename shared helpers',
      place: 'worktree',
      path: '.sky-tower/lanes/0f1e2d3c/c9d0e1f2',
      branch: 'tower/0f1e2d3c/c9d0e1f2',
    },
  ],
  merge_queue: [
    { task_id: '11223344aaaa', text: 'Split the parser', state: 'merging' },
    { task_id: '55667788bbbb', text: 'Cache the board', state: 'waiting' },
  ],
}

const items = (name: string): HTMLElement[] =>
  within(screen.getByRole('list', { name })).getAllByRole('listitem')

describe('LanesTab', () => {
  it('lists each running task with its place, short id and text', () => {
    render(<LanesTab lanes={LANES} />)

    const [shared, worktree] = items('Running')
    expect(shared.textContent).toContain('shared')
    expect(shared.textContent).toContain('a1b2c3d4')
    expect(shared.textContent).not.toContain('a1b2c3d4e')
    expect(shared.textContent).toContain('Add the parser endpoint')
    expect(worktree.textContent).toContain('worktree')
    expect(worktree.textContent).toContain('c9d0e1f2')
    expect(worktree.textContent).toContain('Rename shared helpers')
  })

  it("shows a worktree task's path and branch, and neither for a shared one", () => {
    render(<LanesTab lanes={LANES} />)

    const [shared, worktree] = items('Running')
    expect(within(worktree).getByText('.sky-tower/lanes/0f1e2d3c/c9d0e1f2')).toBeTruthy()
    expect(within(worktree).getByText('tower/0f1e2d3c/c9d0e1f2')).toBeTruthy()
    expect(within(shared).queryByText('.')).toBeNull()
    expect(shared.textContent).not.toContain('tower/')
  })

  it('lists the merge queue with each state', () => {
    render(<LanesTab lanes={LANES} />)

    const [first, second] = items('Merge queue')
    expect(first.textContent).toContain('merging')
    expect(first.textContent).toContain('11223344')
    expect(second.textContent).toContain('waiting')
    expect(second.textContent).toContain('55667788')
    expect(first.textContent).toContain('Split the parser')
    expect(second.textContent).toContain('Cache the board')
  })

  it('heads the tab with the running count of the worker cap', () => {
    render(<LanesTab lanes={LANES} />)

    expect(screen.getByText('2 of 4 workers')).toBeTruthy()
  })

  it('says when no task is running and nothing waits to merge', () => {
    render(<LanesTab lanes={{ max_workers: 4, running: [], merge_queue: [] }} />)

    expect(screen.getByText('No task is running')).toBeTruthy()
    expect(screen.getByText('Nothing waits to merge')).toBeTruthy()
    expect(screen.getByText('0 of 4 workers')).toBeTruthy()
    expect(screen.queryByRole('list')).toBeNull()
  })
})
