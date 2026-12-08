import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../lib/llmBridge', () => ({ askOllama: vi.fn(), getEngine: vi.fn() }))
vi.mock('./hqCopilot', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./hqCopilot')>()),
  fetchHqTurn: vi.fn(),
}))
vi.mock('./hqOperator', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./hqOperator')>()),
  askLocalTurn: vi.fn(),
}))

import { askOllama, getEngine } from '../../lib/llmBridge'
import { chatStopSignal, stopChat } from '../../lib/localModelQueue'
import type { HqContextManifest } from '../../store/chatStore'
import { answerHq, type HqAsk } from './hqAnswer'
import { fetchHqTurn, type HqTurn } from './hqCopilot'
import { askLocalTurn } from './hqOperator'

const mocked = {
  askOllama: vi.mocked(askOllama),
  getEngine: vi.mocked(getEngine),
  fetchHqTurn: vi.mocked(fetchHqTurn),
  askLocalTurn: vi.mocked(askLocalTurn),
}
const MANIFEST: HqContextManifest = {
  board: 'b', tokens_est: 900, budget: 6000, sections: [], model: 'qwen3-8b', eligible_model: true, unavailable: false,
}
const TURN: HqTurn = {
  redirect: null, systemPrompt: 'SYS', prompt: 'PACKET + q?', manifest: MANIFEST, contextTokens: 16000, tools: [], actions: [],
}
/** HQ's Stop, as the Stop button fires it (abortLlm → stopChat). */
const pressStop = (): void => stopChat(() => {})

function ask(over: Partial<HqAsk> = {}): HqAsk {
  return {
    text: 'q?', messageId: 'm1', modelId: 'qwen3-8b', actions: [], mode: 'fast',
    backend: { kind: 'local', modelId: 'qwen3-8b' },
    board: { board: 'b', projectRoot: '/proj' },
    fallback: { prompt: 'q?', system: 'CONDUCTOR' },
    onManifest: vi.fn(), onText: vi.fn(),
    stopped: chatStopSignal(),
    ...over,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  mocked.fetchHqTurn.mockResolvedValue(TURN)
  mocked.getEngine.mockResolvedValue(undefined)
  mocked.askLocalTurn.mockResolvedValue(0)
  mocked.askOllama.mockResolvedValue('')
})

describe('answerHq — Stop before the model is reached', () => {
  it('Stop during the board fetch: no model load, no model call, no manifest', async () => {
    mocked.fetchHqTurn.mockImplementation(async () => { pressStop(); return TURN })
    const a = ask()
    expect(await answerHq(a)).toEqual({ kind: 'stopped' })
    expect(mocked.getEngine).not.toHaveBeenCalled()
    expect(mocked.askLocalTurn).not.toHaveBeenCalled()
    expect(a.onManifest).not.toHaveBeenCalled()
    expect(a.onText).not.toHaveBeenCalled()
  })

  it('Stop while the model loads: the model is never asked', async () => {
    mocked.getEngine.mockImplementation(async () => { pressStop() })
    const a = ask()
    expect(await answerHq(a)).toEqual({ kind: 'stopped' })
    expect(mocked.getEngine).toHaveBeenCalledWith('qwen3-8b')
    expect(mocked.askLocalTurn).not.toHaveBeenCalled()
    expect(a.onManifest).not.toHaveBeenCalled()
  })

  it('Stop during the board fetch never reaches Ollama', async () => {
    mocked.fetchHqTurn.mockImplementation(async () => { pressStop(); return TURN })
    expect(await answerHq(ask({ backend: { kind: 'ollama', tag: 'qwen3:8b' } }))).toEqual({ kind: 'stopped' })
    expect(mocked.askOllama).not.toHaveBeenCalled()
  })

  it('Stop mid-answer: nothing streamed after it reaches the message', async () => {
    mocked.askLocalTurn.mockImplementation(async (_p, _s, onChunk) => {
      onChunk('Hel'); pressStop(); onChunk('lo')
      return 0
    })
    const a = ask()
    expect(await answerHq(a)).toEqual({ kind: 'stopped' })
    expect(a.onText).toHaveBeenCalledTimes(1)
    expect(a.onText).toHaveBeenCalledWith('Hel')
  })

  it('a Stop from an earlier send does not stop this one', async () => {
    pressStop()
    mocked.askLocalTurn.mockImplementation(async (_p, _s, onChunk) => { onChunk('ok'); return 0 })
    expect(await answerHq(ask())).toEqual({ kind: 'answer', text: 'ok', proposed: 0 })
  })
})

describe('answerHq — a send that runs', () => {
  it('attaches the manifest before asking the model, then streams the board turn', async () => {
    const order: string[] = []
    const a = ask({ onManifest: vi.fn(() => { order.push('manifest') }) })
    mocked.askLocalTurn.mockImplementation(async (_p, _s, onChunk) => {
      order.push('ask'); onChunk('A'); onChunk('B')
      return 2
    })
    expect(await answerHq(a)).toEqual({ kind: 'answer', text: 'AB', proposed: 2 })
    expect(order).toEqual(['manifest', 'ask'])
    expect(a.onManifest).toHaveBeenCalledWith(MANIFEST)
    expect(a.onText).toHaveBeenLastCalledWith('AB')
    const [prompt, system, , gen, op] = mocked.askLocalTurn.mock.calls[0]
    expect([prompt, system]).toEqual(['PACKET + q?', 'SYS'])
    expect(gen).toEqual({ maxTokens: 1024, thoughtBudget: 0, contextSize: 16000 })
    expect(op).toBeNull() // no tools offered: the read-only copilot
  })

  it('an action request gets the redirect and never reaches the model', async () => {
    mocked.fetchHqTurn.mockResolvedValue({ ...TURN, redirect: 'Use the Run button.', manifest: null, prompt: null })
    const a = ask()
    expect(await answerHq(a)).toEqual({ kind: 'redirect', text: 'Use the Run button.' })
    expect(mocked.getEngine).not.toHaveBeenCalled()
    expect(mocked.askLocalTurn).not.toHaveBeenCalled()
  })

  it('with no board, Ollama answers the fallback prompt without a board fetch', async () => {
    const a = ask({ board: null, backend: { kind: 'ollama', tag: 'qwen3:8b', think: false } })
    mocked.askOllama.mockImplementation(async (_p, _s, _t, onChunk) => { onChunk('hi'); return 'hi' })
    expect(await answerHq(a)).toEqual({ kind: 'answer', text: 'hi', proposed: 0 })
    expect(mocked.fetchHqTurn).not.toHaveBeenCalled()
    expect(mocked.askOllama).toHaveBeenCalledWith('q?', 'CONDUCTOR', 'qwen3:8b', expect.any(Function), false, undefined)
  })

  it('Ollama gets the board turn and its context size', async () => {
    await answerHq(ask({ backend: { kind: 'ollama', tag: 'qwen3:8b', think: true } }))
    expect(mocked.askOllama).toHaveBeenCalledWith('PACKET + q?', 'SYS', 'qwen3:8b', expect.any(Function), true, 16000)
  })
})
