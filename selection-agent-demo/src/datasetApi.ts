/** Real CSV onboarding and dataset-driven selection. */

export type DatasetSummary = {
  id: string
  name: string
  pack_id: string
  kind: 'product' | 'review' | 'return_reason'
  kind_label: string
  lineage_id: string
  version: number
  is_latest: boolean
  allowed_roles: string[]
  archived_at: string | null
  file_name: string
  row_count: number
  valid_count: number
  error_count: number
  quality_score: number
  created_by: string
  created_at: string
  selection_files: string[]
}

export type DatasetValue = { sku?: string; product_name?: string; category?: string; price?: string; cost?: string; channel?: string; rating?: string; return_rate?: string; feedback_id?: string; text?: string }
export type DatasetField = { key: string; label: string; required: boolean; hint: string }

export type DatasetPreviewRow = { row: number; status: 'valid' | 'error'; values: DatasetValue; errors: DatasetError[] }
export type DatasetError = { row: number; sku: string; field: string; code: string; message: string; value?: unknown }

export type DatasetValidation = {
  upload_id: string
  file_name: string
  pack_id: string
  kind: 'product' | 'review' | 'return_reason'
  kind_label: string
  fields: DatasetField[]
  required_fields: string[]
  headers: string[]
  mapping: Record<string, string>
  missing_required: string[]
  mapping_errors: DatasetError[]
  row_count: number
  valid_count: number
  invalid_count: number
  error_count: number
  quality_score: number
  errors: DatasetError[]
  preview: DatasetPreviewRow[]
}

export type DatasetPreview = DatasetValidation & { sample_rows: string[][] }
export type DatasetDetail = DatasetSummary & { rows: Record<string, any>[]; errors: DatasetError[]; mapping: Record<string, string>; versions: DatasetSummary[] }
export type DatasetReference = { id: string; title: string; stage: string; status: string; updated_at: string }

async function json<T>(response: Response): Promise<T> {
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(String(payload.detail || `请求失败（HTTP ${response.status}）`))
  return payload as T
}

export function fetchImportedDatasets(includeArchived = false): Promise<{ datasets: DatasetSummary[] }> {
  return fetch(`/api/data-imports${includeArchived ? '?include_archived=true' : ''}`, { credentials: 'include' }).then(response => json(response))
}

export function fetchImportedDataset(datasetId: string): Promise<{ dataset: DatasetDetail; references: DatasetReference[] }> {
  return fetch(`/api/data-imports/${encodeURIComponent(datasetId)}`, { credentials: 'include' }).then(response => json(response))
}

export function previewDatasetCsv(file: File, packId: string, kind: DatasetKind): Promise<DatasetPreview> {
  const form = new FormData()
  form.append('file', file)
  form.append('pack_id', packId)
  form.append('kind', kind)
  return fetch('/api/data-imports/preview', { method: 'POST', credentials: 'include', body: form }).then(response => json(response))
}

export function validateDatasetMapping(uploadId: string, mapping: Record<string, string>): Promise<DatasetValidation> {
  return fetch(`/api/data-imports/${encodeURIComponent(uploadId)}/validate`, { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mapping }) }).then(response => json(response))
}

export function importDataset(uploadId: string, name: string, mapping: Record<string, string>, familyId = ''): Promise<{ dataset: DatasetSummary }> {
  return fetch('/api/data-imports', { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ upload_id: uploadId, name, mapping, family_id: familyId }) }).then(response => json(response))
}

export function startDatasetSelection(datasetId: string): Promise<{ task: Record<string, any>; plan: Record<string, any>; dataset: DatasetSummary }> {
  return fetch(`/api/data-imports/${encodeURIComponent(datasetId)}/selection`, { method: 'POST', credentials: 'include' }).then(response => json(response))
}

export type DatasetKind = 'product' | 'review' | 'return_reason'

export function startCombinedSelection(datasetIds: string[]): Promise<{ task: Record<string, any>; plan: Record<string, any>; dataset: DatasetSummary; datasets: DatasetSummary[] }> {
  return fetch('/api/data-imports/selection', { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ dataset_ids: datasetIds }) }).then(response => json(response))
}

export function startDatasetVoice(datasetId: string): Promise<{ task: Record<string, any>; plan: Record<string, any>; dataset: DatasetSummary }> {
  return fetch(`/api/data-imports/${encodeURIComponent(datasetId)}/voice`, { method: 'POST', credentials: 'include' }).then(response => json(response))
}

export function updateDatasetAccess(datasetId: string, allowedRoles: string[]): Promise<{ dataset: DatasetDetail }> {
  return fetch(`/api/data-imports/${encodeURIComponent(datasetId)}/access`, { method: 'PATCH', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ allowed_roles: allowedRoles }) }).then(response => json(response))
}

export function archiveDataset(datasetId: string, restore = false): Promise<{ dataset: DatasetDetail }> {
  return fetch(`/api/data-imports/${encodeURIComponent(datasetId)}/${restore ? 'restore' : 'archive'}`, { method: 'POST', credentials: 'include' }).then(response => json(response))
}
