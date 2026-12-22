import { useState } from 'react'
import { CheckCircle2, Plus, Target } from 'lucide-react'
import { api } from '../api/client'
import type { ProductProfile } from '../types'

interface Props {
  products: ProductProfile[]
  activeProductId: number | null
  onSelect: (id: number) => void
  onCreated: (p: ProductProfile) => void
}

export function ProductProfiles({ products, activeProductId, onSelect, onCreated }: Props) {
  const [name, setName] = useState('')
  const [category, setCategory] = useState('B2B SaaS')
  const [description, setDescription] = useState('')
  const [problemSolved, setProblemSolved] = useState('')
  const [competitors, setCompetitors] = useState('')
  const [keywords, setKeywords] = useState('')
  const [industries, setIndustries] = useState('')
  const [roles, setRoles] = useState('')
  const [highThresh, setHighThresh] = useState(80)
  const [verifyThresh, setVerifyThresh] = useState(60)
  const [recencyDays, setRecencyDays] = useState(45)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const splitList = (s: string) =>
    s
      .split(/[,،]/)
      .map((x) => x.trim())
      .filter(Boolean)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setError(null)
    try {
      const created = await api.createProduct({
        name,
        category,
        description,
        problem_solved: problemSolved,
        competitors: splitList(competitors),
        intent_keywords: splitList(keywords),
        target_industries: splitList(industries),
        target_roles: splitList(roles),
        target_company_sizes: ['10-50', '50-250'],
        negative_keywords: ['job seeker', 'tutorial', 'sponsored'],
        high_priority_threshold: highThresh,
        verify_threshold: verifyThresh,
        recency_window_days: recencyDays,
      })
      setName('')
      setDescription('')
      setProblemSolved('')
      setCompetitors('')
      setKeywords('')
      setIndustries('')
      setRoles('')
      onCreated(created)
    } catch (err: any) {
      setError(err.message || 'فشل حفظ ملف المنتج')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
      {/* Existing Products */}
      <div className="lg:col-span-6 space-y-3">
        <h3 className="font-bold text-white flex items-center gap-2">
          <Target className="w-4 h-4 text-emerald-400" />
          ملفات المنتجات والجمهور المستهدف (ICP Profiles)
        </h3>
        {products.map((p) => {
          const isActive = p.id === activeProductId
          return (
            <div
              key={p.id}
              onClick={() => onSelect(p.id)}
              className={`rounded-2xl border p-4 cursor-pointer transition space-y-2 ${
                isActive
                  ? 'border-emerald-500 bg-emerald-500/10'
                  : 'border-slate-800 bg-slate-900/60 hover:border-slate-700'
              }`}
            >
              <div className="flex items-center justify-between">
                <div className="font-bold text-white flex items-center gap-2">
                  {p.name}
                  {isActive && <CheckCircle2 className="w-4 h-4 text-emerald-400" />}
                </div>
                <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-800 text-cyan-300">
                  {p.category}
                </span>
              </div>
              <p className="text-xs text-slate-300">{p.problem_solved}</p>
              <div className="flex flex-wrap gap-1.5 pt-1">
                {p.competitors.slice(0, 6).map((c) => (
                  <span
                    key={c}
                    className="text-[10px] px-2 py-0.5 rounded bg-rose-500/10 text-rose-300 border border-rose-500/20"
                  >
                    منافس: {c}
                  </span>
                ))}
                {p.intent_keywords.slice(0, 5).map((k) => (
                  <span
                    key={k}
                    className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-300"
                  >
                    {k}
                  </span>
                ))}
              </div>
              <div className="text-[11px] font-mono text-slate-400 pt-1 border-t border-slate-800/80">
                High ≥ {p.high_priority_threshold} · Verify ≥ {p.verify_threshold} · Recency ≤{' '}
                {p.recency_window_days}d
              </div>
            </div>
          )
        })}
      </div>

      {/* Create New Product Profile */}
      <form
        onSubmit={handleSubmit}
        className="lg:col-span-6 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 space-y-3.5"
      >
        <h3 className="font-bold text-white flex items-center gap-2">
          <Plus className="w-4 h-4 text-cyan-400" />
          إضافة منتج جديد للنظام (Multi-Product)
        </h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="text-xs text-slate-400">اسم المنتج / الخدمة</label>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="مثال: CloudERP Pro"
              className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>
          <div>
            <label className="text-xs text-slate-400">الفئة</label>
            <input
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>
        </div>
        <div>
          <label className="text-xs text-slate-400">وصف المنتج</label>
          <textarea
            required
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="اشرح باختصار ماذا يقدم المنتج ومن يستفيد منه..."
            className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 p-2.5 text-xs text-white"
          />
        </div>
        <div>
          <label className="text-xs text-slate-400">المشكلة التي يحلها المنتج (Problem Awareness)</label>
          <textarea
            required
            rows={2}
            value={problemSolved}
            onChange={(e) => setProblemSolved(e.target.value)}
            placeholder="مثال: يحل مشكلة تشتت الفواتير والمخزون وبطء التقارير المالية..."
            className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 p-2.5 text-xs text-white"
          />
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="text-xs text-slate-400">المنافسون (مفصول بفاصلة)</label>
            <input
              value={competitors}
              onChange={(e) => setCompetitors(e.target.value)}
              placeholder="Odoo, SAP, Zoho Books"
              className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>
          <div>
            <label className="text-xs text-slate-400">كلمات إشارات الشراء (مفصول بفاصلة)</label>
            <input
              value={keywords}
              onChange={(e) => setKeywords(e.target.value)}
              placeholder="ERP, نظام محاسبة, برنامج مخزون"
              className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="text-xs text-slate-400">الصناعات المستهدفة</label>
            <input
              value={industries}
              onChange={(e) => setIndustries(e.target.value)}
              placeholder="Retail, Logistics, تجارة"
              className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>
          <div>
            <label className="text-xs text-slate-400">صنّاع القرار المستهدفون</label>
            <input
              value={roles}
              onChange={(e) => setRoles(e.target.value)}
              placeholder="CFO, COO, Founder, مدير مالي"
              className="mt-1 w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>
        </div>
        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="text-[11px] text-slate-400">عتبة الأولوية (80)</label>
            <input
              type="number"
              value={highThresh}
              onChange={(e) => setHighThresh(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-mono text-white"
            />
          </div>
          <div>
            <label className="text-[11px] text-slate-400">عتبة التحقق (60)</label>
            <input
              type="number"
              value={verifyThresh}
              onChange={(e) => setVerifyThresh(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-mono text-white"
            />
          </div>
          <div>
            <label className="text-[11px] text-slate-400">حداثة الإشارة (أيام)</label>
            <input
              type="number"
              value={recencyDays}
              onChange={(e) => setRecencyDays(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-mono text-white"
            />
          </div>
        </div>

        {error && (
          <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-300">
            {error}
          </div>
        )}

        <button
          type="submit"
          disabled={saving}
          className="w-full rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-bold py-2.5 text-xs transition"
        >
          {saving ? 'جاري الحفظ...' : 'حفظ ملف المنتج وتفعيله'}
        </button>
      </form>
    </div>
  )
}
