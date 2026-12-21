import type { FlowExportTarget } from '../../../types'

export interface FlowExportContext {
  projectPath: string
  flowName: string
}

export function resolveExportPath(target: FlowExportTarget, ctx: FlowExportContext): string {
  switch (target) {
    case 'tower-package': return `${ctx.projectPath}/src/sky_tower_data/core/flows/${ctx.flowName}.flow.yaml`
    case 'claude-code':    return `${ctx.projectPath}/.claude/tower-flows/${ctx.flowName}.flow.yaml`
    case 'codex':          return `${ctx.projectPath}/.codex/tower-flows/${ctx.flowName}.flow.yaml`
  }
}
