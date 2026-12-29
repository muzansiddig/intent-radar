import { Award, CheckCircle2, ExternalLink, Layers, ShieldAlert, TrendingUp } from 'lucide-react'
import type { SourceConnectorMeta, SourceQualityResponse } from '../types'

interface Props {
  connectors: SourceConnectorMeta[]
  sourceQuality: SourceQualityResponse | null
}

const TIER_BADGE: Record<string, string> = {
  very_strong: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  strong: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
  medium_to_strong: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
  medium: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  weak: 'bg-slate-700/40 text-slate-400 border-slate-600/40',
}

export function SourcesQualityPanel({ connectors, sourceQuality }: Props) {
  const targets = sourceQuality?.targets || {
    valid_url_pct: 98,
    classification_pct: 90,
    deduplication_pct: 95,
    dated_pct: 95,
    qualification_pct: 80,
  }
  const rows = sourceQuality?.sources || []

  return (
    <div className="space-y-6">
      {/* Guiding Rule Banner */}
      <div className="rounded-2xl border border-cyan-500/30 bg-gradient-to-l from-cyan-500/10 via-slate-900 to-slate-900 p-5 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
        <div>
          <h2 className="text-base font-bold text-white flex items-center gap-2">
            <Award className="w-5 h-5 text-cyan-400" />
            مصفوفة مقارنة جودة المصادر (Multi-Source Quality Scorecard)
          </h2>
          <p className="text-xs text-slate-300 mt-1 max-w-3xl">
            لا تُقاس جودة المصدر بعدد السجلات التي يجمعها، بل بنسبة الإشارات الموثّقة التي تتحول إلى
            فرص مبيعات فعلية. كما يفرض المحرك <strong>سقفاً للدرجة حسب قوة المصدر</strong> بحيث لا
            تحصل شركة على درجة شراء مرتفعة لمجرد ظهورها في دليل أعمال أو خبر عام.
          </p>
        </div>
        <div className="shrink-0 text-[11px] text-slate-300 bg-slate-950/80 border border-slate-800 rounded-xl px-3.5 py-2.5 space-y-1">
          <div className="font-semibold text-slate-200">الأهداف التجريبية المقترحة (ليست نتائج مقاسة):</div>
          <div className="text-emerald-300">
            روابط ≥ <span className="font-mono">{targets.valid_url_pct}%</span> · توثيق ≥{' '}
            <span className="font-mono">{targets.classification_pct}%</span> · تكرار ≥{' '}
            <span className="font-mono">{targets.deduplication_pct}%</span>
          </div>
          <div className="text-cyan-300">
            تاريخ ≥ <span className="font-mono">{targets.dated_pct}%</span> · تأهيل ≥{' '}
            <span className="font-mono">{targets.qualification_pct}%</span>
          </div>
        </div>
      </div>

      {/* Live Source Quality Table */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <TrendingUp className="w-4 h-4 text-emerald-400" />
            الأداء الفعلي للمصادر في هذا المنتج ({rows.length} مصادر نشطة)
          </h3>
        </div>

        {rows.length === 0 ? (
          <div className="p-10 text-center text-xs text-slate-400">
            لا توجد بيانات مصادر بعد — شغّل اختبار الـ 100 إشارة أو جولة بحث متعددة المصادر من تبويب{' '}
            <strong>وكيل البحث والاختبار</strong>.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-right">
              <thead className="bg-slate-950/70 text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="py-3 px-4">المصدر</th>
                  <th className="py-3 px-3">قوة الإشارة</th>
                  <th className="py-3 px-2 text-center">مقبول / مرفوض</th>
                  <th className="py-3 px-2 text-center">الأخطاء</th>
                  <th className="py-3 px-2 text-center">التكلفة / عميل صحيح</th>
                  <th className="py-3 px-2 text-center">صحة الروابط ({targets.valid_url_pct}%+)</th>
                  <th className="py-3 px-2 text-center">دقة التأهيل ({targets.qualification_pct}%+)</th>
                  <th className="py-3 px-3 text-center">فرص مبيعات / شراء</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {rows.map((r) => (
                  <tr key={r.source_type} className="hover:bg-slate-800/30">
                    <td className="py-3 px-4 font-mono font-bold text-white">{r.source_type}</td>
                    <td className="py-3 px-3">
                      <span
                        className={`text-[10px] px-2 py-0.5 rounded border ${
                          TIER_BADGE[r.strength_tier] || TIER_BADGE.medium
                        }`}
                      >
                        {r.strength_label_ar}
                      </span>
                    </td>
                    <td className="py-3 px-2 text-center font-mono text-slate-300">
                      <strong className="text-emerald-300">{r.verified_signals}</strong>
                      <span className="text-slate-500"> / </span>
                      <span className="text-rose-300">{r.rejected_signals ?? 0}</span>
                      <span className="text-slate-500 text-[10px]"> ({r.raw_signals} خام)</span>
                    </td>
                    <td className="py-3 px-2 text-center font-mono">
                      <span className={r.error_count ? 'text-rose-300 font-bold' : 'text-slate-500'}>
                        {r.error_count ?? 0}
                      </span>
                    </td>
                    <td className="py-3 px-2 text-center font-mono text-amber-300">
                      {r.cost_per_correct_lead != null ? `$${Number(r.cost_per_correct_lead).toFixed(4)}` : '—'}
                    </td>
                    <td className="py-3 px-2 text-center">
                      <PctBadge val={r.valid_url_pct} target={targets.valid_url_pct} />
                    </td>
                    <td className="py-3 px-2 text-center">
                      <PctBadge val={r.qualification_pct} target={targets.qualification_pct} />
                    </td>
                    <td className="py-3 px-3 text-center font-mono">
                      <span className="text-cyan-300 font-bold">{r.sales_opportunities}</span>
                      <span className="text-slate-500"> / </span>
                      <span className="text-emerald-300 font-bold">{r.purchased}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modular Source Connectors Catalog */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <Layers className="w-4 h-4 text-violet-400" />
            الموصلات المستقلة المتاحة في المحرك ({connectors.length} Source Connectors)
          </h3>
          <span className="text-xs text-slate-400">
            كل موصل مستقل يصب في خط معالجة وتأهيل واحد موحد
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
          {connectors.map((c) => (
            <div
              key={c.id}
              className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 flex flex-col justify-between gap-3 hover:border-slate-700 transition"
            >
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="font-bold text-sm text-white">{c.name_ar}</div>
                    <div className="text-[11px] font-mono text-slate-500">{c.name}</div>
                  </div>
                  <div className="flex flex-col items-end gap-1 shrink-0">
                    <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-emerald-300">
                      {c.cost}
                    </span>
                    {c.runtime_status === 'DISABLED' && (
                      <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                        DISABLED
                      </span>
                    )}
                    {c.runtime_status === 'AUTH_REQUIRED' && (
                      <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/30">
                        AUTH_REQUIRED
                      </span>
                    )}
                  </div>
                </div>

                <span
                  className={`inline-block text-[10px] px-2 py-0.5 rounded border ${
                    TIER_BADGE[c.strength_tier] || TIER_BADGE.medium
                  }`}
                >
                  {c.strength_label_ar}
                </span>

                <p className="text-xs text-slate-300 leading-relaxed">{c.description_ar}</p>
              </div>

              <div className="pt-2.5 border-t border-slate-800/80 flex items-center justify-between text-[11px]">
                <span className="font-mono text-slate-400 flex items-center gap-1">
                  {c.strength_tier === 'weak' ? (
                    <ShieldAlert className="w-3.5 h-3.5 text-amber-400" />
                  ) : (
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                  )}
                  سقف إشارة مفردة: <strong className="text-slate-200">{c.single_signal_intent_cap}</strong>
                </span>
                <a
                  href={c.docs_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-cyan-400 hover:underline inline-flex items-center gap-1 font-mono"
                >
                  API <ExternalLink className="w-3 h-3" />
                </a>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

function PctBadge({ val, target }: { val: number; target: number }) {
  const ok = val >= target
  return (
    <span
      className={`font-mono font-semibold px-2 py-0.5 rounded text-[11px] ${
        ok ? 'bg-emerald-500/15 text-emerald-300' : 'bg-amber-500/15 text-amber-300'
      }`}
    >
      {val.toFixed(0)}%
    </span>
  )
}
