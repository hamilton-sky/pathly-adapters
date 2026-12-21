import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { SkyTowerItem, ProjectEntry, FsmState, FsmEvent } from '../types'

export interface ProjectState {
  projectPath: string
  towerRoot: string
  towerUserHome: string
  projects: ProjectEntry[]
  activeTopic: string | null
  selectedItem: SkyTowerItem | null
  fsmState: FsmState | null
  events: FsmEvent[]
  pipelineStates: string[]
  // Per-stage agent/skill assignments parsed from the active flow's YAML
  // (role_map → stageRoles, agent_map → stageSkills). These let the Monitor
  // stepper label and the Configure-phase modal adapt to ANY flow instead of
  // a hardcoded team roster.
  stageRoles: Record<string, string>
  stageSkills: Record<string, string>
  monitorSource: 'chokidar' | 'sse' | null
  publishing: boolean
  publishLog: string[]
  setProjectPath: (p: string) => void
  setSkyTowerRoot: (p: string) => void
  setSkyTowerUserHome: (p: string) => void
  setActiveTopic: (t: string | null) => void
  setSelectedItem: (item: SkyTowerItem | null) => void
  addProject: (p: ProjectEntry) => void
  removeProject: (path: string) => void
  updateProject: (path: string, patch: Partial<ProjectEntry>) => void
  setFsmState: (s: FsmState | null) => void
  setEvents: (e: FsmEvent[]) => void
  setPipelineStates: (s: string[]) => void
  setStageRoles: (m: Record<string, string>) => void
  setStageSkills: (m: Record<string, string>) => void
  setMonitorSource: (s: 'chokidar' | 'sse' | null) => void
  setPublishing: (v: boolean) => void
  appendPublishLog: (line: string) => void
  clearPublishLog: () => void
}

export const useProjectStore = create<ProjectState>()(
  persist(
    (set) => ({
      projectPath: '',
      towerRoot: '',
      towerUserHome: '',
      projects: [],
      activeTopic: null,
      selectedItem: null,
      fsmState: null,
      events: [],
      pipelineStates: [],
      stageRoles: {},
      stageSkills: {},
      monitorSource: null,
      publishing: false,
      publishLog: [],
      setProjectPath: (p) => set({ projectPath: p }),
      setSkyTowerRoot: (p) => set({ towerRoot: p }),
      setSkyTowerUserHome: (p) => set({ towerUserHome: p }),
      setActiveTopic: (t) => set({ activeTopic: t }),
      setSelectedItem: (item) => set({ selectedItem: item }),
      addProject: (p) => set((s) => ({
        projects: s.projects.some((x) => x.path === p.path)
          ? s.projects.map((x) => (x.path === p.path ? { ...x, ...p } : x))
          : [...s.projects, p],
      })),
      removeProject: (path) => set((s) => ({ projects: s.projects.filter((p) => p.path !== path) })),
      updateProject: (path, patch) =>
        set((s) => ({
          projects: s.projects.map((p) => (p.path === path ? { ...p, ...patch } : p)),
        })),
      setFsmState: (s) => set({ fsmState: s }),
      setEvents: (e) => set({ events: e }),
      setPipelineStates: (s) => set({ pipelineStates: s }),
      setStageRoles: (m) => set({ stageRoles: m }),
      setStageSkills: (m) => set({ stageSkills: m }),
      setMonitorSource: (s) => set({ monitorSource: s }),
      setPublishing: (v) => set({ publishing: v }),
      appendPublishLog: (line) => set((s) => ({ publishLog: [...s.publishLog, line] })),
      clearPublishLog: () => set({ publishLog: [] }),
    }),
    {
      name: 'tower-studio-project',
      partialize: (s) => ({ projects: s.projects, towerRoot: s.towerRoot }),
    }
  )
)
