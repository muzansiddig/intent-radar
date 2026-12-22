import {
  Activity,
  CheckCircle2,
  Coins,
  Filter,
  Flame,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from 'lucide-react'
import type { AnalyticsSummary } from '../types'
import { INTENT_LABELS } from '../labels'

interface Props {
  analytics: AnalyticsSummary | null
  onQuickBenchmark: () => void
  runningBenchmark: boolean
}

export function OverviewDashboard({ analytics, onQuickBenchmark, runningBenchmark }: Props) {
  if (!analytics) {
    return (
      <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center text-slate-400">
        جاري تحميل بيانات المحرك...
      </div>
    )
  }

  const savedPct =
    analytics.total_raw_signals > 0
      ? Math.round((analytics.enrichment_saved_count / analytics.total_raw_signals) * 100)
      : 0

  const funnelStages = [
    { label: '1. إشارات خام (Research Agent)', value: analytics.total_raw_signals, color: 'bg-slate-500' },
    { label: '2. إشارات موثّقة (Qualification)', value: analytics.verified_signals, color: 'bg-sky-500' },
    { label: '3. عملاء مؤهلون (بعد إزالة التكرار)', value: analytics.total_qualified_leads, color: 'bg-indigo-500' },
    { label: '4. أولوية مرتفعة (80–100)', value: analytics.high_priority_leads, color: 'bg-emerald-500' },
    { label: '5. إثراء بيانات انتقائي فقط', value: analytics.enriched_leads, color: 'bg-cyan-400' },
  ]
  const maxFunnel = Math.max(1, analytics.total_raw_signals)

  return (
    <div className="space-y-6">
      {/* Hero Banner when empty */}
      {analytics.total_raw_signals === 0 && (
        <div className="rounded-2xl border border-emerald-500/30 bg-gradient-to-l from-emerald-500/10 via-cyan-500/5 to-slate-900/80 p-6 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-2 text-xs font-semibold text-emerald-300 bg-emerald-500/15 px-3 py-1 rounded-full mb-2">
              <Sparkles className="w-3.5 h-3.5" />
              الخطوة الأولى المقترحة: اختبار الدقة قبل التوسع
            </div>
            <h2 className="text-xl font-bold text-white">
              اختبر وكيل البحث والتأهيل على 100 إشارة حقيقية (عربي + إنجليزي)
            </h2>
            <p className="text-sm text-slate-300 mt-1 max-w-2xl">
              سيقوم LangGraph Research Agent بجمع 100 إشارة متنوعة (نية شراء حقيقية، مقالات تعليمية،
              إعلانات، باحثين عن عمل، ومنشورات قديمة)، ثم يقيس النظام Precision و False Positive Rate
              ونسبة الموارد الموفّرة بفضل مبدأ <strong>Qualify First, Enrich Later</strong>.
            </p>
          </div>
          <button
            onClick={onQuickBenchmark}
            disabled={runningBenchmark}
            className="shrink-0 rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-60 text-slate-950 font-bold px-5 py-3 text-sm transition flex items-center gap-2 shadow-lg shadow-emerald-500/20"
          >
            <Flame className="w-4 h-4" />
            {runningBenchmark ? 'جاري تشغيل الاختبار...' : 'تشغيل اختبار الـ 100 إشارة الآن'}
          </button>
        </div>
      )}

      {/* KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard
          title="إشارات خام مكتشفة"
          value={analytics.total_raw_signals}
          sub={`تم رفض ${analytics.rejected_signals} محتوى غير شرائي (إعلان/تعليمي)`}
          icon={<Filter className="w-5 h-5 text-sky-400" />}
        />
        <KpiCard
          title="عملاء بأولوية مرتفعة (80+)"
          value={analytics.high_priority_leads}
          sub={`+ ${analytics.needs_verification_leads} يحتاج تحقق إضافي (60–79)`}
          icon={<Flame className="w-5 h-5 text-emerald-400" />}
        />
        <KpiCard
          title="موارد الإثراء الموفّرة"
          value={`${savedPct}%`}
          sub={`تم تفادي إثراء ${analytics.enrichment_saved_count} سجل غير مؤهل`}
          icon={<ShieldCheck className="w-5 h-5 text-cyan-400" />}
        />
        <KpiCard
          title="التكلفة لكل عميل مؤهل"
          value={`$${analytics.cost_per_qualified_lead.toFixed(3)}`}
          sub={`إجمالي التكلفة التقديرية: $${analytics.total_cost_usd.toFixed(3)}`}
          icon={<Coins className="w-5 h-5 text-amber-400" />}
        />
      </div>

      {/* Funnel + Quality Metrics */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Funnel */}
        <div className="lg:col-span-7 rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h3 className="font-bold text-white flex items-center gap-2">
                <Activity className="w-4 h-4 text-emerald-400" />
                مسار التأهيل النشط (Qualify First, Enrich Later)
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                فصل كامل بين وكيل البحث (Research) ومحرك التقييم (Scoring) والإثراء الانتقائي
              </p>
            </div>
            <span className="text-xs font-mono px-2.5 py-1 rounded-lg bg-slate-800 text-cyan-300 border border-slate-700">
              Model: {analytics.active_model_version}
            </span>
          </div>

          <div className="space-y-3.5">
            {funnelStages.map((s) => {
              const pct = Math.max(4, Math.round((s.value / maxFunnel) * 100))
              return (
                <div key={s.label}>
                  <div className="flex justify-between text-xs mb-1">
                    <span className="text-slate-300 font-medium">{s.label}</span>
                    <span className="font-mono font-semibold text-white">{s.value}</span>
                  </div>
                  <div className="h-2.5 w-full rounded-full bg-slate-800 overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all duration-500 ${s.color}`}
                      style={{ width: `${s.value === 0 ? 0 : pct}%` }}
                    />
                  </div>
                </div>
              )
            })}
          </div>

          {/* Intent Type Distribution */}
          <div className="mt-6 pt-4 border-t border-slate-800">
            <h4 className="text-xs font-semibold text-slate-400 mb-3">توزيع أنواع إشارات الشراء المكتشفة</h4>
            <div className="flex flex-wrap gap-2">
              {Object.entries(analytics.intent_distribution).length === 0 ? (
                <span className="text-xs text-slate-500">لا توجد إشارات بعد</span>
              ) : (
                Object.entries(analytics.intent_distribution).map(([key, count]) => {
                  const meta = INTENT_LABELS[key] || INTENT_LABELS.none
                  return (
                    <span
                      key={key}
                      className={`text-xs px-2.5 py-1 rounded-lg border font-medium ${meta.color}`}
                    >
                      {meta.ar}: <strong className="font-mono">{count}</strong>
                    </span>
                  )
                })
              )}
            </div>
          </div>
        </div>

        {/* Evaluation & Calibration Metrics */}
        <div className="lg:col-span-5 rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5 flex flex-col justify-between">
          <div>
            <h3 className="font-bold text-white flex items-center gap-2 mb-1">
              <TrendingUp className="w-4 h-4 text-cyan-400" />
              مؤشرات دقة النظام والمعايرة (Evaluation)
            </h3>
            <p className="text-xs text-slate-400 mb-4">
              تقاس من نتائج المبيعات الفعلية أو اختبار الـ 100 إشارة
            </p>

            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mb-5">
              <MetricTile
                label="Precision@5"
                value={analytics.precision_at_5 !== null ? `${Math.round(analytics.precision_at_5 * 100)}%` : '—'}
                accent="text-emerald-300"
              />
              <MetricTile
                label="Precision@10"
                value={analytics.precision_at_10 !== null ? `${Math.round(analytics.precision_at_10 * 100)}%` : '—'}
                accent="text-emerald-300"
              />
              <MetricTile
                label="معدل الاستجابة"
                value={
                  analytics.lead_response_rate !== undefined && analytics.lead_response_rate !== null
                    ? `${Math.round(analytics.lead_response_rate * 100)}%`
                    : '—'
                }
                accent="text-sky-300"
              />
              <MetricTile
                label="معدل طلب الديمو"
                value={
                  analytics.demo_request_rate !== undefined && analytics.demo_request_rate !== null
                    ? `${Math.round(analytics.demo_request_rate * 100)}%`
                    : '—'
                }
                accent="text-violet-300"
              />
              <MetricTile
                label="False Positive Rate"
                value={
                  analytics.false_positive_rate !== null
                    ? `${(analytics.false_positive_rate * 100).toFixed(1)}%`
                    : '—'
                }
                accent="text-rose-300"
              />
              <MetricTile
                label="Brier Score (أقل = أدق)"
                value={analytics.brier_score !== null ? analytics.brier_score.toFixed(3) : '—'}
                accent="text-cyan-300"
              />
            </div>

            {/* Calibration Bins */}
            <div>
              <div className="text-xs font-semibold text-slate-400 mb-2 flex items-center justify-between">
                <span>معايرة الاحتمال المتوقع مقابل التحقق الفعلي (Calibration)</span>
                {analytics.conversion_rate !== null && (
                  <span className="text-emerald-300 font-mono">
                    Conv: {(analytics.conversion_rate * 100).toFixed(1)}%
                  </span>
                )}
              </div>
              <div className="space-y-2">
                {analytics.calibration_bins.length === 0 ? (
                  <div className="text-xs text-slate-500 py-4 text-center border border-dashed border-slate-800 rounded-xl">
                    شغّل اختبار الـ 100 إشارة أو سجّل نتائج مبيعات لعرض منحنى المعايرة
                  </div>
                ) : (
                  analytics.calibration_bins.map((b) => (
                    <div key={b.bin} className="grid grid-cols-12 items-center gap-2 text-xs">
                      <span className="col-span-3 font-mono text-slate-400">{b.bin}</span>
                      <div className="col-span-6 h-2 rounded-full bg-slate-800 overflow-hidden relative">
                        <div
                          className="h-full bg-cyan-500/40 absolute top-0 left-0"
                          style={{ width: `${Math.round(b.predicted_avg * 100)}%` }}
                        />
                        {b.actual_rate !== null && (
                          <div
                            className="h-full bg-emerald-400 absolute top-0 left-0 opacity-85"
                            style={{ width: `${Math.round(b.actual_rate * 100)}%` }}
                          />
                        )}
                      </div>
                      <span className="col-span-3 text-left font-mono text-slate-300">
                        {b.actual_rate !== null ? `${Math.round(b.actual_rate * 100)}%` : '—'} ({b.count})
                      </span>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>

          <div className="mt-4 pt-3 border-t border-slate-800 flex items-center justify-between text-xs text-slate-400">
            <span className="flex items-center gap-1.5">
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
              طبقة الاستخراج: <strong className="text-slate-200">{analytics.llm_provider_status.provider}</strong>
            </span>
            <span className="font-mono text-slate-500">{analytics.llm_provider_status.model}</span>
          </div>
        </div>
      </div>
    </div>
  )
}

function KpiCard({
  title,
  value,
  sub,
  icon,
}: {
  title: string
  value: string | number
  sub: string
  icon: React.ReactNode
}) {
  return (
    <div className="rounded-2xl border border-slate-800/90 bg-slate-900/60 p-4 hover:border-slate-700 transition">
      <div className="flex items-center justify-between mb-2">
        <span className="text-xs font-medium text-slate-400">{title}</span>
        <div className="p-2 rounded-xl bg-slate-800/80">{icon}</div>
      </div>
      <div className="text-2xl font-extrabold font-mono text-white">{value}</div>
      <div className="text-xs text-slate-400 mt-1">{sub}</div>
    </div>
  )
}

function MetricTile({ label, value, accent }: { label: string; value: string; accent: string }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
      <div className="text-[11px] text-slate-400">{label}</div>
      <div className={`text-xl font-bold font-mono mt-0.5 ${accent}`}>{value}</div>
    </div>
  )
}
