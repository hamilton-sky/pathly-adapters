// The model half of an HQ send (extracted from useHQ): the board turn when the
// copilot answers, then the call to Ollama or the built-in runtime, streamed into
// the answer. Stop can land while this waits on the board fetch or on loading a
// multi-GB model — before any call is queued for stopChat to drop or abort — so
// `stopped` (llmBridge.chatStopSignal, taken when the send began) is checked after
// each wait: a stopped send never reaches the model, and nothing it streams after
// Stop reaches the message.
import { askOllama, getEngine } from '../../lib/llmBridge'
import type { HqContextManifest } from '../../store/chatStore'
import { fetchHqTurn, localGeneration } from './hqCopilot'
import { askLocalTurn, operatorTurn } from './hqOperator'

/** Where the answer comes from. `think`: Ollama's reasoning switch (undefined:
 *  the model's default). */
type HqBackend =
  | { kind: 'ollama'; tag: string; think?: boolean }
  | { kind: 'local'; modelId: string }

export interface HqAsk {
  text: string
  messageId: string
  backend: HqBackend
  /** The picker's model id (the server sizes the manifest for it). */
  modelId: string
  /** The board the copilot answers from; null: answer with `fallback`. */
  board: { board: string; projectRoot: string | null } | null
  /** Operator actions to offer (built-in runtime only; none: read-only). */
  actions: string[]
  /** The turn without a board packet (the Conductor prompt). */
  fallback: { prompt: string; system: string }
  mode: 'fast' | 'deep'
  onManifest: (manifest: HqContextManifest) => void
  /** The answer so far, on each streamed chunk. */
  onText: (fullText: string) => void
  stopped: () => boolean
}

export type HqAnswer =
  | { kind: 'stopped' }
  | { kind: 'redirect'; text: string }
  /** `proposed`: how many action cards the answer attached. */
  | { kind: 'answer'; text: string; proposed: number }

/** Answer *a.text*. Throws only on a model failure (the board fetch never does). */
export async function answerHq(a: HqAsk): Promise<HqAnswer> {
  const hq = a.board
    ? await fetchHqTurn(a.text, a.board.board, a.board.projectRoot, a.modelId, undefined, a.actions)
    : null
  if (a.stopped()) return { kind: 'stopped' }
  // An action request gets the read-only redirect and never reaches the model.
  if (hq?.redirect) return { kind: 'redirect', text: hq.redirect }
  if (a.backend.kind === 'local') {
    await getEngine(a.backend.modelId)
    if (a.stopped()) return { kind: 'stopped' }
  }
  // Attached once the model is about to see the packet, so the line shows what it saw.
  if (hq?.manifest) a.onManifest(hq.manifest)
  const [prompt, system] = [hq?.prompt ?? a.fallback.prompt, hq?.systemPrompt ?? a.fallback.system]
  let fullText = ''
  const onChunk = (chunk: string): void => {
    fullText += chunk
    if (!a.stopped()) a.onText(fullText)
  }
  let proposed = 0
  if (a.backend.kind === 'ollama') {
    await askOllama(prompt, system, a.backend.tag, onChunk, a.backend.think, hq?.contextTokens || undefined)
  } else {
    const gen = localGeneration(a.mode, hq?.prompt ? hq.contextTokens : undefined)
    proposed = await askLocalTurn(prompt, system, onChunk, gen, operatorTurn(hq, a.board, a.messageId))
  }
  return a.stopped() ? { kind: 'stopped' } : { kind: 'answer', text: fullText, proposed }
}
