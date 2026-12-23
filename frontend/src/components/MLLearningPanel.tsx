import { useState } from 'react'
import {
  AlertTriangle,
  BrainCircuit,
  CheckCircle2,
  Database,
  Download,
  FlaskConical,
  Sparkles,
  Upload,
} from 'lucide-react'
import { api } from '../api/client'
import type { AnalyticsSummary, CustomerOutcomeRow, ModelRun, UCISandboxResult } from '../types'

interface Props {
  productId?: number
  models: ModelRun[]
  analytics: AnalyticsSummary | null
  outcomesDataset: CustomerOutcomeRow[]
  onTrained: () => void
}

export function MLLearningPanel({
  productId,
  models,
  analytics,
  outcomesDataset,
  onTrained,
}: Props) {
  const [training, setTraining] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)

  // Isolated UCI Online Shoppers Sandbox state
  const [uciRunning, setUciRunning] = useState(false)
  const [uciError, setUciError] = useState<string | null>(null)
  const [uciResult, setUciResult] = useState<UCISandboxResult | null>(null)

  const handleTrain = async () => {
    setTraining(true)
    setError(null)
    setSuccess(null)
    try {
      const model = await api.trainModel(productId)
      setSuccess(
        `تم تدريب وتفعيل النموذج ${model.model_version} (${model.algorithm}) على ${model.sample_count} حالة وتحديث احتمالات الشراء!`,
      )
      onTrained()
    } catch (err: any) {
      setError(err.message || 'تعذر تدريب النموذج')
    } finally {
      setTraining(false)
    }
  }

  const handleUciFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setUciRunning(true)
    setUciError(null)
    try {
      const text = await file.text()
      const res = await api.runUciSandbox(text)
      setUciResult(res)
    } catch (err: any) {
      setUciError(err.message || 'تعذر معالجة ملف UCI CSV')
    } finally {
      setUciRunning(false)
      e.target.value = ''
    }
  }

  const activeModel = models.find((m) => m.is_active)

  return (
    <div className="space-y-6">
      {/* Main B2B ML Trainer Banner */}
      <div className="rounded-2xl border border-violet-500/30 bg-gradient-to-l from-violet-500/10 via-slate-900 to-slate-900 p-5 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
        <div className="space-y-1">
          <h3 className="text-lg font-bold text-white flex items-center gap-2">
            <BrainCircuit className="w-5 h-5 text-violet-400" />
            الانتقال من الأوزان اليدوية إلى Machine Learning (XGBoost / LightGBM / Calibrated ML)
          </h3>
          <p className="text-xs text-slate-300 max-w-2xl">
            يتم تدريب نموذج توقع الشراء الفعلي حصرياً على <strong>قاعدة بيانات نتائج العملاء الخاصة بك</strong>{' '}
            (التحويلات الفعلية في سوقك المستهدف)، ولا تُنقل دقة نماذج التجارة الإلكترونية العامة إلى
            سوق B2B.
          </p>
        </div>
        <button
          onClick={handleTrain}
          disabled={training}
          className="shrink-0 rounded-xl bg-violet-500 hover:bg-violet-400 disabled:opacity-50 text-white font-bold px-5 py-3 text-xs transition flex items-center gap-2"
        >
          <Sparkles className="w-4 h-4" />
          {training ? 'جاري التدريب والمعايرة...' : 'تدريب وتفعيل نموذج توقع الشراء الآن'}
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs text-amber-200">
          {error}
        </div>
      )}
      {success && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-4 text-xs text-emerald-200">
          {success}
        </div>
      )}

      {/* Feature Importances & Registry */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-6 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 space-y-3">
          <h4 className="font-bold text-white text-sm">
            أهمية العوامل المتعلّمة من البيانات (Learned Feature Importances)
          </h4>
          {!activeModel ? (
            <div className="text-xs text-slate-400 py-8 text-center border border-dashed border-slate-800 rounded-xl">
              النظام يعمل حالياً بالأوزان المبدئية (heuristic_v1). سجّل نتائج مبيعات (على الأقل 8
              عملاء: إيجابية وسلبية) ثم اضغط زر التدريب لمقارنة الأوزان المتعلّمة.
            </div>
          ) : (
            <div className="space-y-2.5">
              {Object.entries(activeModel.feature_importances)
                .sort((a, b) => b[1] - a[1])
                .map(([feat, imp]) => (
                  <div key={feat} className="grid grid-cols-12 items-center gap-2 text-xs">
                    <span className="col-span-5 font-mono text-slate-300">{feat}</span>
                    <div className="col-span-5 h-2 rounded-full bg-slate-800 overflow-hidden">
                      <div
                        className="h-full bg-violet-400 rounded-full"
                        style={{ width: `${Math.max(3, Math.round(imp * 100))}%` }}
                      />
                    </div>
                    <span className="col-span-2 text-left font-mono text-violet-300">
                      {(imp * 100).toFixed(1)}%
                    </span>
                  </div>
                ))}
            </div>
          )}
        </div>

        <div className="lg:col-span-6 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h4 className="font-bold text-white text-sm">سجل إصدارات النماذج (Model Registry)</h4>
            <span className="text-[11px] font-mono text-slate-400">
              Active: {analytics?.active_model_version || 'heuristic_v1'}
            </span>
          </div>

          {models.length === 0 ? (
            <div className="text-xs text-slate-500 py-8 text-center border border-dashed border-slate-800 rounded-xl">
              لا توجد إصدارات نماذج مدربة بعد
            </div>
          ) : (
            <div className="space-y-2.5">
              {models.map((m) => (
                <div
                  key={m.id}
                  className={`rounded-xl border p-3.5 text-xs space-y-1.5 ${
                    m.is_active
                      ? 'border-emerald-500/40 bg-emerald-500/5'
                      : 'border-slate-800 bg-slate-950/50'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-bold text-white flex items-center gap-1.5">
                      {m.model_version}
                      {m.is_active && <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />}
                    </span>
                    <span className="font-mono text-slate-400">{m.algorithm}</span>
                  </div>
                  <div className="flex flex-wrap gap-3 font-mono text-[11px] text-slate-300">
                    <span>Samples: {m.sample_count} ({m.positive_count}+)</span>
                    <span>P@5: {(m.precision_at_5 * 100).toFixed(0)}%</span>
                    <span>P@10: {(m.precision_at_10 * 100).toFixed(0)}%</span>
                    <span>Brier: {m.brier_score.toFixed(3)}</span>
                    {m.roc_auc !== null && <span>AUC: {m.roc_auc.toFixed(3)}</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Proprietary Customer Outcomes Training Dataset */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h4 className="font-bold text-white text-sm flex items-center gap-2">
              <Database className="w-4 h-4 text-emerald-400" />
              قاعدة بيانات نتائج العملاء الفعلية (Proprietary Customer Outcomes Dataset)
            </h4>
            <p className="text-[11px] text-slate-400 mt-0.5">
              الأصل الأهم لمشروعك: توثيق دقيق للتحويلات الفعلية (
              <code className="font-mono text-cyan-300">
                Contacted → Responded → Demo → Purchased
              </code>
              ) لتدريب نماذجك لاحقاً
            </p>
          </div>
          <button
            type="button"
            onClick={async () => {
              setError(null)
              try {
                await api.downloadOutcomesCsv(productId)
              } catch (err: any) {
                setError(err.message || 'تعذر تصدير ملف CSV')
              }
            }}
            className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-300 px-3.5 py-2 text-xs font-semibold inline-flex items-center gap-1.5 transition"
          >
            <Download className="w-3.5 h-3.5" />
            تصدير CSV للتدريب ({outcomesDataset.length})
          </button>
        </div>

        {outcomesDataset.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-500">
            لا توجد سجلات عملاء بعد — شغّل جولة اكتشاف ثم سجّل نتائج التواصل والمبيعات من جدول العملاء.
          </div>
        ) : (
          <div className="overflow-x-auto max-h-80 overflow-y-auto">
            <table className="w-full text-[11px] text-right">
              <thead className="bg-slate-950/80 text-slate-400 border-b border-slate-800 sticky top-0">
                <tr>
                  <th className="py-2.5 px-3">Lead ID</th>
                  <th className="py-2.5 px-3">Source</th>
                  <th className="py-2.5 px-3">Intent Signal</th>
                  <th className="py-2.5 px-2 text-center">Intent</th>
                  <th className="py-2.5 px-2 text-center">Fit</th>
                  <th className="py-2.5 px-2 text-center">Contacted</th>
                  <th className="py-2.5 px-2 text-center">Responded</th>
                  <th className="py-2.5 px-2 text-center">Demo</th>
                  <th className="py-2.5 px-2 text-center">Purchased</th>
                  <th className="py-2.5 px-3">Purchase Date</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono">
                {outcomesDataset.slice(0, 30).map((row) => (
                  <tr key={row.lead_id} className="hover:bg-slate-800/30">
                    <td className="py-2 px-3 text-slate-300">#{row.lead_id}</td>
                    <td className="py-2 px-3 text-cyan-300">{row.source}</td>
                    <td className="py-2 px-3 font-sans text-slate-200 max-w-xs truncate">
                      {row.entity} — {row.intent_signal}
                    </td>
                    <td className="py-2 px-2 text-center text-emerald-300">{row.intent_score}</td>
                    <td className="py-2 px-2 text-center text-cyan-300">{row.fit_score}</td>
                    <td className="py-2 px-2 text-center"><YesNo v={row.contacted} /></td>
                    <td className="py-2 px-2 text-center"><YesNo v={row.responded} /></td>
                    <td className="py-2 px-2 text-center"><YesNo v={row.demo_requested} /></td>
                    <td className="py-2 px-2 text-center"><YesNo v={row.purchased} highlight /></td>
                    <td className="py-2 px-3 text-slate-400">{row.purchase_date || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Isolated UCI Online Shoppers Intention Sandbox */}
      <div className="rounded-2xl border border-amber-500/30 bg-slate-900/60 p-5 space-y-4">
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3">
          <div>
            <h4 className="font-bold text-white text-sm flex items-center gap-2">
              <FlaskConical className="w-4 h-4 text-amber-400" />
              مختبر UCI Online Shoppers المعزول (E-Commerce ML Sandbox)
            </h4>
            <p className="text-xs text-slate-300 mt-1 max-w-2xl">
              ارفعي ملف <code className="font-mono text-amber-300">online_shoppers_intention.csv</code>{' '}
              (12,330 جلسة حقيقية من UCI) لاختبار خط التدريب والمعايرة (<code className="font-mono">Brier Score / ROC-AUC</code>).
            </p>
          </div>

          <label className="shrink-0 cursor-pointer rounded-xl border border-amber-500/40 bg-amber-500/10 hover:bg-amber-500/20 text-amber-200 px-4 py-2.5 text-xs font-bold inline-flex items-center gap-2 transition">
            <Upload className="w-4 h-4" />
            {uciRunning ? 'جاري اختبار ملف UCI...' : 'رفع ملف UCI CSV واختبار المعايرة'}
            <input
              type="file"
              accept=".csv,text/csv"
              onChange={handleUciFileUpload}
              disabled={uciRunning}
              className="hidden"
            />
          </label>
        </div>

        <div className="rounded-xl border border-amber-500/20 bg-amber-500/5 px-3.5 py-2.5 text-[11px] text-amber-200 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0 text-amber-400" />
          <strong>ضابط علمي:</strong> نتائج هذا المختبر معزولة تماماً لتجربة خوارزميات التوقع على
          جلسات التجارة الإلكترونية، ولا تُفعَّل أبداً لتوقع شراء شركات B2B SaaS.
        </div>

        {uciError && (
          <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">
            {uciError}
          </div>
        )}

        {uciResult && (
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 pt-1">
            <SandboxStat label="الجلسات المحللة" val={String(uciResult.total_sessions)} />
            <SandboxStat label="نسبة الشراء" val={`${uciResult.positive_rate_pct}%`} />
            <SandboxStat label="ROC-AUC" val={uciResult.roc_auc?.toFixed(3) ?? '—'} accent="text-emerald-300" />
            <SandboxStat label="Brier Score" val={uciResult.brier_score.toFixed(4)} accent="text-cyan-300" />
            <SandboxStat
              label="Precision@20"
              val={uciResult.precision_at_20 !== null ? `${Math.round(uciResult.precision_at_20 * 100)}%` : '—'}
              accent="text-violet-300"
            />
          </div>
        )}
      </div>
    </div>
  )
}

function YesNo({ v, highlight }: { v: 'Yes' | 'No'; highlight?: boolean }) {
  if (v === 'Yes') {
    return (
      <span
        className={`px-1.5 py-0.5 rounded font-bold ${
          highlight ? 'bg-emerald-500/25 text-emerald-300' : 'bg-cyan-500/15 text-cyan-300'
        }`}
      >
        Yes
      </span>
    )
  }
  return <span className="text-slate-600">No</span>
}

function SandboxStat({ label, val, accent = 'text-white' }: { label: string; val: string; accent?: string }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
      <div className="text-[11px] text-slate-400">{label}</div>
      <div className={`text-lg font-bold font-mono mt-0.5 ${accent}`}>{val}</div>
    </div>
  )
}
