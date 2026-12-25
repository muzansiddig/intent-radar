import { useState } from 'react'
import { AlertCircle, CheckCircle2, ExternalLink, ThumbsDown, ThumbsUp } from 'lucide-react'
import { api } from '../api/client'
import type { QualifiedLead } from '../types'

interface Props {
  leads: QualifiedLead[]
  needsReview: any[]
  onUpdated: () => void
}

function safeHref(url: string | null | undefined): string | null {
  if (!url) return null
  const trimmed = url.trim()
  if (/^https?:\/\//i.test(trimmed)) return trimmed
  return null
}

export function ResultsReviewPanel({ leads, needsReview, onUpdated }: Props) {
  const [view, setView] = useState<'verified' | 'needs_review'>('verified')
  const [savingId, setSavingId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  const handleVote = async (leadId: number, correct: boolean) => {
    setSavingId(leadId)
    setError(null)
    try {
      await api.recordFeedback(leadId, {
        outcome: correct ? 'interested' : 'rejected',
        notes: correct ? 'تقييم المستخدم: صحيح' : 'تقييم المستخدم: خاطئ',
      })
      onUpdated()
    } catch (e: any) {
      setError(e.message || 'تعذر حفظ التقييم')
    } finally {
      setSavingId(null)
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            onClick={() => setView('verified')}
            className={`px-4 py-2 rounded-xl text-xs font-bold border transition ${
              view === 'verified'
                ? 'border-emerald-500 bg-emerald-500/15 text-emerald-300'
                : 'border-slate-800 bg-slate-900 text-slate-400 hover:text-white'
            }`}
          >
            الفرص المؤهلة ({leads.length})
          </button>
          <button
            onClick={() => setView('needs_review')}
            className={`px-4 py-2 rounded-xl text-xs font-bold border transition ${
              view === 'needs_review'
                ? 'border-amber-500 bg-amber-500/15 text-amber-300'
                : 'border-slate-800 bg-slate-900 text-slate-400 hover:text-white'
            }`}
          >
            تحتاج مراجعة — needs_review ({needsReview.length})
          </button>
        </div>
        <span className="text-[11px] text-slate-400">
          تقييمك («صحيح / خاطئ») يحدّث أوزان الاستعلامات (Thompson Sampling) مباشرة
        </span>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
          {error}
        </div>
      )}

      {view === 'verified' ? (
        leads.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center text-xs text-slate-400">
            لا توجد فرص مؤهلة بعد. ابدأ جولة بحث من تبويب <strong>البحث</strong>.
          </div>
        ) : (
          <div className="space-y-3">
            {leads.map((lead) => {
              const link = safeHref(lead.evidence_url)
              const isCorrect = ['interested', 'requested_demo', 'requested_quotation', 'purchased'].includes(
                lead.latest_outcome,
              )
              const isWrong = ['rejected', 'not_qualified'].includes(lead.latest_outcome)
              return (
                <div
                  key={lead.id}
                  className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-3"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h4 className="font-bold text-sm text-white">{lead.entity}</h4>
                        <span
                          className={`text-[10px] font-mono px-2 py-0.5 rounded-full border ${
                            lead.priority_tier === 'high_priority'
                              ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                              : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                          }`}
                        >
                          {lead.priority_tier === 'high_priority' ? 'أولوية مرتفعة' : 'تحقق إضافي'}
                        </span>
                        {lead.evidence_date && (
                          <span className="text-[11px] font-mono text-slate-400">{lead.evidence_date}</span>
                        )}
                      </div>
                      <p className="text-xs text-slate-300">السبب: {lead.signal}</p>
                    </div>

                    <div className="flex items-center gap-2 shrink-0 font-mono text-xs">
                      <span className="px-2.5 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-emerald-300">
                        Intent: <strong>{lead.intent_score}</strong>
                      </span>
                      <span className="px-2.5 py-1 rounded-lg bg-cyan-500/10 border border-cyan-500/20 text-cyan-300">
                        Fit: <strong>{lead.fit_score}</strong>
                      </span>
                    </div>
                  </div>

                  <blockquote className="rounded-xl bg-slate-950/70 border-r-2 border-emerald-400 p-3 text-xs text-slate-200 leading-relaxed">
                    «{lead.evidence_quote}»
                  </blockquote>

                  <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                    {link ? (
                      <a
                        href={link}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-xs font-mono text-cyan-400 hover:underline inline-flex items-center gap-1 truncate max-w-full"
                      >
                        <ExternalLink className="w-3.5 h-3.5 shrink-0" />
                        <span className="truncate">{link}</span>
                      </a>
                    ) : (
                      <span className="text-xs text-slate-500">لا يوجد رابط صالح</span>
                    )}

                    <div className="flex items-center gap-2">
                      <button
                        disabled={savingId === lead.id}
                        onClick={() => handleVote(lead.id, true)}
                        className={`rounded-lg px-3 py-1.5 text-xs font-bold inline-flex items-center gap-1.5 border transition ${
                          isCorrect
                            ? 'bg-emerald-500 text-slate-950 border-emerald-400'
                            : 'bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-300 border-emerald-500/30'
                        }`}
                      >
                        <ThumbsUp className="w-3.5 h-3.5" /> صحيح
                      </button>
                      <button
                        disabled={savingId === lead.id}
                        onClick={() => handleVote(lead.id, false)}
                        className={`rounded-lg px-3 py-1.5 text-xs font-bold inline-flex items-center gap-1.5 border transition ${
                          isWrong
                            ? 'bg-rose-500 text-white border-rose-400'
                            : 'bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border-rose-500/30'
                        }`}
                      >
                        <ThumbsDown className="w-3.5 h-3.5" /> خاطئ
                      </button>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        )
      ) : needsReview.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center text-xs text-slate-400 flex flex-col items-center gap-2">
          <CheckCircle2 className="w-5 h-5 text-emerald-400" />
          لا توجد إشارات معلقة في قائمة المراجعة حالياً.
        </div>
      ) : (
        <div className="space-y-3">
          {needsReview.map((item) => {
            const link = safeHref(item.source_url)
            return (
              <div
                key={item.assessment_id}
                className="rounded-2xl border border-amber-500/30 bg-amber-500/5 p-4 space-y-2 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-bold text-white flex items-center gap-2">
                    <AlertCircle className="w-4 h-4 text-amber-400" />
                    {item.source_title || item.entity_name || 'إشارة للمراجعة'}
                  </div>
                  <span className="font-mono text-[10px] px-2 py-0.5 rounded bg-amber-500/20 text-amber-200">
                    {item.verification_status}
                  </span>
                </div>
                <div className="text-amber-200">السبب: {item.rejection_reason}</div>
                {item.evidence_quote && (
                  <blockquote className="rounded-lg bg-slate-950/70 p-2.5 text-slate-300">
                    «{item.evidence_quote}»
                  </blockquote>
                )}
                {link && (
                  <a
                    href={link}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="font-mono text-cyan-400 hover:underline inline-flex items-center gap-1"
                  >
                    <ExternalLink className="w-3 h-3" /> {link}
                  </a>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
