import { useState } from 'react'
import {
  Activity,
  CheckCircle2,
  Clock,
  Globe,
  Play,
  Send,
  Square,
  XCircle,
} from 'lucide-react'
import { api } from '../api/client'
import type { ProductProfile, SourceConnectorMeta } from '../types'

interface Props {
  product: ProductProfile | null
  connectors: SourceConnectorMeta[]
  workerStatus: { worker: any; daily_budget: any } | null
  jobs: any[]
  suggestedDomains: any[]
  onRefresh: () => void
}

export function SearchWorkerPanel({
  product,
  connectors,
  workerStatus,
  jobs,
  suggestedDomains,
  onRefresh,
}: Props) {
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [selectedSources, setSelectedSources] = useState<string[]>([
    'hackernews',
    'github',
    'stackexchange',
  ])
  const [manualText, setManualText] = useState('')
  const [manualUrl, setManualUrl] = useState('https://news.ycombinator.com/item?id=1')
  const [schedHours, setSchedHours] = useState<number>(
    workerStatus?.worker?.schedule_interval_hours || 24,
  )

  const worker = workerStatus?.worker
  const budget = workerStatus?.daily_budget

  const handleEnqueueSearch = async () => {
    if (!product) return
    setBusy(true)
    setErr(null)
    setMsg(null)
    try {
      const job = await api.createJob({
        product_id: product.id,
        job_type: 'discovery',
        payload: {
          mode: 'live_apis',
          sources: selectedSources,
          max_pages: 25,
          auto_enrich_approved: true,
        },
      })
      setMsg(`تم إرسال مهمة البحث #${job.id} إلى قائمة الانتظار — سيلتقطها العامل (Worker) تلقائياً.`)
      onRefresh()
    } catch (e: any) {
      setErr(e.message || 'تعذر إنشاء مهمة البحث')
    } finally {
      setBusy(false)
    }
  }

  const handleQuickManualCheck = async () => {
    if (!product || manualText.trim().length < 15) {
      setErr('أدخل نصاً من 15 حرفاً على الأقل للفحص المباشر.')
      return
    }
    setBusy(true)
    setErr(null)
    setMsg(null)
    try {
      const run = await api.runDiscovery({
        product_id: product.id,
        mode: 'manual_batch',
        manual_signals: [
          {
            source_type: 'manual',
            source_url: manualUrl.trim() || 'https://news.ycombinator.com/item?id=1',
            source_title: manualText.trim().slice(0, 80),
            raw_text: manualText.trim(),
          },
        ],
      })
      setMsg(
        `اكتمل الفحص المباشر: موثّق=${run.verified_signals} · يحتاج مراجعة=${run.revisit_signals} · مرفوض=${run.rejected_signals}`,
      )
      setManualText('')
      onRefresh()
    } catch (e: any) {
      setErr(e.message || 'تعذر فحص النص')
    } finally {
      setBusy(false)
    }
  }

  const handleCancelJob = async (jobId: number) => {
    try {
      await api.cancelJob(jobId)
      onRefresh()
    } catch (e: any) {
      setErr(e.message || 'تعذر إيقاف المهمة')
    }
  }

  const handleToggleSchedule = async (enabled: boolean) => {
    try {
      await api.updateWorkerSchedule({
        schedule_enabled: enabled,
        schedule_interval_hours: schedHours,
      })
      setMsg(enabled ? `تم تفعيل الجدولة كل ${schedHours} ساعة.` : 'تم إيقاف الجدولة التلقائية.')
      onRefresh()
    } catch (e: any) {
      setErr(e.message || 'تعذر تحديث الجدولة')
    }
  }

  const handleDomainDecision = async (id: number, decision: 'approved' | 'rejected') => {
    try {
      await api.decideSuggestedDomain(id, decision)
      onRefresh()
    } catch (e: any) {
      setErr(e.message || 'تعذر حفظ القرار')
    }
  }

  if (!product) {
    return (
      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-400">
        عرّف منتجك أولاً في تبويب <strong>المنتج</strong> لتشغيل البحث المستقل.
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {/* Worker Status & Daily Budget Strip */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold text-white flex items-center gap-2">
              <Activity className="w-4 h-4 text-emerald-400" />
              حالة العامل الخلفي (Worker)
            </span>
            <span
              className={`text-[11px] font-mono px-2 py-0.5 rounded-full border ${
                worker?.online
                  ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                  : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
              }`}
            >
              {worker?.online ? 'متصل (Online)' : 'متوقف (Offline)'}
            </span>
          </div>
          <div className="text-xs text-slate-400">
            آخر اتصال:{' '}
            <span className="font-mono text-slate-200">
              {worker?.last_seen_at ? new Date(worker.last_seen_at).toLocaleString('ar-EG') : 'لم يتصل بعد'}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-800 text-xs">
            <Clock className="w-3.5 h-3.5 text-cyan-400" />
            <span className="text-slate-300">الجدولة اليومية (كل ساعة):</span>
            <input
              type="number"
              min={1}
              max={168}
              value={schedHours}
              onChange={(e) => setSchedHours(Number(e.target.value) || 24)}
              className="w-16 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs font-mono text-white"
            />
            <button
              onClick={() => handleToggleSchedule(!worker?.schedule_enabled)}
              className="rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 px-3 py-1 text-xs text-white"
            >
              {worker?.schedule_enabled ? 'إيقاف الجدولة' : 'تفعيل الجدولة'}
            </button>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2 text-xs">
          <div className="font-bold text-white">الميزانية اليومية (Daily Guardrails)</div>
          <div className="grid grid-cols-3 gap-2 pt-1 font-mono">
            <div className="rounded-xl bg-slate-950/70 p-2.5 border border-slate-800">
              <div className="text-[10px] text-slate-400">الاستعلامات</div>
              <div className="text-sm font-bold text-cyan-300">
                {budget?.queries_used ?? 0} / {budget?.queries_limit ?? 50}
              </div>
            </div>
            <div className="rounded-xl bg-slate-950/70 p-2.5 border border-slate-800">
              <div className="text-[10px] text-slate-400">الصفحات</div>
              <div className="text-sm font-bold text-emerald-300">
                {budget?.pages_used ?? 0} / {budget?.pages_limit ?? 200}
              </div>
            </div>
            <div className="rounded-xl bg-slate-950/70 p-2.5 border border-slate-800">
              <div className="text-[10px] text-slate-400">التكلفة ($)</div>
              <div className="text-sm font-bold text-amber-300">
                ${Number(budget?.cost_usd ?? 0).toFixed(3)} / ${budget?.cost_limit_usd ?? 1}
              </div>
            </div>
          </div>
        </div>
      </div>

      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
          {err}
        </div>
      )}
      {msg && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs text-emerald-200">
          {msg}
        </div>
      )}

      {/* Search Launch & Quick Single-Post Test */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
          <h3 className="font-bold text-white text-sm flex items-center gap-2">
            <Play className="w-4 h-4 text-emerald-400" />
            إرسال مهمة بحث للعامل ({product.name})
          </h3>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {/* SearXNG Local Web Search Provider (Full-Page Trafilatura/Crawl4AI) */}
            <label
              className={`flex items-center justify-between gap-2 p-2.5 rounded-xl border text-xs cursor-pointer ${
                selectedSources.includes('searxng')
                  ? 'border-cyan-500/50 bg-cyan-500/10 text-white'
                  : 'border-slate-800 bg-slate-950/50 text-slate-300'
              }`}
            >
              <div className="flex items-center gap-2 min-w-0">
                <input
                  type="checkbox"
                  checked={selectedSources.includes('searxng')}
                  onChange={(e) =>
                    setSelectedSources((prev) =>
                      e.target.checked ? [...prev, 'searxng'] : prev.filter((s) => s !== 'searxng'),
                    )
                  }
                  className="accent-cyan-500"
                />
                <span className="truncate">بحث الويب (SearXNG + جلب كامل)</span>
              </div>
              <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-cyan-500/20 text-cyan-300">
                WORKER
              </span>
            </label>
            {connectors.map((c) => {
              const enabled = c.enabled !== false && c.runtime_status !== 'DISABLED'
              const checked = enabled && selectedSources.includes(c.id)
              return (
                <label
                  key={c.id}
                  className={`flex items-center justify-between gap-2 p-2.5 rounded-xl border text-xs ${
                    !enabled
                      ? 'border-slate-800/50 bg-slate-950/30 text-slate-500 opacity-60 cursor-not-allowed'
                      : checked
                        ? 'border-emerald-500/50 bg-emerald-500/10 text-white cursor-pointer'
                        : 'border-slate-800 bg-slate-950/50 text-slate-300 cursor-pointer'
                  }`}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={!enabled}
                      onChange={(e) => {
                        if (!enabled) return
                        setSelectedSources((prev) =>
                          e.target.checked ? [...prev, c.id] : prev.filter((s) => s !== c.id),
                        )
                      }}
                      className="accent-emerald-500"
                    />
                    <span className="truncate">{c.name_ar}</span>
                  </div>
                  <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                    {enabled ? 'READY' : 'DISABLED'}
                  </span>
                </label>
              )
            })}
          </div>

          <button
            onClick={handleEnqueueSearch}
            disabled={busy || selectedSources.length === 0}
            className="w-full sm:w-auto rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 font-bold px-5 py-2.5 text-xs inline-flex items-center justify-center gap-2 transition"
          >
            <Play className="w-4 h-4" />
            {busy ? 'جاري الإرسال...' : 'ابدأ البحث عبر العامل الخلفي'}
          </button>
        </div>

        {/* Instant Manual Post Verification */}
        <div className="lg:col-span-5 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 space-y-3">
          <h3 className="font-bold text-white text-sm flex items-center gap-2">
            <Send className="w-4 h-4 text-cyan-400" />
            اختبار فوري لنص منشور (عربي / إنجليزي)
          </h3>
          <input
            value={manualUrl}
            onChange={(e) => setManualUrl(e.target.value)}
            dir="ltr"
            placeholder="https://..."
            className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-slate-200"
          />
          <textarea
            rows={4}
            value={manualText}
            onChange={(e) => setManualText(e.target.value)}
            placeholder="مثال: عايزين بديل لزوهو عشان غالي علينا..."
            className="w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-xs text-white"
          />
          <button
            onClick={handleQuickManualCheck}
            disabled={busy}
            className="rounded-xl bg-cyan-500 hover:bg-cyan-400 disabled:opacity-50 text-slate-950 font-bold px-4 py-2 text-xs"
          >
            فحص وتأهيل النص
          </button>
        </div>
      </div>

      {/* Jobs Log */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 text-sm font-bold text-white">
          سجل مهام البحث (Jobs & Stop Reasons)
        </div>
        {jobs.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-500">
            لا توجد مهام مسجلة بعد — اضغط «ابدأ البحث» لإرسال أول مهمة إلى العامل.
          </div>
        ) : (
          <div className="divide-y divide-slate-800/70">
            {jobs.map((j) => (
              <div key={j.id} className="p-4 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 font-mono">
                    <span className="font-bold text-white">Job #{j.id}</span>
                    <span className="px-2 py-0.5 rounded bg-slate-800 text-cyan-300">{j.status}</span>
                    {j.claimed_by && <span className="text-slate-400">worker: {j.claimed_by}</span>}
                  </div>
                  <div className="text-slate-300">
                    سبب التوقف / النتيجة: <strong>{j.stop_reason || j.error_message || 'قيد التنفيذ'}</strong>
                  </div>
                </div>
                {(j.status === 'queued' || j.status === 'running') && (
                  <button
                    onClick={() => handleCancelJob(j.id)}
                    className="shrink-0 rounded-lg border border-rose-500/40 bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 px-3 py-1.5 text-xs inline-flex items-center gap-1"
                  >
                    <Square className="w-3 h-3" /> إيقاف
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Suggested New Domains */}
      {suggestedDomains.length > 0 && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-800 text-sm font-bold text-white flex items-center gap-2">
            <Globe className="w-4 h-4 text-violet-400" />
            مواقع جديدة مقترحة كمصادر دائمة (بانتظار موافقتك)
          </div>
          <div className="divide-y divide-slate-800/70">
            {suggestedDomains.map((d) => (
              <div key={d.id} className="p-4 text-xs flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="font-mono font-bold text-white">{d.domain}</div>
                  <div className="text-slate-400">
                    نتائج مقبولة: {d.accepted_count} · إجمالي: {d.hits_count} · الحالة: {d.status}
                  </div>
                </div>
                {d.status === 'suggested' && (
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => handleDomainDecision(d.id, 'approved')}
                      className="rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-300 px-3 py-1.5 inline-flex items-center gap-1"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" /> اعتماد كمصدر
                    </button>
                    <button
                      onClick={() => handleDomainDecision(d.id, 'rejected')}
                      className="rounded-lg bg-rose-500/20 hover:bg-rose-500/30 text-rose-300 px-3 py-1.5 inline-flex items-center gap-1"
                    >
                      <XCircle className="w-3.5 h-3.5" /> رفض
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
