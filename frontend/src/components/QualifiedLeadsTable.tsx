import { useState } from 'react'
import {
  Check,
  Code2,
  Copy,
  Download,
  ExternalLink,
  Layers,
  Lock,
  Sparkles,
  X,
} from 'lucide-react'
import { api } from '../api/client'
import { ENRICHMENT_LABELS, INTENT_LABELS, OUTCOME_OPTIONS, TIER_LABELS } from '../labels'
import type { QualifiedLead, QualifiedLeadDetail } from '../types'

interface Props {
  leads: QualifiedLead[]
  productId?: number
  onUpdated: () => void
}

function safeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null
  const trimmed = url.trim()
  return /^https?:\/\//i.test(trimmed) ? trimmed : null
}

export function QualifiedLeadsTable({ leads, productId, onUpdated }: Props) {
  const [tierFilter, setTierFilter] = useState<string>('')
  const [intentFilter, setIntentFilter] = useState<string>('')
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<QualifiedLeadDetail | null>(null)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [actionMsg, setActionMsg] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)

  const filtered = leads.filter((l) => {
    if (tierFilter && l.priority_tier !== tierFilter) return false
    if (intentFilter && l.intent_type !== intentFilter) return false
    if (
      search &&
      !`${l.entity} ${l.signal} ${l.evidence_quote}`.toLowerCase().includes(search.toLowerCase())
    ) {
      return false
    }
    return true
  })

  const openDetail = async (leadId: number) => {
    setLoadingDetail(true)
    setActionMsg(null)
    try {
      const detail = await api.getLeadDetail(leadId)
      setSelected(detail)
    } finally {
      setLoadingDetail(false)
    }
  }

  const handleFeedback = async (leadId: number, outcome: string) => {
    setActionMsg(null)
    await api.recordFeedback(leadId, { outcome })
    const updated = await api.getLeadDetail(leadId)
    setSelected(updated)
    setActionMsg(`تم تسجيل نتيجة المبيعات (${outcome}) لتغذية حلقة التعلم`)
    onUpdated()
  }

  const handleApproveAndEnrich = async (leadId: number) => {
    setActionMsg(null)
    try {
      await api.approveEnrichment(leadId)
      await api.enrichLead(leadId, false)
      const updated = await api.getLeadDetail(leadId)
      setSelected(updated)
      setActionMsg('تم اعتماد التأهيل وتنفيذ الإثراء الانتقائي بنجاح')
      onUpdated()
    } catch (err: any) {
      setActionMsg(err.message || 'تعذر تنفيذ الإثراء')
    }
  }

  const handleExportJson = async () => {
    const data = await api.exportStrictJson(productId)
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `qualified-buyers-product-${productId || 'all'}.json`
    a.click()
    URL.revokeObjectURL(url)
  }

  const copyStrictJson = () => {
    if (!selected) return
    navigator.clipboard.writeText(JSON.stringify(selected.strict_json, null, 2))
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  return (
    <div className="space-y-4">
      {/* Filters Bar */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5 flex-1">
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="بحث باسم الشركة أو الإشارة أو الدليل..."
            className="rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2 text-xs text-white w-60 focus:outline-none focus:border-emerald-500"
          />
          <select
            value={tierFilter}
            onChange={(e) => setTierFilter(e.target.value)}
            className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200"
          >
            <option value="">كل مستويات الأولوية</option>
            <option value="high_priority">أولوية مرتفعة (80–100)</option>
            <option value="needs_verification">يحتاج تحقق إضافي (60–79)</option>
            <option value="low_priority">منخفض (&lt;60)</option>
          </select>
          <select
            value={intentFilter}
            onChange={(e) => setIntentFilter(e.target.value)}
            className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200"
          >
            <option value="">كل إشارات الشراء</option>
            {Object.entries(INTENT_LABELS)
              .filter(([k]) => k !== 'none')
              .map(([k, v]) => (
                <option key={k} value={k}>
                  {v.ar}
                </option>
              ))}
          </select>
        </div>

        <button
          onClick={handleExportJson}
          disabled={leads.length === 0}
          className="rounded-xl border border-cyan-500/40 bg-cyan-500/10 hover:bg-cyan-500/20 disabled:opacity-40 text-cyan-300 px-3.5 py-2 text-xs font-semibold flex items-center gap-1.5 transition"
        >
          <Download className="w-3.5 h-3.5" />
          تصدير JSON الموحد ({filtered.length})
        </button>
      </div>

      {/* Table */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 overflow-hidden">
        {filtered.length === 0 ? (
          <div className="p-12 text-center text-sm text-slate-400">
            لا يوجد عملاء مؤهلون بعد. انتقل إلى تبويب <strong>وكيل البحث والاختبار</strong> لتشغيل
            اختبار الـ 100 إشارة أو البحث متعدد المصادر.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-right">
              <thead className="bg-slate-950/70 text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="py-3 px-4">العميل المحتمل / الشركة</th>
                  <th className="py-3 px-3">إشارة الشراء والدليل</th>
                  <th className="py-3 px-3 text-center">Intent</th>
                  <th className="py-3 px-3 text-center">Fit</th>
                  <th className="py-3 px-3 text-center">احتمال الشراء</th>
                  <th className="py-3 px-3">التأهيل والإثراء</th>
                  <th className="py-3 px-3">نتيجة المبيعات</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {filtered.map((lead) => {
                  const intentMeta = INTENT_LABELS[lead.intent_type] || INTENT_LABELS.none
                  const enrichMeta =
                    ENRICHMENT_LABELS[lead.enrichment_status] || ENRICHMENT_LABELS.not_eligible
                  const tierMeta = TIER_LABELS[lead.priority_tier] || TIER_LABELS.low_priority
                  const outcomeMeta = OUTCOME_OPTIONS.find((o) => o.value === lead.latest_outcome)

                  return (
                    <tr
                      key={lead.id}
                      onClick={() => openDetail(lead.id)}
                      className="hover:bg-slate-800/40 cursor-pointer transition"
                    >
                      <td className="py-3.5 px-4">
                        <div className="font-bold text-white flex items-center gap-1.5">
                          {lead.entity}
                          {lead.signal_count > 1 && (
                            <span
                              title="تم دمج عدة إشارات مستقلة لهذا الكيان عبر Entity Resolution"
                              className="inline-flex items-center gap-0.5 text-[10px] font-mono px-1.5 py-0.5 rounded bg-violet-500/20 text-violet-300 border border-violet-500/30"
                            >
                              <Layers className="w-2.5 h-2.5" /> {lead.signal_count} إشارات
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-slate-500 font-mono mt-0.5">
                          {lead.entity_domain || lead.evidence_date}
                        </div>
                      </td>

                      <td className="py-3.5 px-3 max-w-sm">
                        <span
                          className={`inline-block text-[10px] px-2 py-0.5 rounded-md border font-semibold mb-1 ${intentMeta.color}`}
                        >
                          {intentMeta.ar}
                        </span>
                        <div className="text-slate-300 line-clamp-1">{lead.signal}</div>
                      </td>

                      {/* THREE SEPARATE SCORES */}
                      <td className="py-3.5 px-3 text-center">
                        <ScorePill value={Math.round(lead.intent_score)} tone="emerald" />
                      </td>
                      <td className="py-3.5 px-3 text-center">
                        <ScorePill value={Math.round(lead.fit_score)} tone="cyan" />
                      </td>
                      <td className="py-3.5 px-3 text-center">
                        <div className="font-mono font-bold text-violet-300 text-sm">
                          {(lead.purchase_probability * 100).toFixed(0)}%
                        </div>
                        <div className="text-[10px] text-slate-500 font-mono">
                          {lead.scoring_model_version}
                        </div>
                      </td>

                      <td className="py-3.5 px-3">
                        <div className="flex flex-col gap-1 items-start">
                          <span className={`text-[10px] px-2 py-0.5 rounded border ${tierMeta.color}`}>
                            {tierMeta.ar}
                          </span>
                          <span className={`text-[10px] px-2 py-0.5 rounded border ${enrichMeta.color}`}>
                            {enrichMeta.ar}
                          </span>
                        </div>
                      </td>

                      <td className="py-3.5 px-3">
                        <span className="text-[11px] px-2 py-1 rounded-lg bg-slate-800 text-slate-300 border border-slate-700">
                          {outcomeMeta?.ar || lead.latest_outcome}
                        </span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Lead Active Qualification Drawer */}
      {(selected || loadingDetail) && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex justify-start">
          <div className="w-full max-w-2xl bg-[#0B1120] border-l border-slate-800 h-full overflow-y-auto p-6 space-y-5 shadow-2xl">
            {loadingDetail || !selected ? (
              <div className="text-center text-slate-400 py-20">جاري تحميل ملف التأهيل...</div>
            ) : (
              <>
                <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-4">
                  <div>
                    <div className="text-xs text-cyan-400 font-mono">
                      Lead #{selected.id} · {selected.signal_count} Verified Signal(s)
                    </div>
                    <h3 className="text-xl font-extrabold text-white mt-0.5">{selected.entity}</h3>
                    <p className="text-xs text-slate-400 mt-1">{selected.signal}</p>
                  </div>
                  <button
                    onClick={() => setSelected(null)}
                    className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                {/* 3 Separated Scores */}
                <div className="grid grid-cols-3 gap-3">
                  <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3 text-center">
                    <div className="text-[11px] text-emerald-300">Intent Score</div>
                    <div className="text-2xl font-extrabold font-mono text-white">
                      {Math.round(selected.intent_score)}
                    </div>
                    <div className="text-[10px] text-slate-400">قوة إشارات الشراء</div>
                  </div>
                  <div className="rounded-xl border border-cyan-500/30 bg-cyan-500/5 p-3 text-center">
                    <div className="text-[11px] text-cyan-300">Fit Score</div>
                    <div className="text-2xl font-extrabold font-mono text-white">
                      {Math.round(selected.fit_score)}
                    </div>
                    <div className="text-[10px] text-slate-400">ملاءمة المنتج والـ ICP</div>
                  </div>
                  <div className="rounded-xl border border-violet-500/30 bg-violet-500/5 p-3 text-center">
                    <div className="text-[11px] text-violet-300">
                      {selected.scoring_model_version === 'heuristic_v1'
                        ? 'تقدير مبدئي (غير معايَر)'
                        : 'Purchase Probability (ML)'}
                    </div>
                    <div className="text-2xl font-extrabold font-mono text-white">
                      {(selected.purchase_probability * 100).toFixed(1)}%
                    </div>
                    <div className="text-[10px] text-slate-400 font-mono">
                      {selected.scoring_model_version}
                    </div>
                  </div>
                </div>

                {/* Multi-Factor Breakdown */}
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2.5">
                  <div className="text-xs font-bold text-white flex justify-between">
                    <span>تفصيل عوامل التقييم (Multi-Factor Breakdown)</span>
                    <span className="font-mono text-emerald-300">
                      Priority: {selected.priority_score}/100
                    </span>
                  </div>
                  {[
                    { k: 'purchase_intent', label: 'Purchase Intent (30%)' },
                    { k: 'problem_awareness', label: 'Problem Awareness (20%)' },
                    { k: 'product_fit', label: 'Product Fit (20%)', src: 'fit' },
                    { k: 'buying_readiness', label: 'Buying Readiness (15%)' },
                    { k: 'engagement_signals', label: 'Engagement Signals (10%)' },
                    { k: 'recency', label: 'Recency (5%)' },
                  ].map((item) => {
                    const val =
                      item.src === 'fit'
                        ? Number(selected.fit_breakdown?.product_fit ?? selected.fit_score)
                        : Number(selected.intent_breakdown?.[item.k] ?? 0)
                    return (
                      <div key={item.k} className="grid grid-cols-12 items-center gap-2 text-[11px]">
                        <span className="col-span-5 text-slate-300">{item.label}</span>
                        <div className="col-span-5 h-2 rounded-full bg-slate-800 overflow-hidden">
                          <div
                            className="h-full bg-gradient-to-l from-emerald-400 to-cyan-500 rounded-full"
                            style={{ width: `${Math.min(100, Math.round(val))}%` }}
                          />
                        </div>
                        <span className="col-span-2 text-left font-mono text-slate-200">
                          {Math.round(val)}
                        </span>
                      </div>
                    )
                  })}
                </div>

                {/* Verified Evidence Trail */}
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2.5">
                  <div className="text-xs font-bold text-white">
                    الأدلة المقتبسة والموثّقة من المصادر ({selected.assessments.length})
                  </div>
                  {selected.assessments.map((a) => (
                    <div
                      key={a.id}
                      className="rounded-lg bg-slate-950/80 border border-slate-800 p-3 space-y-1.5 text-xs"
                    >
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="text-emerald-300 font-semibold">
                          ✓ دليل موثّق حرفياً ({a.extraction_method})
                        </span>
                        <span className="font-mono text-slate-500">{a.evidence_date}</span>
                      </div>
                      <blockquote className="text-slate-200 border-r-2 border-cyan-500 pr-2.5 italic">
                        “{a.evidence_quote}”
                      </blockquote>
                      {safeExternalUrl(a.evidence_url) ? (
                        <a
                          href={safeExternalUrl(a.evidence_url)!}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-[11px] font-mono text-cyan-400 hover:underline break-all"
                        >
                          <ExternalLink className="w-3 h-3 shrink-0" />
                          {a.evidence_url}
                        </a>
                      ) : (
                        <span className="text-[11px] font-mono text-rose-400">
                          [Blocked unsafe URL]
                        </span>
                      )}
                    </div>
                  ))}
                </div>

                {/* Selective Enrichment Panel */}
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-white flex items-center gap-1.5">
                      <Sparkles className="w-3.5 h-3.5 text-cyan-400" />
                      الإثراء الانتقائي (Selective Enrichment)
                    </span>
                    <span className="text-[11px] font-mono text-slate-400">
                      status: {selected.enrichment_status}
                    </span>
                  </div>

                  {selected.enrichment_data ? (
                    <div className="text-xs space-y-1.5 text-slate-300 bg-slate-950/70 p-3 rounded-lg border border-slate-800">
                      <div>
                        <strong className="text-slate-200">المنافسون المرصودون:</strong>{' '}
                        {(selected.enrichment_data.observed_competitor_stack || []).join(', ') || '—'}
                      </div>
                      <div>
                        <strong className="text-slate-200">الأدوار / الصناعات المرصودة:</strong>{' '}
                        {[
                          ...(selected.enrichment_data.observed_buyer_roles || []),
                          ...(selected.enrichment_data.observed_industries || []),
                        ].join(' · ') || '—'}
                      </div>
                      <div>
                        <strong className="text-slate-200">زاوية التواصل المقترحة:</strong>{' '}
                        <span className="text-emerald-300">
                          {selected.enrichment_data.recommended_outreach_angle}
                        </span>
                      </div>
                      <div className="text-[10px] text-slate-500 pt-1">
                        {selected.enrichment_data.data_integrity_note}
                      </div>
                    </div>
                  ) : (
                    <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-xs space-y-2">
                      <div className="flex items-center gap-2 text-amber-300 font-semibold">
                        <Lock className="w-4 h-4" />
                        الإثراء متوقف تلقائياً (Qualify First, Enrich Later)
                      </div>
                      <p className="text-slate-300">
                        لم يجتز المرشح عتبة الأولوية المرتفعة تلقائياً بعد، لذا لم تُهدر موارد في جمع
                        بياناته التفصيلية. يمكنك اعتماده يدوياً إذا تحققت منه:
                      </p>
                      <button
                        onClick={() => handleApproveAndEnrich(selected.id)}
                        className="rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold px-3.5 py-1.5 text-xs transition"
                      >
                        اعتماد التأهيل وتنفيذ الإثراء الانتقائي الآن
                      </button>
                    </div>
                  )}
                </div>

                {/* Sales Feedback Loop */}
                <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2.5">
                  <div className="text-xs font-bold text-white">
                    تحديث نتيجة المبيعات (تغذية حلقة التعلم ML Feedback Loop)
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {OUTCOME_OPTIONS.filter((o) => o.value !== 'uncontacted').map((opt) => (
                      <button
                        key={opt.value}
                        onClick={() => handleFeedback(selected.id, opt.value)}
                        className={`text-[11px] px-2.5 py-1.5 rounded-lg border transition ${
                          selected.latest_outcome === opt.value
                            ? 'bg-emerald-500 text-slate-950 border-emerald-400 font-bold'
                            : opt.positive
                              ? 'border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/15'
                              : opt.negative
                                ? 'border-rose-500/30 text-rose-300 hover:bg-rose-500/15'
                                : 'border-slate-700 text-slate-300 hover:bg-slate-800'
                        }`}
                      >
                        {opt.ar}
                      </button>
                    ))}
                  </div>
                  {actionMsg && (
                    <div className="text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/20 rounded-lg px-3 py-2">
                      {actionMsg}
                    </div>
                  )}
                </div>

                {/* Strict JSON Contract */}
                <div className="rounded-xl border border-slate-800 bg-slate-950 p-4 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-mono text-slate-400 flex items-center gap-1.5">
                      <Code2 className="w-3.5 h-3.5 text-cyan-400" />
                      Strict Agent JSON Contract
                    </span>
                    <button
                      onClick={copyStrictJson}
                      className="text-[11px] text-cyan-300 hover:text-cyan-200 flex items-center gap-1"
                    >
                      {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                      {copied ? 'تم النسخ' : 'نسخ JSON'}
                    </button>
                  </div>
                  <pre
                    dir="ltr"
                    className="text-[11px] font-mono text-emerald-300 overflow-x-auto leading-relaxed"
                  >
                    {JSON.stringify(selected.strict_json, null, 2)}
                  </pre>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function ScorePill({ value, tone }: { value: number; tone: 'emerald' | 'cyan' }) {
  const cls =
    value >= 80
      ? tone === 'emerald'
        ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
        : 'bg-cyan-500/20 text-cyan-300 border-cyan-500/40'
      : value >= 60
        ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
        : 'bg-slate-800 text-slate-400 border-slate-700'
  return (
    <span className={`inline-block font-mono font-bold px-2.5 py-1 rounded-lg border ${cls}`}>
      {value}
    </span>
  )
}
