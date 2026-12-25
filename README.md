# IntentRadar — Single-User Purchase Intent Discovery Engine

نظام لاكتشاف من يحتاج منتجك **حالياً** بدليل حرفي ورابط وتاريخ وسبب، باللغتين **العربية (الفصحى واللهجات)** و**الإنجليزية**، مع أولوية صارمة للدقة على الكمية.

---

## المعمارية الفعلية (Vercel + Neon PostgreSQL + العامل المستقل + SearXNG)

- **Vercel (الواجهة + FastAPI API فقط):** يعرض لوحة التحكم العربية (RTL) ويستقبل الطلبات السريعة، ويكتب مهام البحث في جدول `jobs` دون تشغيل عمليات بحث طويلة داخل مهلة HTTP لـ Vercel.
- **PostgreSQL (Neon في الإنتاج):** نقطة الربط المشتركة بين الـ API والعامل، مع هجرات **Alembic** غير الهدامة (`backend/alembic`). في وضع `ENVIRONMENT=production` يُلزم النظام وجود `DATABASE_URL` لـ PostgreSQL و`API_AUTH_KEY` ويفشل بوضوح عند غيابهما (لا يوجد SQLite مؤقت في الإنتاج).
- **العامل الخلفي (`backend/worker.py`):** عملية Python مستقلة تعمل محلياً أو على خادم صغير، تلتقط مهام `jobs` بقفل ذري (لا ينفذ عاملان نفس المهمة)، وتُرسل Heartbeat، وتنفذ الجدولة اليومية وسياسة حذف نص المرفوض بعد 30 يوماً مع إبقاء `content_hash`.
- **SearXNG (خدمة Docker منفصلة):** غير معدّلة ومحصورة على `127.0.0.1:8888` أو شبكة Docker الداخلية (غير مكشوفة للإنترنت)، تعمل كمزود أساسي خلف واجهة `SearchProvider` مع مزود بحث رسمي احتياطي اختياري، إضافةً إلى الموصلات الرسمية الثلاثة المفعّلة فقط: **Hacker News (Algolia)** و**GitHub** و**Stack Exchange** (بقية الموصلات معطّلة دون حذف كودها).

---

## كيف يعمل التأهيل والجلب والتعلم

1. **توليد الاستعلامات:** من ملف منتجك بـ 4 أنواع (طلب بديل، شكوى، ترشيح، مناقصة) بالإنجليزية والفصحى ولهجات مصر والخليج والسودان.
2. **جلب الصفحة الكاملة بأمان:** **Trafilatura** أولاً ثم **Crawl4AI** فقط عند فشل الاستخراج بسبب JavaScript، مع قائمة حظر النطاقات (`linkedin.com`, `reddit.com`, `facebook.com`)، احترام `robots.txt`، تأخير لكل نطاق، وحماية SSRF على كل رابط وإعادة توجيه.
3. **التأهيل على مرحلتين:** مرشح Regex سخي أولاً (بحدود كلمات، أسماء عربية للمنافسين مثل `Zoho = زوهو`، وحجم الشركة بجوار الوحدات العددية فقط)، ثم **حكم LLM** (`Ollama` محلي أو `OpenAI`/`Gemini`) يعيد JSON صارماً (`poster_role`, `need_is_current`, `is_negated`, `is_relevant_to_product`, `intent_score`, `fit_score`, `evidence_quote`, `reason`).
   - لا يُقبل `verified` إلا إذا كان `asker` وحالي وغير منفي وذو صلة واقتباسه مطابق حرفياً بعد تطبيع المسافات فقط.
   - فشل الـ LLM أو JSON غير صالح أو `poster_role="unclear"` يذهب إلى **`needs_review`** دون ترقية تلقائية.
   - أولوية مرتفعة تشترط `verified` و`intent >= 70` و`fit >= 60` كلاً على حدة.
4. **التعلم من تقييمك (`Thompson Sampling`):** أزرار **«صحيح / خاطئ»** في الواجهة تحدّث توزيع `Beta(1 + صحيح, 1 + خاطئ)` لكل استعلام (مع ~20% للاستكشاف، وإيقاف تلقائي بعد 30 صفحة دون مقبول).

---

## التشغيل المحلي السريع

### 1. تطبيق هجرات قاعدة البيانات (Alembic)
```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
```

### 2. تشغيل الخادم (FastAPI) والواجهة (React)
```powershell
# Backend
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000

# Frontend
cd frontend
npm.cmd run dev
```

### 3. تشغيل العامل المستقل (Worker) مع Ollama وSearXNG
```powershell
# تشغيل PostgreSQL + SearXNG (محصور على 127.0.0.1:8888) + العامل عبر Docker:
docker compose up -d postgres searxng

# أو تشغيل العامل محلياً مع Ollama:
cd backend
$env:LLM_PROVIDER="ollama"
$env:OLLAMA_MODEL="qwen2.5:3b"
.\.venv\Scripts\python.exe worker.py
```

---

## الاختبارات والتقييم اليدوي

```powershell
# اختبارات الوحدة والتكامل (LLM وشبكة وهميان)
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# تقييم أمثلة القبول الـ 7 + حقن الأوامر على Ollama المحلي الحقيقي
$env:LLM_PROVIDER="ollama"; $env:OLLAMA_MODEL="qwen2.5:3b"
.\.venv\Scripts\python.exe scripts/eval_real_llm.py

# جلب وتصنيف 100-200 منشور حقيقي يدوياً وحساب Precision و Recall
.\.venv\Scripts\python.exe scripts/label_real_posts.py fetch --output data/real_posts_100.jsonl --target 100
.\.venv\Scripts\python.exe scripts/label_real_posts.py label --input data/real_posts_100.jsonl
.\.venv\Scripts\python.exe scripts/label_real_posts.py evaluate --input data/real_posts_100.jsonl --report data/eval_report.json
```

---

## قائمة فحص `/health` للإنتاج على Vercel
قبل اعتماد النشر الإنتاجي تحقق من `GET https://<domain>/health`:
- `"status": "ok"`
- `"environment": "production"`
- `"db_backend": "postgresql"` و `"db_connected": true`
- `"auth_enabled": true` (والوصول لـ `/api/products` بدون `X-API-Key` يعيد `401`)
- `"enabled_sources": ["github", "hackernews", "stackexchange"]`
- `"worker_online": true` بعد تشغيل `backend/worker.py` متصلاً بنفس `DATABASE_URL`
