export interface ProductProfile {
  id: number
  name: string
  category: string
  description: string
  problem_solved: string
  target_industries: string[]
  target_company_sizes: string[]
  target_roles: string[]
  competitors: string[]
  intent_keywords: string[]
  negative_keywords: string[]
  high_priority_threshold: number
  verify_threshold: number
  recency_window_days: number
  is_active: boolean
  created_at: string
}

export interface BenchmarkMetrics {
  total_evaluated: number
  true_positives: number
  false_positives: number
  true_negatives: number
  false_negatives: number
  precision: number
  recall: number
  f1_score: number
  false_positive_rate: number
  enrichment_resources_saved_pct: number
}

export interface AgentTraceItem {
  ts: string
  node: string
  message: string
  meta?: Record<string, unknown>
}

export interface DiscoveryRun {
  id: number
  product_id: number
  mode: string
  status: string
  sources_requested: string[]
  max_pages: number
  pages_scanned: number
  max_cost_usd: number
  estimated_cost_usd: number
  raw_signals_found: number
  verified_signals: number
  rejected_signals: number
  revisit_signals: number
  qualified_leads_created: number
  deduplicated_merges: number
  enriched_leads: number
  benchmark_metrics: BenchmarkMetrics | null
  agent_trace: AgentTraceItem[]
  started_at: string
  completed_at: string | null
}

export interface RunSignalInspection {
  raw_signal_id: number
  source_type: string
  source_url: string
  source_title: string
  crawler_engine: string
  ground_truth_buyer: boolean | null
  entity_name: string | null
  intent_type: string | null
  content_category: string | null
  evidence_quote: string | null
  evidence_verified: boolean
  verification_status: string
  rejection_reason: string | null
  confidence: number
}

export interface QualifiedLead {
  id: number
  product_id: number
  entity: string
  entity_domain: string | null
  entity_type: string
  signal: string
  intent_type: string
  evidence_quote: string
  evidence_url: string
  evidence_date: string
  intent_score: number
  fit_score: number
  purchase_probability: number
  priority_score: number
  intent_breakdown: Record<string, any>
  fit_breakdown: Record<string, any>
  scoring_model_version: string
  priority_tier: 'high_priority' | 'needs_verification' | 'low_priority'
  verification_status: string
  enrichment_status: 'not_eligible' | 'pending_verification' | 'approved' | 'enriched'
  enrichment_data: Record<string, any> | null
  signal_count: number
  estimated_cost_usd: number
  latest_outcome: string
  created_at: string
  updated_at: string
}

export interface SalesFeedbackEvent {
  id: number
  lead_id: number
  outcome: string
  notes: string | null
  deal_value_usd: number | null
  created_at: string
}

export interface QualifiedLeadDetail extends QualifiedLead {
  assessments: Array<{
    id: number
    raw_signal_id: number
    entity_name: string
    signal_summary: string
    intent_type: string
    content_category: string
    evidence_quote: string
    evidence_verified: boolean
    evidence_url: string
    evidence_date: string
    recency_days: number | null
    verification_status: string
    extraction_method: string
    confidence: number
  }>
  feedback_events: SalesFeedbackEvent[]
  strict_json: Record<string, unknown>
}

export interface ModelRun {
  id: number
  model_version: string
  algorithm: string
  sample_count: number
  positive_count: number
  precision_at_5: number
  precision_at_10: number
  brier_score: number
  roc_auc: number | null
  feature_importances: Record<string, number>
  is_active: boolean
  created_at: string
}

export interface AnalyticsSummary {
  total_runs: number
  total_raw_signals: number
  verified_signals: number
  rejected_signals: number
  revisit_signals: number
  total_qualified_leads: intOrNum
  high_priority_leads: number
  needs_verification_leads: number
  low_priority_leads: number
  enriched_leads: number
  enrichment_saved_count: number
  total_cost_usd: number
  cost_per_qualified_lead: number
  precision_at_5: number | null
  precision_at_10: number | null
  precision_at_20: number | null
  lead_response_rate?: number | null
  demo_request_rate?: number | null
  conversion_rate: number | null
  false_positive_rate: number | null
  brier_score: number | null
  calibration_bins: Array<{
    bin: string
    count: number
    predicted_avg: number
    actual_rate: number | null
  }>
  intent_distribution: Record<string, number>
  outcome_distribution: Record<string, number>
  active_model_version: string
  llm_provider_status: {
    provider: string
    model: string
    external_api: boolean
  }
}

type intOrNum = number

export interface SourceConnectorMeta {
  id: string
  name: string
  name_ar: string
  category: string
  strength_tier: 'very_strong' | 'strong' | 'medium_to_strong' | 'medium' | 'weak'
  strength_label_ar: string
  single_signal_intent_cap: number
  cost: string
  description_ar: string
  docs_url: string
  enabled?: boolean
  default_enabled: boolean
  requires_auth?: boolean
  auth_configured?: boolean
  runtime_status?: string
}

export interface SourceQualityRow {
  source_type: string
  strength_tier: string
  strength_label_ar: string
  raw_signals: number
  verified_signals: number
  rejected_signals?: number
  needs_review_signals?: number
  error_count?: number
  estimated_cost_usd?: number
  cost_per_correct_lead?: number | null
  valid_url_pct: number
  classification_pct: number
  deduplication_pct: number
  dated_pct: number
  qualification_pct: number
  qualified_leads: number
  sales_opportunities: number
  purchased: number
}

export interface SourceQualityResponse {
  targets: {
    valid_url_pct: number
    classification_pct: number
    deduplication_pct: number
    dated_pct: number
    qualification_pct: number
  }
  sources: SourceQualityRow[]
}

export interface CustomerOutcomeRow {
  lead_id: number
  entity: string
  source: string
  intent_signal: string
  intent_type: string
  intent_score: number
  fit_score: number
  purchase_probability: number
  contacted: 'Yes' | 'No'
  responded: 'Yes' | 'No'
  demo_requested: 'Yes' | 'No'
  purchased: 'Yes' | 'No'
  purchase_date: string
  latest_outcome: string
}

export interface UCISandboxResult {
  sandbox_mode: string
  scientific_isolation_warning: string
  total_sessions: number
  train_sessions: number
  test_sessions: number
  positive_rate_pct: number
  brier_score: number
  roc_auc: number | null
  precision_at_10: number | null
  precision_at_20: number | null
  calibration_bins: Array<{
    bin: string
    count: number
    predicted_avg: number
    actual_rate: number | null
  }>
  feature_importances: Record<string, number>
}
