import { useCallback, useEffect, useState } from 'react'
import { useStore } from '../store'
import { listDir, listDirs } from '../services/towerApi'
import type { SkyTowerItem, SectionState, TemplateSubdir } from '../types'
import type { Section } from '../components/sidebar/types'

const SKY_TOWER_SECTIONS = [
  { label: 'Flows',     type: 'flow'     as const, dir: 'src/sky_tower_data/core/flows'     },
  { label: 'Skills',    type: 'skill'    as const, dir: 'src/sky_tower_data/core/skills'    },
  { label: 'Agents',    type: 'agent'    as const, dir: 'src/sky_tower_data/core/agents'    },
  { label: 'Templates', type: 'template' as const, dir: 'src/sky_tower_data/core/templates' },
]

// board-scoped-storage P3: the shared buckets (tower/debugs, tower/explorations,
// tower/fixes) are retired — runs nest under their board (features/<f>/<kind>/<slug>
// or project/<kind>/<slug>), so the Project section replaces the bucket sections.
const WORKSPACE_SECTIONS = [
  { label: 'Project',              type: 'explore' as const, dir: 'tower/project'              },
  { label: 'Lessons',              type: 'explore' as const, dir: 'tower/lessons'              },
  { label: 'Pipeline-walkthrough', type: 'explore' as const, dir: 'tower/pipeline-walkthrough' },
]

const USER_LIBRARY_SECTIONS = [
  { label: 'UserAgents',    type: 'agent'    as const, dir: 'agents'    },
  { label: 'UserSkills',    type: 'skill'    as const, dir: 'skills'    },
  { label: 'UserTemplates', type: 'template' as const, dir: 'templates' },
  { label: 'UserFlows',     type: 'flow'     as const, dir: 'flows'     },
]

const WORKSPACE_USER_SECTIONS = [
  { label: 'My Agents',    type: 'agent'    as const, dir: 'tower/agents'    },
  { label: 'My Skills',    type: 'skill'    as const, dir: 'tower/skills'    },
  { label: 'My Templates', type: 'template' as const, dir: 'tower/templates' },
  { label: 'My Flows',     type: 'flow'     as const, dir: 'tower/flows'     },
]

const INITIAL_SECTIONS: Record<string, SectionState> = {
  Flows:        { items: [], open: false },
  Skills:       { items: [], open: false },
  Agents:       { items: [], open: false },
  Templates:    { items: [], open: true  },
  Project:                { items: [], open: false },
  Lessons:                { items: [], open: false },
  'Pipeline-walkthrough': { items: [], open: false },
  UserAgents:    { items: [], open: false },
  UserSkills:    { items: [], open: false },
  UserTemplates: { items: [], open: false },
  UserFlows:     { items: [], open: false },
  'My Agents':    { items: [], open: false },
  'My Skills':    { items: [], open: false },
  'My Templates': { items: [], open: false },
  'My Flows':     { items: [], open: false },
}

async function loadSubdirAwareSection(
  dir: string,
  type: 'flow' | 'skill' | 'agent' | 'template' | 'debug' | 'explore',
): Promise<{ items: SkyTowerItem[]; subdirs: TemplateSubdir[] | null }> {
  if (type === 'template') {
    try {
      const subdirNames = await listDirs(dir)
      const subdirs: TemplateSubdir[] = []
      for (const subdirName of subdirNames) {
        const subdirPath = `${dir}/${subdirName}`
        let files: SkyTowerItem[] = []
        try {
          const fileNames = await listDir(subdirPath)
          files = fileNames
            .filter((f) => f !== '.gitkeep')
            .map((fname) => ({ name: fname, path: `${subdirPath}/${fname}`, type }))
        } catch { /* empty subdir */ }
        subdirs.push({ name: subdirName, open: false, files })
      }
      return { items: [], subdirs }
    } catch {
      return { items: [], subdirs: null }
    }
  }

  try {
    const names = await listDir(dir)
    try {
      const subdirNames = await listDirs(dir)
      const subdirSet = new Set(subdirNames)
      const fileNames = names.filter((n) => !subdirSet.has(n))
      const items: SkyTowerItem[] = fileNames.map((name) => ({
        name, path: `${dir}/${name}`, type,
      }))
      const subdirs: TemplateSubdir[] = []
      for (const subdirName of subdirNames) {
        const subdirPath = `${dir}/${subdirName}`
        let files: SkyTowerItem[] = []
        try {
          const subFiles = await listDir(subdirPath)
          files = subFiles
            .filter((f) => f !== '.gitkeep')
            .map((fname) => ({ name: fname, path: `${subdirPath}/${fname}`, type }))
        } catch { /* empty subdir */ }
        subdirs.push({ name: subdirName, open: false, files })
      }
      return { items, subdirs }
    } catch {
      const items: SkyTowerItem[] = names.map((name) => ({
        name, path: `${dir}/${name}`, type,
      }))
      return { items, subdirs: [] }
    }
  } catch {
    return { items: [], subdirs: null }
  }
}

// board-scoped-storage P3: 'project' is a known dir (its own section above); the retired
// buckets ('debugs'/'explorations') are dropped so a stray reappearance surfaces visibly
// as a custom section instead of silently loading into a dead bucket view.
const KNOWN_SKY_TOWER_DIRS = new Set(['features', 'project', 'plans', 'agents', 'skills', 'templates', 'flows', 'lessons', 'pipeline-walkthrough'])

