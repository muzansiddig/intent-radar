import { useCallback, useEffect, useRef, useState } from 'react'
import {
  BarChart3,
  Bot,
  BrainCircuit,
  Layers,
  Radar,
  RefreshCw,
  Target,
  Users,
} from 'lucide-react'
import { api, ApiError, getStoredApiKey, setStoredApiKey } from './api/client'
import { DiscoveryStudio } from './components/DiscoveryStudio'
import { MLLearningPanel } from './components/MLLearningPanel'
import { OverviewDashboard } from './components/OverviewDashboard'
import { ProductProfiles } from './components/ProductProfiles'
import { QualifiedLeadsTable } from './components/QualifiedLeadsTable'
import { SourcesQualityPanel } from './components/SourcesQualityPanel'
import type {
  AnalyticsSummary,
  CustomerOutcomeRow,
  DiscoveryRun,
  ModelRun,
  ProductProfile,
  QualifiedLead,
  SourceConnectorMeta,
  SourceQualityResponse,
} from './types'

type Tab = 'overview' | 'discovery' | 'sources' | 'leads' | 'products' | 'ml'

export default function App() {
  const [tab, setTab] = useState<Tab>('overview')
  const [products, setProducts] = useState<ProductProfile[]>([])
  const [activeProductId, setActiveProductId] = useState<number | null>(null)
  const [analytics, setAnalytics] = useState<AnalyticsSummary | null>(null)
  const [runs, setRuns] = useState<DiscoveryRun[]>([])
  const [leads, setLeads] = useState<QualifiedLead[]>([])
  const [models, setModels] = useState<ModelRun[]>([])
  const [connectors, setConnectors] = useState<SourceConnectorMeta[]>([])
  const [sourceQuality, setSourceQuality] = useState<SourceQualityResponse | null>(null)
  const [outcomesDataset, setOutcomesDataset] = useState<CustomerOutcomeRow[]>([])
  const [capabilities, setCapabilities] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [runningBenchmark, setRunningBenchmark] = useState(false)
  const [backendError, setBackendError] = useState<string | null>(null)
  const [authRequired, setAuthRequired] = useState(false)
  const [apiKeyInput, setApiKeyInput] = useState(() => getStoredApiKey())
  const activeProductRef = useRef<number | null>(null)
  const didBootstrapRef = useRef(false)

  const refreshData = useCallback(async (productIdOverride?: number | null) => {
    try {
      setBackendError(null)
      setAuthRequired(false)
      const [prods, caps, mdls, conns] = await Promise.all([
        api.listProducts(),
        api.getCapabilities(),
        api.listModels(),
        api.listConnectors(),
      ])
      setProducts(prods)
      setCapabilities(caps)
      setModels(mdls)
      setConnectors(conns)

      const pid =
        productIdOverride !== undefined
          ? productIdOverride
          : activeProductRef.current ?? (prods[0]?.id ?? null)
      activeProductRef.current = pid
      setActiveProductId(pid)

      const [sum, runList, leadList, srcQual, outcomes] = await Promise.all([
        api.getAnalytics(pid ?? undefined),
        api.listRuns(pid ?? undefined),
        api.listLeads({ product_id: pid ?? undefined }),
        api.getSourceQuality(pid ?? undefined),
        api.getOutcomesDataset(pid ?? undefined),
      ])
      setAnalytics(sum)
      setRuns(runList)
      setLeads(leadList)
      setSourceQuality(srcQual)
      setOutcomesDataset(outcomes)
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

  const handleQuickBenchmark = async () => {
    if (!activeProductId) return
    setRunningBenchmark(true)
    try {
      await api.runDiscovery({
        product_id: activeProductId,
        mode: 'benchmark_100',
        max_pages: 100,
        max_cost_usd: 2.0,
        auto_enrich_approved: true,
      })
      await refreshData(activeProductId)
      setTab('leads')
    } finally {
      setRunningBenchmark(false)
    }
  }

  const activeProduct = products.find((p) => p.id === activeProductId) || null

  const navItems: Array<{ id: Tab; label: string; icon: React.ReactNode; badge?: number }> = [
    { id: 'overview', label: 'لوحة القيادة', icon: <BarChart3 className="w-4 h-4" /> },
    { id: 'discovery', label: 'وكيل البحث والاختبار', icon: <Bot className="w-4 h-4" />, badge: runs.length },
    { id: 'sources', label: 'المصادر وجودتها', icon: <Layers className="w-4 h-4" />, badge: connectors.length },
    { id: 'leads', label: 'العملاء المؤهلون', icon: <Users className="w-4 h-4" />, badge: leads.length },
    { id: 'products', label: 'المنتجات والـ ICP', icon: <Target className="w-4 h-4" />, badge: products.length },
    { id: 'ml', label: 'التعلم الآلي والنتائج', icon: <BrainCircuit className="w-4 h-4" /> },
  ]

  return (
    <div className="min-h-screen text-slate-100">
      {/* Header (Responsive across 390px mobile, 648px tablet, and 1280px desktop) */}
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
                نظام الذكاء الاصطناعي لاكتشاف نية الشراء والتأهيل النشط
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

        {/* Navigation Tabs */}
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

      {/* Main Content */}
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
                  placeholder="أدخلي مفتاح API_AUTH_KEY..."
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

        {tab === 'overview' && (
          <OverviewDashboard
            analytics={analytics}
            onQuickBenchmark={handleQuickBenchmark}
            runningBenchmark={runningBenchmark}
          />
        )}

        {tab === 'discovery' && (
          <DiscoveryStudio
            product={activeProduct}
            runs={runs}
            connectors={connectors}
            capabilities={capabilities}
            onRunCompleted={() => refreshData(activeProductId)}
          />
        )}

        {tab === 'sources' && (
          <SourcesQualityPanel connectors={connectors} sourceQuality={sourceQuality} />
        )}

        {tab === 'leads' && (
          <QualifiedLeadsTable
            leads={leads}
            productId={activeProductId ?? undefined}
            onUpdated={() => refreshData(activeProductId)}
          />
        )}

        {tab === 'products' && (
          <ProductProfiles
            products={products}
            activeProductId={activeProductId}
            onSelect={handleProductSwitch}
            onCreated={(p) => handleProductSwitch(p.id)}
          />
        )}

        {tab === 'ml' && (
          <MLLearningPanel
            productId={activeProductId ?? undefined}
            models={models}
            analytics={analytics}
            outcomesDataset={outcomesDataset}
            onTrained={() => refreshData(activeProductId)}
          />
        )}
      </main>
    </div>
  )
}
