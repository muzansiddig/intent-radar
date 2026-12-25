import { useCallback, useEffect, useRef, useState } from 'react'
import {
  BarChart3,
  FileSpreadsheet,
  Radar,
  RefreshCw,
  Search,
  Target,
  Users,
} from 'lucide-react'
import { api, ApiError, getStoredApiKey, setStoredApiKey } from './api/client'
import { PerformancePanel } from './components/PerformancePanel'
import { ProductProfiles } from './components/ProductProfiles'
import { ResultsReviewPanel } from './components/ResultsReviewPanel'
import { SearchWorkerPanel } from './components/SearchWorkerPanel'
import { WeeklyReportPanel } from './components/WeeklyReportPanel'
import type {
  ProductProfile,
  QualifiedLead,
  SourceConnectorMeta,
  SourceQualityResponse,
} from './types'

// Focused 5-tab single-user journey (ML tab & UCI sandbox intentionally hidden)
type Tab = 'products' | 'search' | 'results' | 'report' | 'performance'

export default function App() {
  const [tab, setTab] = useState<Tab>('products')
  const [products, setProducts] = useState<ProductProfile[]>([])
  const [activeProductId, setActiveProductId] = useState<number | null>(null)
  const [leads, setLeads] = useState<QualifiedLead[]>([])
  const [needsReview, setNeedsReview] = useState<any[]>([])
  const [connectors, setConnectors] = useState<SourceConnectorMeta[]>([])
  const [sourceQuality, setSourceQuality] = useState<SourceQualityResponse | null>(null)
  const [workerStatus, setWorkerStatus] = useState<{ worker: any; daily_budget: any } | null>(null)
  const [jobs, setJobs] = useState<any[]>([])
  const [queries, setQueries] = useState<any[]>([])
  const [suggestedDomains, setSuggestedDomains] = useState<any[]>([])
  const [weeklyReport, setWeeklyReport] = useState<any | null>(null)
  const [loading, setLoading] = useState(true)
  const [backendError, setBackendError] = useState<string | null>(null)
  const [authRequired, setAuthRequired] = useState(false)
  const [apiKeyInput, setApiKeyInput] = useState(() => getStoredApiKey())
  const activeProductRef = useRef<number | null>(null)
  const didBootstrapRef = useRef(false)

  const refreshData = useCallback(async (productIdOverride?: number | null) => {
    try {
      setBackendError(null)
      setAuthRequired(false)
      const [prods, conns, wStatus] = await Promise.all([
        api.listProducts(),
        api.listConnectors(),
        api.getWorkerStatus(),
      ])
      setProducts(prods)
      setConnectors(conns)
      setWorkerStatus(wStatus)

      const pid =
        productIdOverride !== undefined
          ? productIdOverride
          : activeProductRef.current ?? (prods[0]?.id ?? null)
      activeProductRef.current = pid
      setActiveProductId(pid)

      if (pid === null) {
        setLeads([])
        setNeedsReview([])
        setSourceQuality(null)
        setJobs([])
        setQueries([])
        setSuggestedDomains([])
        setWeeklyReport(null)
        setTab('products')
        return
      }

      const [leadList, reviewList, srcQual, jobList, queryList, domList, reportData] =
        await Promise.all([
          api.listLeads({ product_id: pid }),
          api.listNeedsReview(pid),
          api.getSourceQuality(pid),
          api.listJobs(pid),
          api.listQueries(pid),
          api.listSuggestedDomains(pid),
          api.getWeeklyReport(pid, 7),
        ])
      setLeads(leadList)
      setNeedsReview(reviewList)
      setSourceQuality(srcQual)
      setJobs(jobList)
      setQueries(queryList)
      setSuggestedDomains(domList)
      setWeeklyReport(reportData)
    } catch (err: any) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthRequired(true)
        setBackendError('الخادم يتطلب مفتاح مصادقة API (X-API-Key) للوصول.')
      } else {
        setBackendError(err.message || 'تعذر الاتصال بخادم FastAPI الخلفي')
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (didBootstrapRef.current) return
    didBootstrapRef.current = true
    refreshData()
  }, [refreshData])

  const handleProductSwitch = (pid: number) => {
    setActiveProductId(pid)
    refreshData(pid)
  }

  const activeProduct = products.find((p) => p.id === activeProductId) || null

  const navItems: Array<{ id: Tab; label: string; icon: React.ReactNode; badge?: number }> = [
    { id: 'products', label: 'المنتج', icon: <Target className="w-4 h-4" />, badge: products.length },
    { id: 'search', label: 'البحث', icon: <Search className="w-4 h-4" />, badge: jobs.length },
    {
      id: 'results',
      label: 'النتائج',
      icon: <Users className="w-4 h-4" />,
      badge: leads.length + needsReview.length,
    },
    { id: 'report', label: 'التقرير', icon: <FileSpreadsheet className="w-4 h-4" /> },
    { id: 'performance', label: 'الأداء', icon: <BarChart3 className="w-4 h-4" /> },
  ]

  return (
    <div className="min-h-screen text-slate-100">
      <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-[#070B14]/85 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-3 sm:px-6 py-2.5 sm:min-h-16 flex flex-wrap items-center justify-between gap-2 sm:gap-4">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 sm:w-9 sm:h-9 shrink-0 rounded-xl bg-gradient-to-br from-emerald-400 to-cyan-500 flex items-center justify-center text-slate-950 shadow-lg shadow-emerald-500/20">
              <Radar className="w-4 h-4 sm:w-5 sm:h-5" />
            </div>
            <div className="min-w-0">
              <h1 className="text-sm sm:text-base font-extrabold tracking-tight text-white truncate">
                IntentRadar
              </h1>
              <p className="text-[11px] text-slate-400 hidden sm:block">
                اكتشاف من يحتاج منتجك حالياً بدليل حقيقي (عربي وإنجليزي)
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 min-w-0 max-w-full">
            {products.length > 0 && (
              <select
                value={activeProductId ?? ''}
                onChange={(e) => handleProductSwitch(Number(e.target.value))}
                dir="auto"
                className="rounded-xl border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 max-w-[165px] sm:max-w-[240px] truncate"
              >
                {products.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            )}
            <button
              onClick={() => refreshData(activeProductId)}
              title="تحديث البيانات"
              aria-label="تحديث البيانات"
              className="shrink-0 p-2 rounded-xl border border-slate-800 bg-slate-900 hover:border-slate-700 text-slate-300 transition"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>

        {/* 5-Tab Single-User Navigation */}
        <div className="max-w-7xl mx-auto px-3 sm:px-6 flex items-center gap-1 overflow-x-auto pb-0">
          {navItems.map((item) => (
            <button
              key={item.id}
              onClick={() => setTab(item.id)}
              className={`flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 whitespace-nowrap transition ${
                tab === item.id
                  ? 'border-emerald-400 text-emerald-300'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              {item.icon}
              {item.label}
              {item.badge !== undefined && item.badge > 0 && (
                <span className="font-mono text-[10px] px-1.5 py-0.2 rounded-full bg-slate-800 text-slate-300">
                  {item.badge}
                </span>
              )}
            </button>
          ))}
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-6">
        {backendError && (
          <div className="mb-5 rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-xs text-rose-200 space-y-2.5">
            <div>تنبيه اتصال: {backendError}</div>
            {authRequired && (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <input
                  type="password"
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                  placeholder="أدخل مفتاح API_AUTH_KEY..."
                  dir="ltr"
                  className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-mono text-white w-64"
                />
                <button
                  onClick={() => {
                    setStoredApiKey(apiKeyInput)
                    refreshData(activeProductId)
                  }}
                  className="rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold px-3.5 py-1.5 text-xs"
                >
                  حفظ المفتاح وإعادة الاتصال
                </button>
              </div>
            )}
          </div>
        )}

        {loading && products.length === 0 && !backendError && (
          <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center text-xs text-slate-400">
            جاري تحميل البيانات...
          </div>
        )}

        {tab === 'products' && (
          <ProductProfiles
            products={products}
            activeProductId={activeProductId}
            onSelect={handleProductSwitch}
            onCreated={(p) => {
              handleProductSwitch(p.id)
              setTab('search')
            }}
          />
        )}

        {tab === 'search' && (
          <SearchWorkerPanel
            product={activeProduct}
            connectors={connectors}
            workerStatus={workerStatus}
            jobs={jobs}
            suggestedDomains={suggestedDomains}
            onRefresh={() => refreshData(activeProductId)}
          />
        )}

        {tab === 'results' && (
          <ResultsReviewPanel
            leads={leads}
            needsReview={needsReview}
            onUpdated={() => refreshData(activeProductId)}
          />
        )}

        {tab === 'report' && (
          <WeeklyReportPanel productId={activeProductId ?? undefined} report={weeklyReport} />
        )}

        {tab === 'performance' && (
          <PerformancePanel
            connectors={connectors}
            sourceQuality={sourceQuality}
            queries={queries}
          />
        )}
      </main>
    </div>
  )
}
