import { BarChart3, PauseCircle } from 'lucide-react'
import { SourcesQualityPanel } from './SourcesQualityPanel'
import type { SourceConnectorMeta, SourceQualityResponse } from '../types'

interface Props {
  connectors: SourceConnectorMeta[]
  sourceQuality: SourceQualityResponse | null
  queries: any[]
}

export function PerformancePanel({ connectors, sourceQuality, queries }: Props) {
  return (
    <div className="space-y-6">
      {/* Query Learning (Thompson Sampling Beta Table) */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <BarChart3 className="w-4 h-4 text-emerald-400" />
            أداء الاستعلامات وتعلم Thompson Sampling ({queries.length} استعلام)
          </h3>
          <span className="text-[11px] text-slate-400">
            توزيع Beta(1+صحيح, 1+خاطئ) يتحدث من تقييمك فقط — ويتوقف تلقائياً بعد 30 صفحة دون مقبول
          </span>
        </div>

        {queries.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-500">
            لا توجد استعلامات مولّدة بعد — أضف منتجك أولاً ليولّد النظام استعلاماته تلقائياً.
          </div>
        ) : (
          <div className="overflow-x-auto max-h-96 overflow-y-auto">
            <table className="w-full text-xs text-right">
              <thead className="bg-slate-950/70 text-slate-400 border-b border-slate-800 sticky top-0">
                <tr>
                  <th className="py-2.5 px-3">الاستعلام</th>
                  <th className="py-2.5 px-2">النوع</th>
                  <th className="py-2.5 px-2">اللغة/اللهجة</th>
                  <th className="py-2.5 px-2 text-center">Beta (صحيح / خاطئ)</th>
                  <th className="py-2.5 px-2 text-center">مقبول / مرفوض</th>
                  <th className="py-2.5 px-2 text-center">التكلفة / عميل صحيح</th>
                  <th className="py-2.5 px-3">الحالة</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {queries.map((q) => (
                  <tr key={q.id} className="hover:bg-slate-800/30">
                    <td className="py-2.5 px-3 text-white font-medium">{q.query_text}</td>
                    <td className="py-2.5 px-2 font-mono text-cyan-300">{q.query_type}</td>
                    <td className="py-2.5 px-2 font-mono text-slate-400">{q.language}</td>
                    <td className="py-2.5 px-2 text-center font-mono">
                      <span className="text-emerald-300">{1 + (q.alpha_correct || 0)}</span>
                      <span className="text-slate-500"> / </span>
                      <span className="text-rose-300">{1 + (q.beta_wrong || 0)}</span>
                    </td>
                    <td className="py-2.5 px-2 text-center font-mono text-slate-300">
                      <strong className="text-emerald-300">{q.accepted_leads ?? 0}</strong>
                      <span className="text-slate-500"> / </span>
                      <span className="text-rose-300">{q.rejected_signals ?? 0}</span>
                      <span className="text-slate-500 text-[10px]"> ({q.pages_fetched ?? 0} ص)</span>
                    </td>
                    <td className="py-2.5 px-2 text-center font-mono text-amber-300">
                      {q.cost_per_correct_lead != null ? `$${Number(q.cost_per_correct_lead).toFixed(4)}` : '—'}
                    </td>
                    <td className="py-2.5 px-3">
                      {q.is_paused ? (
                        <span className="inline-flex items-center gap-1 text-[10px] font-mono px-2 py-0.5 rounded bg-amber-500/20 text-amber-300">
                          <PauseCircle className="w-3 h-3" /> متوقف مؤقتاً
                        </span>
                      ) : (
                        <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300">
                          نشط
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Sources Quality & Connectors Catalog */}
      <SourcesQualityPanel connectors={connectors} sourceQuality={sourceQuality} />
    </div>
  )
}
