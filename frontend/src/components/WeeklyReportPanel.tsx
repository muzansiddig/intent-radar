import { useState } from 'react'
import { Download, FileSpreadsheet } from 'lucide-react'
import { api } from '../api/client'

interface Props {
  productId?: number
  report: any | null
}

export function WeeklyReportPanel({ productId, report }: Props) {
  const [downloading, setDownloading] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const handleExport = async () => {
    setDownloading(true)
    setErr(null)
    try {
      await api.downloadWeeklyReportCsv(productId, 7)
    } catch (e: any) {
      setErr(e.message || 'تعذر تصدير التقرير الأسبوعي')
    } finally {
      setDownloading(false)
    }
  }

  return (
    <div className="space-y-5">
      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h3 className="text-base font-bold text-white flex items-center gap-2">
            <FileSpreadsheet className="w-5 h-5 text-emerald-400" />
            التقرير الأسبوعي للفرص (آخر 7 أيام)
          </h3>
          <p className="text-xs text-slate-400 mt-1">
            ملخص الفرص الموثّقة وتقييماتك وتكلفة العميل الصحيح — قابل للتصدير بصيغة CSV محمية من حقن الصيغ.
          </p>
        </div>
        <button
          onClick={handleExport}
          disabled={downloading}
          className="rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 font-bold px-4 py-2.5 text-xs inline-flex items-center gap-2"
        >
          <Download className="w-4 h-4" />
          {downloading ? 'جاري التصدير...' : 'تصدير التقرير الأسبوعي CSV'}
        </button>
      </div>

      {err && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
          {err}
        </div>
      )}

      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs font-mono">
        <StatCard label="إجمالي الفرص" value={report?.total_leads ?? 0} />
        <StatCard label="أولوية مرتفعة" value={report?.high_priority_leads ?? 0} accent="text-emerald-300" />
        <StatCard label="صحيح / خاطئ" value={`${report?.correct_leads ?? 0} / ${report?.wrong_leads ?? 0}`} />
        <StatCard label="التكلفة ($)" value={`$${Number(report?.total_cost_usd ?? 0).toFixed(3)}`} />
        <StatCard
          label="التكلفة/عميل صحيح"
          value={
            report?.cost_per_correct_lead !== null && report?.cost_per_correct_lead !== undefined
              ? `$${Number(report.cost_per_correct_lead).toFixed(3)}`
              : 'غير متاح بعد'
          }
          accent="text-cyan-300"
        />
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 overflow-hidden">
        {!report || !report.leads || report.leads.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-500">
            لا توجد فرص مسجلة خلال آخر 7 أيام بعد.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-right">
              <thead className="bg-slate-950/70 text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="py-2.5 px-3">الجهة</th>
                  <th className="py-2.5 px-3">الأولوية</th>
                  <th className="py-2.5 px-2 text-center">Intent</th>
                  <th className="py-2.5 px-2 text-center">Fit</th>
                  <th className="py-2.5 px-3">السبب</th>
                  <th className="py-2.5 px-3">التاريخ</th>
                  <th className="py-2.5 px-3">التقييم</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {report.leads.map((row: any) => (
                  <tr key={row.lead_id} className="hover:bg-slate-800/30">
                    <td className="py-2.5 px-3 font-semibold text-white">{row.entity}</td>
                    <td className="py-2.5 px-3 font-mono text-slate-300">{row.priority_tier}</td>
                    <td className="py-2.5 px-2 text-center font-mono text-emerald-300">{row.intent_score}</td>
                    <td className="py-2.5 px-2 text-center font-mono text-cyan-300">{row.fit_score}</td>
                    <td className="py-2.5 px-3 text-slate-300 max-w-xs truncate">{row.reason}</td>
                    <td className="py-2.5 px-3 font-mono text-slate-400">{row.evidence_date || '—'}</td>
                    <td className="py-2.5 px-3 font-mono text-slate-300">{row.latest_outcome}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

function StatCard({ label, value, accent = 'text-white' }: { label: string; value: string | number; accent?: string }) {
  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-3.5">
      <div className="text-[11px] font-sans text-slate-400">{label}</div>
      <div className={`text-base font-bold mt-1 ${accent}`}>{value}</div>
    </div>
  )
}
