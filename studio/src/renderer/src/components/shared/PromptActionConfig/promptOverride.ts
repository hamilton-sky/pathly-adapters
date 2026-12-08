// Keeping a SAVED editor prompt file-agnostic, and refusing a stale one at spawn.
//
// The peek modal shows the user a prompt with {{FILE}} already substituted (seeing the real
// path is the point), but {{SIDECAR}} left as a token. "Save default" used to persist that
// text verbatim, so the saved override carried a LITERAL path for the file that happened to
// be open, while {{SIDECAR}} stayed live. Every later run then re-substituted only the
// sidecar: the agent was told to read the OLD file and write the CURRENT file's sidecar — a
// cross-file prompt that made the agent refuse (or, worse, diagram the wrong document).
//
// Two pure guards, used by all three editor one-shots (Diagram, Analyze, Split):
//   deresolveFile  — at the WRITE site, turn the literal path back into {{FILE}}.
//   targetsFile    — at the SPAWN site, check a reused prompt is about the file being run on.
// pickPrompt joins them: a reusable prompt that no longer names its file is dropped for a
// freshly built one, and the caller is told so it can warn. Nothing is deleted from storage —
// the value stays editable in the modal (whose Reset to default clears it).

/** The placeholder a saved prompt must keep instead of a literal file path. */
const FILE_TOKEN = '{{FILE}}'

/** The one spelling every prompt site uses for a path: forward slashes. */
export function normPath(filePath: string): string {
  return filePath.replace(/\\/g, '/')
}

/**
 * Replace every literal occurrence of *filePath* with {{FILE}}, so the text can be reused
 * for another file. Split/join rather than a regex: a path needs no escaping that way.
 *
 * A literal SIDECAR path is de-resolved too, and correctly — it is the file path plus a
 * known suffix, so `/a/b.md.diagrams.json` becomes `{{FILE}}.diagrams.json`, which resolves
 * to the right sidecar for whatever file it is later run on.
 */
export function deresolveFile(prompt: string, filePath: string): string {
  const norm = normPath(filePath)
  if (!norm) return prompt
  return prompt.split(norm).join(FILE_TOKEN)
}

/**
 * True when *prompt* (already run through resolvePrompt) still names *filePath*.
 *
 * Every editor one-shot prompt has to name the file it works on — the agent is headless and
 * has no other context — so a resolved prompt that does not mention it cannot be about it.
 *
 * The match must be a WHOLE path, not a substring of a longer one. A plain `includes` is
 * wrong in both directions and would miss the very bug this guards:
 *   - the sidecar path is the file path plus a suffix, so the poisoned prompt (old FILE, new
 *     SIDECAR) contains `/x/spec.md` inside `/x/spec.md.diagrams.json` and looked fine;
 *   - `/other/x/spec.md` ends with `/x/spec.md`, so another file looked like this one.
 */
export function targetsFile(prompt: string, filePath: string): boolean {
  const norm = normPath(filePath)
  if (!norm) return false
  for (let i = prompt.indexOf(norm); i !== -1; i = prompt.indexOf(norm, i + 1)) {
    if (!extendsLeft(prompt, i) && !extendsRight(prompt, i + norm.length)) return true
  }
  return false
}

/** True when the character before the match makes it the tail of a longer path. */
function extendsLeft(text: string, at: number): boolean {
  const prev = text[at - 1]
  return prev !== undefined && /[A-Za-z0-9_\-./\\]/.test(prev)
}

/** True when the character after the match makes it the head of a longer path. */
function extendsRight(text: string, at: number): boolean {
  const next = text[at]
  if (next === undefined) return false
  if (/[A-Za-z0-9_\-/\\]/.test(next)) return true
  // A dot extends the path only when an extension follows it (`.md` + `.diagrams.json`),
  // not when it merely ends a sentence (`read /x/f.md.`).
  if (next === '.') return /[A-Za-z0-9]/.test(text[at + 1] ?? '')
  return false
}

export interface PromptPick {
  /** The prompt to spawn with. */
  prompt: string
  /** True when a reusable prompt was dropped because it named another file. */
  staleOverride: boolean
}

/**
 * Pick between *candidate* (a stored override or an edited one-shot — reusable, so possibly
 * stale) and *fresh* (built for this file now, so never stale).
 *
 * `fresh` is a thunk: it is only built when it is actually needed.
 */
export function pickPrompt(
  candidate: string | null | undefined,
  fresh: () => string,
  filePath: string,
): PromptPick {
  if (!candidate) return { prompt: fresh(), staleOverride: false }
  if (targetsFile(candidate, filePath)) return { prompt: candidate, staleOverride: false }
  return { prompt: fresh(), staleOverride: true }
}

/** The one wording for the warning, so all three actions say the same thing. */
export function staleOverrideMessage(action: string): string {
  return `${action}: your saved prompt named another file — used the default instead (Reset to default to clear it)`
}