export function useProjectFiles(): {
  sections: Record<string, SectionState>
  setSections: React.Dispatch<React.SetStateAction<Record<string, SectionState>>>
  loadItems: () => Promise<void>
  customWorkspaceSections: Section[]
} {
  const { projectPath, towerRoot, towerUserHome } = useStore()
  const [sections, setSections] = useState<Record<string, SectionState>>(INITIAL_SECTIONS)
  const [customWorkspaceSections, setCustomWorkspaceSections] = useState<Section[]>([])

  // Section A (Flows/Skills/Agents/Templates) loads from the tower installation,
  // not the open workspace project.
  const coreRoot = towerRoot

  const loadItems = useCallback(async (): Promise<void> => {
    for (const section of SKY_TOWER_SECTIONS) {
      if (!coreRoot) {
        if (section.type === 'template') {
          setSections((prev) => ({ ...prev, [section.label]: { ...prev[section.label], items: [], subdirs: [] } }))
        } else {
          setSections((prev) => ({ ...prev, [section.label]: { ...prev[section.label], items: [] } }))
        }
        continue
      }
      try {
        const dir = `${coreRoot}/${section.dir}`
        if (section.type === 'template') {
          const subdirNames = await listDirs(dir)
          const subdirs: TemplateSubdir[] = []
          for (const subdirName of subdirNames) {
            const subdirPath = `${dir}/${subdirName}`
            let files: SkyTowerItem[] = []
            try {
              const fileNames = await listDir(subdirPath)
              files = fileNames
                .filter((f) => f !== '.gitkeep')
                .map((fname) => ({ name: fname, path: `${subdirPath}/${fname}`, type: section.type }))
            } catch { /* empty subdir */ }
            subdirs.push({ name: subdirName, open: false, files })
          }
          setSections((prev) => ({ ...prev, [section.label]: { ...prev[section.label], items: [], subdirs } }))
        } else {
          const names = await listDir(dir)
          let subdirs: TemplateSubdir[] = []
          try {
            const subdirNames = await listDirs(dir)
            const subdirSet = new Set(subdirNames)
            const fileNames = names.filter((n) => !subdirSet.has(n))
            const items: SkyTowerItem[] = fileNames.map((name) => ({
              name, path: `${dir}/${name}`, type: section.type,
            }))
            for (const subdirName of subdirNames) {
              const subdirPath = `${dir}/${subdirName}`
              let files: SkyTowerItem[] = []
              try {
                const subFiles = await listDir(subdirPath)
                files = subFiles
                  .filter((f) => f !== '.gitkeep')
                  .map((fname) => ({ name: fname, path: `${subdirPath}/${fname}`, type: section.type }))
              } catch { /* empty subdir */ }
              subdirs.push({ name: subdirName, open: false, files })
            }
            setSections((prev) => ({ ...prev, [section.label]: { ...prev[section.label], items, subdirs } }))
          } catch {
            const items: SkyTowerItem[] = names.map((name) => ({
              name, path: `${dir}/${name}`, type: section.type,
            }))
            setSections((prev) => ({ ...prev, [section.label]: { ...prev[section.label], items, subdirs } }))
          }
        }
      } catch {
        if (section.type === 'template') {
          setSections((prev) => ({ ...prev, [section.label]: { ...prev[section.label], items: [], subdirs: null } }))
        } else {
          setSections((prev) => ({ ...prev, [section.label]: { ...prev[section.label], items: [] } }))
        }
      }
    }

    // User library — global ~/.sky-tower sections
    if (towerUserHome) {
      for (const section of USER_LIBRARY_SECTIONS) {
        const dir = `${towerUserHome}/${section.dir}`
        const result = await loadSubdirAwareSection(dir, section.type)
        setSections((prev) => ({
          ...prev,
          [section.label]: { ...prev[section.label], items: result.items, subdirs: result.subdirs ?? undefined },
        }))
      }
    }

    if (!projectPath) return

    for (const section of WORKSPACE_SECTIONS) {
      const dir = `${projectPath}/${section.dir}`
      const result = await loadSubdirAwareSection(dir, section.type)
      setSections((prev) => ({
        ...prev,
        [section.label]: { ...prev[section.label], items: result.items, subdirs: result.subdirs ?? undefined },
      }))
    }

    // Discover any custom folders at tower/ root (not in known dirs)
    try {
      const towerRootDirs = await listDirs(`${projectPath}/tower`).catch(() => [] as string[])
      const customDirs = towerRootDirs.filter((d) => !KNOWN_SKY_TOWER_DIRS.has(d))
      const discovered: Section[] = []
      for (const dirName of customDirs) {
        const label = dirName.charAt(0).toUpperCase() + dirName.slice(1)
        const dir = `tower/${dirName}`
        discovered.push({ label, type: 'explore', dir })
        const result = await loadSubdirAwareSection(`${projectPath}/${dir}`, 'explore')
        setSections((prev) => ({
          ...prev,
          [label]: { open: prev[label]?.open ?? true, items: result.items, subdirs: result.subdirs ?? undefined },
        }))
      }
      setCustomWorkspaceSections(discovered)
    } catch { /* tower/ root not found */ }

    // Workspace user sections — project-local authoring dirs
    for (const section of WORKSPACE_USER_SECTIONS) {
      const dir = `${projectPath}/${section.dir}`
      const result = await loadSubdirAwareSection(dir, section.type)
      setSections((prev) => ({
        ...prev,
        [section.label]: { ...prev[section.label], items: result.items, subdirs: result.subdirs ?? undefined },
      }))
    }
  }, [coreRoot, projectPath, towerUserHome])

  useEffect(() => {
    void loadItems()
    if (!projectPath) return
    const watchApi = window.tower?.watch
    if (!watchApi) return
    const { watchWorkspace, onWorkspaceChanged } = watchApi
    if (!watchWorkspace || !onWorkspaceChanged) return
    void watchWorkspace(projectPath)
    return onWorkspaceChanged(() => { void loadItems() })
  }, [coreRoot, projectPath, towerUserHome, loadItems])

  return { sections, setSections, loadItems, customWorkspaceSections }
}
