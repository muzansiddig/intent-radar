import type {
  AnalyticsSummary,
  CustomerOutcomeRow,
  DiscoveryRun,
  ModelRun,
  ProductProfile,
  QualifiedLead,
  QualifiedLeadDetail,
  RunSignalInspection,
  SourceConnectorMeta,
  SourceQualityResponse,
  UCISandboxResult,
} from '../types'

const API_BASE = import.meta.env.VITE_API_URL || ''
const API_KEY_STORAGE = 'intentradar_api_key'

export function getStoredApiKey(): string {
  try {
    return localStorage.getItem(API_KEY_STORAGE) || ''
  } catch {
    return ''
  }
}

export function setStoredApiKey(key: string): void {
  try {
    if (key.trim()) {
      localStorage.setItem(API_KEY_STORAGE, key.trim())
    } else {
      localStorage.removeItem(API_KEY_STORAGE)
    }
  } catch {
    // ignore storage errors
  }
}

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const apiKey = getStoredApiKey()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(apiKey ? { 'X-API-Key': apiKey } : {}),
    ...((init?.headers as Record<string, string>) || {}),
  }
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  })
  if (!res.ok) {
    let msg = `Request failed (${res.status})`
    try {
      const err = await res.json()
      msg = err.detail || msg
    } catch {
      // ignore json parse failure
    }
    throw new ApiError(msg, res.status)
  }
  if (res.status === 204) return undefined as T
  return res.json()
}

