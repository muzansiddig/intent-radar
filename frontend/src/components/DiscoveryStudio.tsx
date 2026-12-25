import { useState } from 'react'
import {
  Bot,
  CheckCircle2,
  FileSearch,
  Globe,
  Play,
  ShieldAlert,
  Sparkles,
  Terminal,
  XCircle,
} from 'lucide-react'
import { api } from '../api/client'
import type {
  DiscoveryRun,
  ProductProfile,
  RunSignalInspection,
  SourceConnectorMeta,
} from '../types'

interface Props {
  product: ProductProfile | null
  runs: DiscoveryRun[]
  connectors: SourceConnectorMeta[]
  capabilities: {
    crawlers: Record<string, boolean>
    ai_extraction: { provider: string; model: string; external_api: boolean }
    agent_orchestrator: string
    connectors_count?: number
  } | null
  onRunCompleted: () => void
}

export function DiscoveryStudio({
  product,
  runs,
  connectors,
  capabilities,
  onRunCompleted,
}: Props) {
  const [mode, setMode] = useState<'benchmark_100' | 'live_apis' | 'crawl_urls' | 'manual_batch'>('benchmark_100')
  const [maxPages, setMaxPages] = useState(100)
  const [maxCost, setMaxCost] = useState(1.5)
  const [autoEnrich, setAutoEnrich] = useState(true)
  const [sources, setSources] = useState<string[]>(['hackernews', 'stackexchange', 'github'])
  const [greenhouseBoards, setGreenhouseBoards] = useState('stripe, datadog, figma')
  const [urlsText, setUrlsText] = useState('')
  const [manualCompany, setManualCompany] = useState('شركة البنيان للتقنية')
  const [manualUrl, setManualUrl] = useState('https://community.example.org/post/crm-switch-1')
  const [manualTitle, setManualTitle] = useState('نبحث عن بديل لـ Salesforce لفريق مبيعات من 35 موظف')
  const [manualText, setManualText] = useState(
    'نحن في شركة البنيان للتقنية نعاني من ارتفاع أسعار Salesforce وبطء التقارير. نبحث عن بديل عملي لإدارة المبيعات هذا الربع ولدينا ميزانية جاهزة ونريد مقارنة أسعار وعرض سعر لـ 35 مستخدم.'
  )
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lastRun, setLastRun] = useState<DiscoveryRun | null>(null)

  const [inspectedRunId, setInspectedRunId] = useState<number | null>(null)
  const [inspectedSignals, setInspectedSignals] = useState<RunSignalInspection[]>([])
  const [signalFilter, setSignalFilter] = useState<string>('')

  const handleLaunch = async () => {
    if (!product) return
    setRunning(true)
    setError(null)
    try {
      const payload: Record<string, unknown> = {
        product_id: product.id,
        mode,
        max_pages: mode === 'benchmark_100' ? 100 : maxPages,
        max_cost_usd: maxCost,
        auto_enrich_approved: autoEnrich,
      }
      if (mode === 'live_apis') {
        if (sources.length === 0) throw new Error('اختر مصدراً واحداً على الأقل من قائمة الموصلات')
        payload.sources = sources
        payload.max_pages = Math.min(maxPages, 40)
        const boards = greenhouseBoards
          .split(/[,،]/)
          .map((s) => s.trim())
          .filter(Boolean)
        payload.connector_config = {
          ...(boards.length > 0 ? { greenhouse_boards: boards } : {}),
        }
      } else if (mode === 'crawl_urls') {
        const urls = urlsText
          .split('\n')
          .map((u) => u.trim())
          .filter(Boolean)
        if (urls.length === 0) throw new Error('أدخل رابطاً واحداً على الأقل للفحص عبر Crawl4AI')
        payload.urls = urls
      } else if (mode === 'manual_batch') {
        payload.manual_signals = [
          {
            source_type: 'manual',
            source_url: manualUrl.trim(),
            source_title: manualTitle.trim(),
            raw_text: manualText.trim(),
            company_hint: manualCompany.trim() || null,
            engagement_count: 18,
          },
        ]
      }
      const res = await api.runDiscovery(payload)
      setLastRun(res)
      onRunCompleted()
    } catch (err: any) {
      setError(err.message || 'فشل تشغيل وكيل البحث')
    } finally {
      setRunning(false)
    }
  }

  const handleInspectRun = async (runId: number, statusFilter = '') => {
    setInspectedRunId(runId)
    setSignalFilter(statusFilter)
    try {
      const data = await api.inspectRunSignals(runId, statusFilter || undefined)
      setInspectedSignals(data)
    } catch {
      setInspectedSignals([])
    }
  }

  return (
    <div className="space-y-6">
      {/* Architecture Status Strip */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">
            <Bot className="w-3.5 h-3.5" />
            Orchestrator: <strong>LangGraph</strong>
          </span>
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-cyan-500/10 text-cyan-300 border border-cyan-500/20">
            <Globe className="w-3.5 h-3.5" />
            Crawler:{' '}
            <strong>
              {capabilities?.crawlers?.crawl4ai_enabled ? 'Crawl4AI Active' : 'Safe HTTP + Open APIs (Crawl4AI Ready)'}
            </strong>
          </span>
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-violet-500/10 text-violet-300 border border-violet-500/20">
            <Sparkles className="w-3.5 h-3.5" />
            Extraction: <strong>{capabilities?.ai_extraction?.provider || 'local_nlp'}</strong>
          </span>
        </div>
        <span className="text-slate-400">
          الوكيل يرسل إشارات خام فقط — ولا يكتب مباشرة في قاعدة العملاء المؤهلين
        </span>
      </div>

      {/* Control Panel */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
          <h3 className="font-bold text-white flex items-center gap-2">
            <Play className="w-4 h-4 text-emerald-400" />
            تشغيل Autonomous Data Research Agent
          </h3>

          {/* Mode Tabs */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {[
              { id: 'benchmark_100', label: 'اختبار 100 إشارة', sub: 'قياس الدقة والـ FPR' },
              { id: 'live_apis', label: 'بحث متعدد المصادر', sub: `${connectors.length || 12} موصل مجاني` },
              { id: 'manual_batch', label: 'فحص نص / منشور', sub: 'تحليل فوري مباشر' },
              { id: 'crawl_urls', label: 'فحص روابط ويب', sub: 'Crawl4AI / HTTP' },
            ].map((m) => (
              <button
                key={m.id}
                onClick={() => setMode(m.id as any)}
                className={`text-right rounded-xl p-3 border transition ${
                  mode === m.id
                    ? 'border-emerald-500 bg-emerald-500/10 text-white'
                    : 'border-slate-800 bg-slate-950/50 text-slate-400 hover:border-slate-700'
                }`}
              >
                <div className="text-xs font-bold">{m.label}</div>
                <div className="text-[11px] opacity-75 mt-0.5">{m.sub}</div>
              </button>
            ))}
          </div>

          {/* Mode-Specific Inputs */}
          {mode === 'benchmark_100' && (
            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 text-xs text-slate-300 space-y-1.5">
              <div className="font-semibold text-emerald-300">حزمة اختبار الدقة المرجعية (100 إشارة ثنائية اللغة)</div>
              <p>
                تضم 45 إشارة شراء حقيقية (انتقال من منافس، طلب ترشيح، مقارنة أسعار، حاجة فعلية، وتجربة منافس،
                بما فيها شركات مكررة من مصادر مختلفة لاختبار Entity Resolution) مقابل 55 مصيدة خطأ
                (مقالات تعليمية، إعلانات شركات، باحثين عن عمل، ومنشورات قديمة).
              </p>
            </div>
          )}

          {mode === 'live_apis' && (
            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <div className="font-semibold text-slate-200">
                  اختر الموصلات المستقلة (Multi-Source Connectors — {sources.length} مختار):
                </div>
                <span className="text-[11px] text-slate-400">
                  المصادر الضعيفة (أدلة) مقيدة بسقف 52 تلقائياً
                </span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-56 overflow-y-auto pr-1">
                {connectors.map((c) => {
                  const isEnabled = c.enabled !== false && c.runtime_status !== 'DISABLED'
                  const checked = isEnabled && sources.includes(c.id)
                  return (
                    <label
                      key={c.id}
                      className={`flex items-start gap-2.5 p-2.5 rounded-xl border transition ${
                        !isEnabled
                          ? 'border-slate-800/60 bg-slate-950/40 text-slate-500 opacity-60 cursor-not-allowed'
                          : checked
                            ? 'border-emerald-500/50 bg-emerald-500/10 text-white cursor-pointer'
                            : 'border-slate-800 bg-slate-900/50 text-slate-400 hover:border-slate-700 cursor-pointer'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={!isEnabled}
                        onChange={(e) => {
                          if (!isEnabled) return
                          setSources((prev) =>
                            e.target.checked ? [...prev, c.id] : prev.filter((s) => s !== c.id),
                          )
                        }}
                        className="accent-emerald-500 mt-0.5"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="font-semibold text-xs truncate flex items-center gap-1.5">
                          <span className="truncate">{c.name_ar}</span>
                          {!isEnabled && (
                            <span className="shrink-0 text-[9px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                              DISABLED
                            </span>
                          )}
                          {isEnabled && c.runtime_status === 'AUTH_REQUIRED' && (
                            <span className="shrink-0 text-[9px] font-mono px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/30">
                              AUTH_REQUIRED
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] text-slate-400">
                          {c.strength_label_ar} · سقف: {c.single_signal_intent_cap}
                        </div>
                      </div>
                    </label>
                  )
                })}
              </div>

              {sources.includes('greenhouse') && (
                <div className="pt-2 border-t border-slate-800">
                  <label className="text-[11px] text-slate-400">
                    رموز لوحات شركات Greenhouse (مفصولة بفاصلة):
                  </label>
                  <input
                    value={greenhouseBoards}
                    onChange={(e) => setGreenhouseBoards(e.target.value)}
                    dir="ltr"
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-mono text-white"
                  />
                </div>
              )}
            </div>
          )}

          {mode === 'crawl_urls' && (
            <div className="space-y-1.5">
              <label className="text-xs text-slate-300 font-medium">
                أدخل روابط الصفحات العامة (رابط واحد في كل سطر — يلتزم بـ robots.txt):
              </label>
              <textarea
                rows={4}
                value={urlsText}
                onChange={(e) => setUrlsText(e.target.value)}
                placeholder="https://example.org/forum/thread-1&#10;https://example.org/reviews/crm"
                className="w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-xs font-mono text-slate-200 focus:outline-none focus:border-emerald-500"
                dir="ltr"
              />
            </div>
          )}

          {mode === 'manual_batch' && (
            <div className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="text-xs text-slate-400">اسم الشركة / الجهة (اختياري)</label>
                  <input
                    value={manualCompany}
                    onChange={(e) => setManualCompany(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                  />
                </div>
                <div>
                  <label className="text-xs text-slate-400">رابط المصدر (Evidence URL)</label>
                  <input
                    value={manualUrl}
                    onChange={(e) => setManualUrl(e.target.value)}
                    dir="ltr"
                    className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs font-mono text-white"
                  />
                </div>
              </div>
              <div>
                <label className="text-xs text-slate-400">عنوان المنشور / الإشارة</label>
                <input
                  value={manualTitle}
                  onChange={(e) => setManualTitle(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
                />
              </div>
              <div>
                <label className="text-xs text-slate-400">نص الإشارة الكامل (جرب نص شراء حقيقي أو مقال تعليمي أو إعلان لترى الفرق)</label>
                <textarea
                  rows={3}
                  value={manualText}
                  onChange={(e) => setManualText(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-xs text-white"
                />
              </div>
            </div>
          )}

          {/* Guardrails */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 border-t border-slate-800">
            <div>
              <label className="text-[11px] text-slate-400">حد الصفحات (Max Pages)</label>
              <input
                type="number"
                min={1}
                max={150}
                value={maxPages}
                onChange={(e) => setMaxPages(Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-mono text-white"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-400">سقف التكلفة (Max USD)</label>
              <input
                type="number"
                step="0.1"
                min={0.05}
                max={50}
                value={maxCost}
                onChange={(e) => setMaxCost(Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-mono text-white"
              />
            </div>
            <div className="flex items-end pb-1">
              <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoEnrich}
                  onChange={(e) => setAutoEnrich(e.target.checked)}
                  className="accent-emerald-500"
                />
                إثراء تلقائي للمعتمدين (80+) فقط
              </label>
            </div>
          </div>

          {error && (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">
              {error}
            </div>
          )}

          <button
            onClick={handleLaunch}
            disabled={running || !product}
            className="w-full rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 font-bold py-3 text-sm transition flex items-center justify-center gap-2"
          >
            <Bot className="w-4 h-4" />
            {running ? 'جاري تشغيل LangGraph Pipeline...' : 'بدء عملية الاكتشاف والتأهيل النشط'}
          </button>
        </div>

        {/* Last Run / Benchmark Report */}
        <div className="lg:col-span-5 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
          <h3 className="font-bold text-white flex items-center gap-2">
            <Terminal className="w-4 h-4 text-cyan-400" />
            تقرير التشغيل وتتبع LangGraph
          </h3>

          {!lastRun && runs.length === 0 ? (
            <div className="text-xs text-slate-500 py-10 text-center border border-dashed border-slate-800 rounded-xl">
              لم يتم تشغيل أي جولة اكتشاف بعد
            </div>
          ) : (
            (() => {
              const run = lastRun || runs[0]
              return (
                <div className="space-y-3">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-mono text-slate-300">
                      Run #{run.id} · {run.mode}
                    </span>
                    <span
                      className={`px-2 py-0.5 rounded-full font-semibold ${
                        run.status === 'completed'
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : 'bg-amber-500/15 text-amber-300'
                      }`}
                    >
                      {run.status === 'stopped_budget' ? 'توقف عند حد الميزانية' : 'مكتمل'}
                    </span>
                  </div>

                  <div className="grid grid-cols-3 gap-2 text-center">
                    <MiniStat label="إشارات خام" val={run.raw_signals_found} />
                    <MiniStat label="موثّقة" val={run.verified_signals} color="text-emerald-300" />
                    <MiniStat label="مرفوضة" val={run.rejected_signals} color="text-rose-300" />
                    <MiniStat label="عملاء جدد" val={run.qualified_leads_created} color="text-cyan-300" />
                    <MiniStat label="دمج مكرر" val={run.deduplicated_merges} color="text-violet-300" />
                    <MiniStat label="تم إثراؤهم" val={run.enriched_leads} color="text-amber-300" />
                  </div>

                  {run.benchmark_metrics && (
                    <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3 space-y-2">
                      <div className="text-xs font-bold text-emerald-300">
                        نتائج دقة اختبار الـ 100 إشارة
                      </div>
                      <div className="grid grid-cols-2 gap-2 text-xs font-mono">
                        <div>Precision: <strong className="text-white">{(run.benchmark_metrics.precision * 100).toFixed(1)}%</strong></div>
                        <div>Recall: <strong className="text-white">{(run.benchmark_metrics.recall * 100).toFixed(1)}%</strong></div>
                        <div>F1 Score: <strong className="text-white">{(run.benchmark_metrics.f1_score * 100).toFixed(1)}%</strong></div>
                        <div>FPR: <strong className="text-rose-300">{(run.benchmark_metrics.false_positive_rate * 100).toFixed(1)}%</strong></div>
                      </div>
                      <div className="text-[11px] text-slate-400 font-mono">
                        TP={run.benchmark_metrics.true_positives} · FP={run.benchmark_metrics.false_positives} · TN={run.benchmark_metrics.true_negatives} · FN={run.benchmark_metrics.false_negatives} · وفر الإثراء: {run.benchmark_metrics.enrichment_resources_saved_pct}%
                      </div>
                    </div>
                  )}

                  {/* Real Per-Connector Live Statuses & Errors (never fabricate success!) */}
                  {(() => {
                    const collectNode = run.agent_trace.find((t) => t.node === 'collect_candidates')
                    const statuses = (collectNode?.meta?.connector_statuses as Array<any> | undefined) || []
                    if (statuses.length === 0) return null
                    return (
                      <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-1.5">
                        <div className="text-[11px] font-bold text-slate-300">
                          حالة الموصلات الحية في هذه الجولة:
                        </div>
                        {statuses.map((st) => (
                          <div
                            key={st.source_id}
                            className="text-[11px] flex flex-col gap-0.5 border-b border-slate-800/60 pb-1.5 last:border-0 last:pb-0"
                          >
                            <div className="flex items-center justify-between font-mono">
                              <span className="text-slate-200">{st.source_id}</span>
                              <span
                                className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
                                  st.status === 'LIVE_VERIFIED'
                                    ? 'bg-emerald-500/15 text-emerald-300'
                                    : st.status === 'AUTH_REQUIRED' || st.status === 'RATE_LIMITED'
                                      ? 'bg-amber-500/15 text-amber-300'
                                      : 'bg-rose-500/15 text-rose-300'
                                }`}
                              >
                                {st.status} {st.http_status ? `(${st.http_status})` : ''} · {st.fetched_count ?? 0}
                              </span>
                            </div>
                            {st.error && (
                              <div className="text-[10px] text-amber-300/90 break-words">
                                {st.error}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )
                  })()}

                  {/* Trace */}
                  <div className="space-y-1.5 max-h-44 overflow-y-auto pr-1">
                    {run.agent_trace.map((t, i) => (
                      <div
                        key={i}
                        className="rounded-lg bg-slate-950/70 border border-slate-800/80 px-3 py-2 text-[11px]"
                      >
                        <span className="font-mono text-cyan-400">[{t.node}]</span>{' '}
                        <span className="text-slate-300">{t.message}</span>
                      </div>
                    ))}
                  </div>

                  <button
                    onClick={() => handleInspectRun(run.id)}
                    className="w-full rounded-xl border border-slate-700 hover:border-cyan-500 text-xs text-cyan-300 py-2 font-semibold transition flex items-center justify-center gap-1.5"
                  >
                    <FileSearch className="w-3.5 h-3.5" />
                    استعراض الإشارات الموثّقة والمرفوضة لهذه الجولة
                  </button>
                </div>
              )
            })()
          )}
        </div>
      </div>

      {/* Signal Audit Table (Shows why ads/tutorials/stale posts were rejected!) */}
      {inspectedRunId !== null && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="font-bold text-white text-sm">
              سجل تدقيق إشارات الجولة #{inspectedRunId} ({inspectedSignals.length} إشارة)
            </h4>
            <div className="flex gap-2 text-xs">
              {[
                { val: '', label: 'الكل' },
                { val: 'verified', label: 'موثّقة' },
                { val: 'rejected', label: 'مرفوضة (إعلان/تعليمي)' },
                { val: 'revisit', label: 'مؤجلة (قديمة/مراجعة)' },
              ].map((f) => (
                <button
                  key={f.val}
                  onClick={() => handleInspectRun(inspectedRunId, f.val)}
                  className={`px-3 py-1 rounded-lg border ${
                    signalFilter === f.val
                      ? 'border-cyan-500 bg-cyan-500/15 text-cyan-300'
                      : 'border-slate-700 text-slate-400'
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>

          <div className="overflow-x-auto max-h-96 overflow-y-auto">
            <table className="w-full text-xs text-right">
              <thead className="text-slate-400 border-b border-slate-800 sticky top-0 bg-slate-900">
                <tr>
                  <th className="py-2 px-2">الحالة</th>
                  <th className="py-2 px-2">الكيان / المصدر</th>
                  <th className="py-2 px-2">التصنيف</th>
                  <th className="py-2 px-2">الاقتباس الدليلي / سبب الرفض</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {inspectedSignals.map((s) => (
                  <tr key={s.raw_signal_id} className="hover:bg-slate-800/30">
                    <td className="py-2.5 px-2 whitespace-nowrap">
                      {s.verification_status === 'verified' ? (
                        <span className="inline-flex items-center gap-1 text-emerald-300">
                          <CheckCircle2 className="w-3.5 h-3.5" /> موثّقة
                        </span>
                      ) : s.verification_status === 'revisit' ? (
                        <span className="inline-flex items-center gap-1 text-amber-300">
                          <ShieldAlert className="w-3.5 h-3.5" /> مراجعة
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-rose-400">
                          <XCircle className="w-3.5 h-3.5" /> مرفوضة
                        </span>
                      )}
                    </td>
                    <td className="py-2.5 px-2">
                      <div className="font-semibold text-slate-200">{s.entity_name || '—'}</div>
                      <div className="text-[11px] text-slate-500 font-mono">{s.source_type}</div>
                    </td>
                    <td className="py-2.5 px-2 font-mono text-slate-300">
                      <div>{s.content_category}</div>
                      <div className="text-[11px] text-cyan-400">{s.intent_type}</div>
                    </td>
                    <td className="py-2.5 px-2 max-w-md">
                      {s.rejection_reason ? (
                        <div className="text-rose-300">{s.rejection_reason}</div>
                      ) : (
                        <div className="text-slate-300 line-clamp-2">“{s.evidence_quote}”</div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

function MiniStat({ label, val, color = 'text-white' }: { label: string; val: number; color?: string }) {
  return (
    <div className="rounded-xl bg-slate-950/60 border border-slate-800 p-2">
      <div className={`text-lg font-bold font-mono ${color}`}>{val}</div>
      <div className="text-[11px] text-slate-400">{label}</div>
    </div>
  )
}
