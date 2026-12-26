import { ApiError, get, post, qs, request } from './api'

export interface Volume {
  id: number; label: string; root: string; kind: 'local' | 'ultimate' | 'teensyrom' | 'simulator' | null
  available: boolean; writable: boolean; interrupts: boolean; folders: string[]; copies: number; lastSeen: string | null
}
export interface MachineInterface { id: number; kind: string; product: string; firmware: string; fpga: string; online: boolean; lastSeen: string | null }
export interface Machines {
  machines: { id: number; name: string; interfaces: MachineInterface[] }[]
  volumes: Volume[]; problems: Record<string, string>; writesOn: boolean; busy: { what: string } | null
}
export interface Entry { name: string; year: number | null; size: number; folder: boolean; modified: string; gameId: number | null; role: string | null }
export interface PlanItem {
  name: string; title: string | null; path: string; size: number; note: string | null; suggested?: string
  state: 'new' | 'check' | 'conflict' | 'unsupported'
}
export interface CopyPlan {
  volumeId: number; volume: string; folder: string; blocked: string | null; interrupts: boolean
  items: PlanItem[]; files: number; bytes: number; already?: number; later?: number
}
export interface CopyBody {
  volumeId: number; folder: string; gameIds?: number[]; files?: { volumeId: number; path: string }[]
  rename?: boolean; allowInterrupt?: boolean
}
export interface TransferItem { id: number; name: string; path: string; state: string; size: number; error: string | null; verified: string; attempts: number }
export interface Transfer {
  id: number; state: string; source: string; volume: string; folder: string; createdAt: string; bytes: number; bytesDone: number; items: TransferItem[]
}
export interface Location {
  id: number; gameId: number | null; mediaId: number | null; role: 'copy' | 'save' | 'blank'; path: string; volumeId: number; volume: string; kind: string
  available: boolean; size: number; verified: string; lastSeen: string | null
}
export interface DiskPlan { plan: string; volume: string; path: string; format: string; bytes: number; game: string | null; tracks: number | null }
export interface DiskBody { volumeId: number; folder: string; name: string; format: string; tracks?: number; label?: string; gameId?: number }
export interface Feature {
  name: string; label: string; state: 'supported' | 'unsupported' | 'unverified' | 'unknown'; usableNow: boolean; provenByUse: boolean
  authorized: boolean | null; reason: string; evidence: string; checkedAt: number | null
}
export interface CapabilityReport {
  connected: boolean; simulated: boolean; product: string; firmware: string; fpga: string; apiVersion: string; note: string; features: Feature[]
  changes: { from: string; to: string; features: { name: string; label: string; before: string; now: string }[] } | null
}
export interface SettingItem {
  name: string; private: boolean; current: unknown; default?: unknown; values?: unknown[]; min?: number; max?: number; format?: string
}
export interface Snapshot { id: string; product: string; firmware: string; items: number }
export interface SettingDiff { category: string; name: string; saved: unknown; current: unknown; gone: boolean }
export interface Problem { row: number; message: string; warning: boolean }
export type Language = 'basic-v2' | 'asm6502'
export interface Block { name: string; start: number; size: number }
export interface Details {
  check: Problem[]; size: number | null; symbols: { name: string; value: number }[]
  memory: { areas: { name: string; start: number; end: number; fixed: boolean }[]; warnings: string[] }
}
export interface TryResult { output: string; stopped: string; registers: Record<string, number> | null }
export interface Project { id: string; name: string; source: string; gameId: number | null; updatedAt: string; history: { at: string; size: number }[]; check: Problem[]; language: Language; blocks: Block[] }
export interface AgentRequest {
  id: string; kind: string; summary: string; source: string; state: string; expires: number; result: { error?: string } | null
}
export interface NfcCard { id: number; label: string; text: string; gameId: number | null; fileThere: boolean; fitsNtag213: boolean
  collectionId?: number | null; checkedAt?: string | null; picture: boolean; instead: { locationId: number; text: string }[] }
export interface NfcScan { known: boolean; message: string; locationId?: number | null; ways: { how: 'teensyrom' | 'c64u'; label: string }[] }
export interface FormatRow { format: string; name: string; c64u: boolean; teensyrom: boolean; browser: boolean }
export interface SyncBody { volumeId: number; folder: string; selection: string; automatic?: boolean; trigger?: string; allowInterrupt?: boolean }
export interface SyncRule { id: number; volumeId: number; folder: string; selection: string; automatic: boolean; trigger: string; lastRun: string | null }

