// One local-model call at a time. The built-in runtime and Ollama stream every answer
// on the same untagged llm:token / llm:done events (and share main's one abort
// controller), so two calls in flight would read each other's text (an HQ answer
// swallowing a dropped artifact's summary, or the reverse) — and each built-in call
// holds its own multi-GB context. Every streamed call (HQ chat on either runtime, the
// operator turn, built-in artifact summaries) goes through runLocal, FIFO.
//
// Owners: 'chat' is HQ's answer — Stop ends it (llm:abort while it runs, or drops it
// while it waits). 'background' (summaries) is never stopped by HQ's Stop.

export type LocalOwner = 'chat' | 'background'

let tail: Promise<unknown> = Promise.resolve()
let running: LocalOwner | null = null
const waitingChat = new Set<() => void>()
let stops = 0

/** Queue *fn*; it starts when every earlier call has finished. A queued chat call
 *  that Stop drops resolves with *dropped* without ever reaching the model. */
export function runLocal<T>(owner: LocalOwner, fn: () => Promise<T>, dropped: T): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    let skip = false
    const drop = (): void => { skip = true; resolve(dropped) }
    if (owner === 'chat') waitingChat.add(drop)
    tail = tail.then(async () => {
      waitingChat.delete(drop)
      if (skip) return
      running = owner
      try {
        resolve(await fn())
      } catch (err) {
        reject(err)
      } finally {
        running = null
      }
    })
  })
}

/** HQ's Stop: end the chat answer — the running one, or one still waiting. */
export function stopChat(abortRunning: () => void): void {
  stops++
  for (const drop of [...waitingChat]) drop()
  waitingChat.clear()
  if (running === 'chat') abortRunning()
}

/** Taken when an HQ answer begins: reads true once Stop has fired since. Stop can
 *  land before the answer's call is queued here (while it fetches the board turn
 *  or loads a model), where it has nothing to drop — the sender checks this after
 *  each such wait. */
export function chatStopSignal(): () => boolean {
  const at = stops
  return () => stops !== at
}

/** Test seam: what is running now. */
export function runningOwner(): LocalOwner | null {
  return running
}
