export const INTENT_LABELS: Record<string, { ar: string; en: string; color: string }> = {
  switching_intent: {
    ar: 'نية انتقال من منافس',
    en: 'Switching Intent',
    color: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  },
  explicit_need: {
    ar: 'حاجة فعلية للشراء',
    en: 'Explicit Need',
    color: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  },
  recommendation_request: {
    ar: 'طلب ترشيح برنامج',
    en: 'Recommendation Request',
    color: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
  },
  pricing_comparison: {
    ar: 'مقارنة أسعار',
    en: 'Pricing Comparison',
    color: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  },
  competitor_trial: {
    ar: 'تجربة منتج منافس',
    en: 'Competitor Trial',
    color: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
  },
  problem_awareness: {
    ar: 'وعي بالمشكلة',
    en: 'Problem Awareness',
    color: 'bg-orange-500/15 text-orange-300 border-orange-500/30',
  },
  commercial_interest: {
    ar: 'اهتمام تجاري',
    en: 'Commercial Interest',
    color: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  },
  hiring_expansion: {
    ar: 'إشارة توظيف/توسع (غير مباشر)',
    en: 'Hiring Expansion (Indirect)',
    color: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
  },
  corporate_event: {
    ar: 'حدث مؤسسي / تمويل (غير مباشر)',
    en: 'Corporate Event (Indirect)',
    color: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  },
  none: {
    ar: 'لا توجد نية',
    en: 'No Intent',
    color: 'bg-slate-500/15 text-slate-400 border-slate-500/30',
  },
}

export const TIER_LABELS: Record<string, { ar: string; color: string }> = {
  high_priority: {
    ar: 'أولوية مرتفعة (80–100)',
    color: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  },
  needs_verification: {
    ar: 'يحتاج تحقق إضافي (60–79)',
    color: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  },
  low_priority: {
    ar: 'منخفض — بدون إثراء (<60)',
    color: 'bg-slate-600/20 text-slate-400 border-slate-600/30',
  },
}

export const ENRICHMENT_LABELS: Record<string, { ar: string; color: string }> = {
  enriched: {
    ar: 'تم الإثراء الانتقائي',
    color: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
  },
  approved: {
    ar: 'معتمد للإثراء',
    color: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  },
  pending_verification: {
    ar: 'موقوف لحين التحقق',
    color: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  },
  not_eligible: {
    ar: 'محظور (توفير موارد)',
    color: 'bg-rose-500/10 text-rose-300 border-rose-500/20',
  },
}

export const OUTCOME_OPTIONS: Array<{ value: string; ar: string; positive?: boolean; negative?: boolean }> = [
  { value: 'uncontacted', ar: 'لم يتم التواصل' },
  { value: 'contacted', ar: 'تم التواصل' },
  { value: 'responded', ar: 'استجاب للرسالة' },
  { value: 'interested', ar: 'مهتم فعلياً', positive: true },
  { value: 'requested_demo', ar: 'طلب عرضاً توضيحياً', positive: true },
  { value: 'requested_quotation', ar: 'طلب عرض سعر', positive: true },
  { value: 'purchased', ar: 'اشترى فعلياً', positive: true },
  { value: 'rejected', ar: 'رفض العرض', negative: true },
  { value: 'not_qualified', ar: 'غير مؤهل', negative: true },
]
