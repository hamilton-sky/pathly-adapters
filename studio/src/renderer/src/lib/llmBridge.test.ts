import { describe, expect, it, vi } from 'vitest'
import { abortLlm, askLlmBackground, askOllama } from './llmBridge'

const tick = (): Promise<void> => new Promise((r) => setTimeout(r, 0))

/** A stubbed main process: the untagged llm:token / llm:done events, Ollama's
 *  streaming chat, and a built-in summary that runs until *finishSummary*. */
function stubLlm() {
  const tokens = new Set<(t: string) => void>()
  const dones = new Set<(t: string) => void>()
  const on = <T>(set: Set<T>) => (cb: T) => { set.add(cb); return () => { set.delete(cb) } }
  const token = (t: string): void => tokens.forEach((cb) => cb(t))
  const done = (t: string): void => dones.forEach((cb) => cb(t))
  let finish: () => void = () => {}
  let partial = ''
  const llm = {
    onToken: on(tokens),
    onDone: on(dones),
    onError: () => () => {},
    ollamaChat: vi.fn(async () => {}),
    // main answers an abort with llm:done carrying the text so far
    abort: vi.fn(async () => { done(partial) }),
    chat: vi.fn(() => new Promise<{ proposals: [] }>((resolve) => {
      finish = () => { done('summary'); resolve({ proposals: [] }) }
    })),
  }
  Object.assign(window.pathly, { llm })
  return {
    llm,
    stream: (t: string): void => { partial += t; token(t) },
    finishSummary: (): void => finish(),
  }
}

describe('askOllama and HQ Stop', () => {
  it('Stop aborts an Ollama answer that is streaming', async () => {
    const { llm, stream } = stubLlm()
    const chunks: string[] = []
    const answer = askOllama('q', 'sys', 'qwen3:8b', (c) => chunks.push(c))
    await tick()
    expect(llm.ollamaChat).toHaveBeenCalledTimes(1)
    stream('Hel')
    abortLlm()
    expect(llm.abort).toHaveBeenCalledTimes(1)
    expect(await answer).toBe('Hel')
    expect(chunks).toEqual(['Hel'])
  })

  it('waits behind a running summary instead of streaming over it', async () => {
    const { llm, finishSummary, stream } = stubLlm()
    const summary = askLlmBackground('summarize', 'qwen3-8b', {})
    const answer = askOllama('q', 'sys', 'qwen3:8b', () => {})
    await tick()
    expect(llm.chat).toHaveBeenCalledTimes(1)
    expect(llm.ollamaChat).not.toHaveBeenCalled()
    finishSummary()
    expect(await summary).toBe('summary')
    await tick()
    expect(llm.ollamaChat).toHaveBeenCalledTimes(1)
    stream('ok')
    abortLlm()
    expect(await answer).toBe('ok')
  })

  it('Stop drops an Ollama answer still waiting, and never aborts the summary', async () => {
    const { llm, finishSummary } = stubLlm()
    const summary = askLlmBackground('summarize', 'qwen3-8b', {})
    const answer = askOllama('q', 'sys', 'qwen3:8b', () => {})
    await tick()
    abortLlm()
    expect(await answer).toBe('')
    expect(llm.abort).not.toHaveBeenCalled()
    finishSummary()
    expect(await summary).toBe('summary')
    await tick()
    expect(llm.ollamaChat).not.toHaveBeenCalled()
  })
})
