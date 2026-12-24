import { useId } from 'react'
import type { RunDetailLanes } from '../types'
import s from './LanesTab.module.css'

interface Props {
  lanes: RunDetailLanes
}

const shortId = (id: string): string => id.slice(0, 8)

// Lanes tab: which tasks of a fan-out run build now and where, and what waits to merge
// (GET /runs/<id> `lanes`). The place and the merge state are words, so colour is never the
// only cue.
export function LanesTab({ lanes }: Props): JSX.Element {
  const runningId = useId()
  const queueId = useId()

  return (
    <div className={s.wrap}>
      <div className={s.workers}>
        {lanes.running.length} of {lanes.max_workers} workers
      </div>

      <section className={s.section}>
        <h3 id={runningId} className={s.label}>Running</h3>
        {lanes.running.length === 0 ? (
          <p className={s.empty}>No task is running</p>
        ) : (
          <ul className={s.list} aria-labelledby={runningId}>
            {lanes.running.map((task) => (
              <li key={task.task_id} className={s.item}>
                <span className={s.badge} data-place={task.place}>{task.place}</span>
                <span className={s.id}>{shortId(task.task_id)}</span>
                <span className={s.text}>{task.text}</span>
                {task.place === 'worktree' && (
                  <dl className={s.where}>
                    <dt>Path</dt>
                    <dd>{task.path}</dd>
                    <dt>Branch</dt>
                    <dd>{task.branch}</dd>
                  </dl>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className={s.section}>
        <h3 id={queueId} className={s.label}>Merge queue</h3>
        {lanes.merge_queue.length === 0 ? (
          <p className={s.empty}>Nothing waits to merge</p>
        ) : (
          <ul className={s.list} aria-labelledby={queueId}>
            {lanes.merge_queue.map((entry) => (
              <li key={entry.task_id} className={s.item}>
                <span className={s.badge} data-state={entry.state}>{entry.state}</span>
                <span className={s.id}>{shortId(entry.task_id)}</span>
                <span className={s.text}>{entry.text}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