export interface DiskChoice { kind: 'disk' | 'save'; id: number; label: string; format: string; number: number | null }
export interface DrivePlan { disks: number; choices: DiskChoice[]; driveB: DiskChoice | null; problems: string[]; ready: boolean; now: Record<string, string> }
export interface Duplicates { kept: number; files: { key: string; volume: string; size: number; paths: string[] }[]; titles: { id: number; title: string; format: string }[][] }

/** Nothing was read, because reading a TeensyROM can reset the C64 and nobody agreed to that yet. */
export const needsReset = (e: unknown) => e instanceof ApiError && e.kind === 'resets'
export const RESET_OK = 'I know this can reset the C64 and stop what is running'

export const platformApi = {
  drivePlan: (game: number) => get<DrivePlan>(`/api/games/${game}/disk-plan`),
  chooseDriveB: (game: number, c: { kind: string; id: number } | null) => request<DrivePlan>('PUT', `/api/games/${game}/disk-plan`, c ?? {}),
  insertDriveB: (game: number) => post<DrivePlan>(`/api/games/${game}/disk-plan/insert`),
  duplicates: () => get<Duplicates>('/api/duplicates'),
  transfer: (id: number) => get<Transfer>(`/api/transfers/${id}`),
  machines: () => get<Machines>('/api/machines'),
  refresh: () => post<Machines>('/api/machines/refresh'),
  rename: (id: number, name: string) => request<Machines>('PATCH', `/api/machines/${id}`, { name }),
  attach: (machine: number, face: number) => request<Machines>('PUT', `/api/machines/${machine}/interfaces/${face}`),
  capabilities: () => get<CapabilityReport>('/api/hardware/capabilities'),
  recheck: () => post<CapabilityReport>('/api/hardware/capabilities/recheck'),
  report: () => get<unknown>('/api/hardware/report'),
  input: () => get<{ requested: { key: string; heldFor: number }[]; observed: Record<string, unknown> | null }>('/api/hardware/input'),
  settingGroups: () => get<{ groups: { name: string; private: boolean }[]; snapshots: Snapshot[] }>('/api/hardware/settings'),
  settingGroup: (name: string) => get<{ name: string; items: SettingItem[] }>(`/api/hardware/settings/group${qs({ name })}`),
  snapshot: () => post<{ id: string; items: number }>('/api/hardware/settings/snapshots'),
  snapshotExport: (id: string) => get<unknown>(`/api/hardware/settings/snapshots/${id}`),
  snapshotImport: (doc: unknown) => post('/api/hardware/settings/snapshots/import', doc),
  compare: (id: string) => get<{ sameFirmware: boolean; differences: SettingDiff[] }>(`/api/hardware/settings/snapshots/${id}/compare`),
  browse: (volumeId: number, path: string, allowInterrupt = false) =>
    get<{ path: string; entries: Entry[] }>(`/api/files${qs({ volumeId, path, allowInterrupt: allowInterrupt || undefined })}`),
  makeFolder: (volumeId: number, path: string) => post('/api/files/folder', { volumeId, path }),
  importFile: (volumeId: number, path: string, allowInterrupt = false) =>
    post<{ gameId: number }>('/api/files/import', { volumeId, path, allowInterrupt }),
  planCopy: (b: CopyBody) => post<CopyPlan>('/api/transfers/plan', b),
  copy: (b: CopyBody) => post<Transfer>('/api/transfers', b),
  transfers: () => get<{ items: Transfer[] }>('/api/transfers'),
  cancel: (id: number) => post<Transfer>(`/api/transfers/${id}/cancel`),
  retry: (id: number) => post<Transfer>(`/api/transfers/${id}/retry`),
  locations: (gameId: number) => get<{ locations: Location[] }>(`/api/games/${gameId}/locations`),
  mount: (id: number, drive: string) => post<{ mode: string }>(`/api/locations/${id}/mount`, { drive }),
  restore: (id: number, allowInterrupt = false) => post<{ gameId: number }>(`/api/locations/${id}/restore`, { allowInterrupt }),
  playCartridge: (id: number) => post(`/api/locations/${id}/play`),
  planDisk: (b: DiskBody) => post<DiskPlan>('/api/disks/plan', b),
  createDisk: (plan: string) => post<{ path: string; verified: string; note: string | null }>('/api/disks', { plan }),
  syncPlan: (b: SyncBody) => post<CopyPlan>('/api/sync/plan', b),
  sync: (b: SyncBody) => post<{ job: Transfer | null }>('/api/sync', b),
  rules: () => get<{ rules: SyncRule[] }>('/api/sync/rules'),
  addRule: (b: SyncBody) => post('/api/sync/rules', b),
  removeRule: (id: number) => request('DELETE', `/api/sync/rules/${id}`),
  projects: () => get<{ projects: { id: string; name: string; updatedAt: string; language: Language }[] }>('/api/projects'),
  project: (id: string) => get<Project>(`/api/projects/${id}`),
  createProject: (name: string, language: Language = 'basic-v2', source?: string) => post<Project>('/api/projects', { name, language, source }),
  importProgram: async (file: File): Promise<Project & { imported: { exact: boolean; machineCode: number } }> => {
    const res = await fetch(`/api/projects/import-file?name=${encodeURIComponent(file.name)}`, { method: 'POST', body: file, headers: { 'X-C64-Source': 'ui' } })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(body.detail || 'The file could not be read.')
    return body
  },
  renumber: (source: string, start: number, step: number) => post<{ source: string; missing: number[] }>('/api/projects/renumber', { source, start, step }),
  draw: (kind: string, data: unknown, line: number) => post<{ source: string; block: Block | null }>('/api/projects/draw', { kind, data, line }),
  tryProgram: (source: string, language: Language, inputs: string[]) => post<TryResult>('/api/projects/try', { source, language, inputs }),
  assist: (source: string, language: Language, question: string) => post<{ answer: string; source: string | null; check: Problem[]; sent: string }>('/api/projects/assist', { source, language, question }),
  importProject: (doc: unknown) => post<Project>('/api/projects/import', doc),
  saveProject: (id: string, b: { name?: string; source?: string; blocks?: Block[]; seen?: string }) => request<Project>('PUT', `/api/projects/${id}`, b),
  projectVersion: (id: string, i: number) => get<{ source: string }>(`/api/projects/${id}/versions/${i}`),
  checkText: (source: string, language: Language, blocks: Block[]) => post<Details>('/api/projects/check', { source, language, blocks }),
  projectToLibrary: (id: string) => post<{ gameId: number }>(`/api/projects/${id}/library`),
  loadProject: (id: string) => post<{ message: string }>(`/api/projects/${id}/load`),
  agentRequests: () => get<{ requests: AgentRequest[]; passwordSet: boolean }>('/api/agent/requests'),
  approve: (id: string) => post<AgentRequest>(`/api/agent/requests/${id}/approve`),
  decline: (id: string) => post<AgentRequest>(`/api/agent/requests/${id}/decline`),
  cards: () => get<{ cards: NfcCard[]; damaged: string | null }>('/api/nfc/cards'),
  newCards: () => post<{ kept: string }>('/api/nfc/cards/start-new'),
  scanCard: (text: string) => post<NfcScan>('/api/nfc/scan', { text }),
  tapCard: (text: string, how: string) => post<{ started: boolean; message: string }>('/api/nfc/tap', { text, how }),
  changeCard: (id: number, b: { label?: string; locationId?: number; collectionId?: number }) => request<NfcCard>('PATCH', `/api/nfc/cards/${id}`, b),
  checkCard: (id: number, text: string) => post<{ same: boolean; message: string; want?: string; read?: string; at?: number }>(`/api/nfc/cards/${id}/check`, { text }),
  cardPicture: async (id: number, file: File | null) => {
    const res = await fetch(`/api/nfc/cards/${id}/picture`, { method: 'PUT', body: file ?? '', headers: { 'X-C64-Source': 'ui' } })
    if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? 'The picture could not be saved.')
  },
  formats: () => get<{ formats: FormatRow[] }>('/api/formats'),
  addCard: (locationId: number, label: string) => post<NfcCard>('/api/nfc/cards', { locationId, label }),
  importCards: (doc: unknown) => post<{ added: number }>('/api/nfc/cards/import', doc),
  removeCard: (id: number) => request('DELETE', `/api/nfc/cards/${id}`),
}

export function saveJson(name: string, doc: unknown) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' }))
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
}