export const api = {
  getCapabilities: () =>
    request<{
      crawlers: Record<string, boolean>
      ai_extraction: { provider: string; model: string; external_api: boolean }
      agent_orchestrator: string
      connectors_count?: number
    }>('/api/discovery/capabilities'),
  listConnectors: () => request<SourceConnectorMeta[]>('/api/discovery/connectors'),

  listProducts: () => request<ProductProfile[]>('/api/products'),
  createProduct: (payload: Omit<ProductProfile, 'id' | 'is_active' | 'created_at'>) =>
    request<ProductProfile>('/api/products', { method: 'POST', body: JSON.stringify(payload) }),
  updateProduct: (id: number, payload: Omit<ProductProfile, 'id' | 'is_active' | 'created_at'>) =>
    request<ProductProfile>(`/api/products/${id}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  runDiscovery: (payload: Record<string, unknown>) =>
    request<DiscoveryRun>('/api/discovery/run', { method: 'POST', body: JSON.stringify(payload) }),
  listRuns: (productId?: number) =>
    request<DiscoveryRun[]>(
      `/api/discovery/runs${productId ? `?product_id=${productId}` : ''}`,
    ),
  inspectRunSignals: (runId: number, status?: string) =>
    request<RunSignalInspection[]>(
      `/api/discovery/runs/${runId}/signals${status ? `?status=${status}` : ''}`,
    ),

  listLeads: (params: Record<string, string | number | undefined>) => {
    const sp = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== '') sp.set(k, String(v))
    })
    return request<QualifiedLead[]>(`/api/leads?${sp.toString()}`)
  },
  getLeadDetail: (leadId: number) => request<QualifiedLeadDetail>(`/api/leads/${leadId}`),
  approveEnrichment: (leadId: number) =>
    request<QualifiedLead>(`/api/leads/${leadId}/approve-enrichment`, { method: 'POST' }),
  enrichLead: (leadId: number, allowLiveDomainProbe = false) =>
    request<QualifiedLead>(
      `/api/leads/${leadId}/enrich?allow_live_domain_probe=${allowLiveDomainProbe}`,
      { method: 'POST' },
    ),
  exportStrictJson: (productId?: number) =>
    request<Array<Record<string, unknown>>>(
      `/api/leads/export/json${productId ? `?product_id=${productId}` : ''}`,
    ),

  recordFeedback: (
    leadId: number,
    payload: { outcome: string; notes?: string; deal_value_usd?: number },
  ) =>
    request(`/api/leads/${leadId}/feedback`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  trainModel: (productId?: number) =>
    request<ModelRun>(`/api/ml/train${productId ? `?product_id=${productId}` : ''}`, {
      method: 'POST',
    }),
  listModels: () => request<ModelRun[]>('/api/ml/models'),

  getAnalytics: (productId?: number) =>
    request<AnalyticsSummary>(
      `/api/analytics/summary${productId ? `?product_id=${productId}` : ''}`,
    ),
  getSourceQuality: (productId?: number) =>
    request<SourceQualityResponse>(
      `/api/analytics/sources${productId ? `?product_id=${productId}` : ''}`,
    ),
  getOutcomesDataset: (productId?: number) =>
    request<CustomerOutcomeRow[]>(
      `/api/leads/outcomes-dataset?format=json${productId ? `&product_id=${productId}` : ''}`,
    ),
  getOutcomesCsvUrl: (productId?: number) =>
    `${API_BASE}/api/leads/outcomes-dataset?format=csv${productId ? `&product_id=${productId}` : ''}`,
  downloadOutcomesCsv: async (productId?: number) => {
    const apiKey = getStoredApiKey()
    const url = `${API_BASE}/api/leads/outcomes-dataset?format=csv${productId ? `&product_id=${productId}` : ''}`
    const res = await fetch(url, {
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
    })
    if (!res.ok) {
      let msg = `CSV export failed (${res.status})`
      try {
        const err = await res.json()
        msg = err.detail || msg
      } catch {
        // ignore json parse failure
      }
      throw new ApiError(msg, res.status)
    }
    const blob = await res.blob()
    const objectUrl = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = 'customer_outcomes_dataset.csv'
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(objectUrl)
  },
  runUciSandbox: (csvText: string) =>
    request<UCISandboxResult>('/api/ml/uci-sandbox', {
      method: 'POST',
      body: JSON.stringify({ csv_text: csvText }),
    }),

  // Phase 3-5 Single-User MVP endpoints (Jobs, Worker, Queries, Needs Review, Weekly Report, Domains)
  createJob: (payload: { product_id?: number; job_type?: string; payload?: Record<string, unknown> }) =>
    request<any>('/api/jobs', { method: 'POST', body: JSON.stringify(payload) }),
  listJobs: (productId?: number) =>
    request<any[]>(`/api/jobs${productId ? `?product_id=${productId}` : ''}`),
  cancelJob: (jobId: number) => request<any>(`/api/jobs/${jobId}/cancel`, { method: 'POST' }),
  getWorkerStatus: () => request<{ worker: any; daily_budget: any }>('/api/worker/status'),
  updateWorkerSchedule: (payload: { schedule_enabled: boolean; schedule_interval_hours: number }) =>
    request<any>('/api/worker/schedule', { method: 'POST', body: JSON.stringify(payload) }),
  listQueries: (productId: number) => request<any[]>(`/api/queries?product_id=${productId}`),
  listNeedsReview: (productId?: number) =>
    request<any[]>(`/api/needs-review${productId ? `?product_id=${productId}` : ''}`),
  listSuggestedDomains: (productId?: number) =>
    request<any[]>(`/api/domains/suggested${productId ? `?product_id=${productId}` : ''}`),
  decideSuggestedDomain: (domainId: number, status: 'approved' | 'rejected') =>
    request<any>(`/api/domains/suggested/${domainId}/decision`, {
      method: 'POST',
      body: JSON.stringify({ status }),
    }),
  getWeeklyReport: (productId?: number, days = 7) =>
    request<any>(`/api/reports/weekly?format=json&days=${days}${productId ? `&product_id=${productId}` : ''}`),
  downloadWeeklyReportCsv: async (productId?: number, days = 7) => {
    const apiKey = getStoredApiKey()
    const url = `${API_BASE}/api/reports/weekly?format=csv&days=${days}${productId ? `&product_id=${productId}` : ''}`
    const res = await fetch(url, { headers: apiKey ? { 'X-API-Key': apiKey } : {} })
    if (!res.ok) throw new ApiError(`CSV export failed (${res.status})`, res.status)
    const blob = await res.blob()
    const objectUrl = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = 'intentradar_weekly_report.csv'
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(objectUrl)
  },
}
