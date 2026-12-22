# IntentRadar — Purchase Intent & Propensity Intelligence System

نظام ذكاء اصطناعي لاكتشاف العملاء المحتملين بناءً على **إشارات نية الشراء الفعلية (Purchase Intent)** وليس جمع البيانات العشوائي.

## الفلسفة المعمارية: Qualify First, Enrich Later

يفصل النظام بشكل صارم بين أربعة أدوار مستقلة حتى لا يصبح وكيل البحث هو الحَكَم على جودة بياناته:

1. **Autonomous Research Agent (`LangGraph` + `Crawl4AI` / Open APIs / Browser Use on-demand)**:
   - يخطط استعلامات نية الشراء، يجمع المرشحين مع احترام `robots.txt` وحدود الصفحات والميزانية (`max_pages`, `max_cost_usd`, `max_attempts`)، ويُخرج **Raw Signals فقط** (لا يكتب أبداً في قاعدة العملاء المؤهلين).
2. **Qualification & Evidence Verification Agent**:
   - يقتبس الدليل حرفياً من المصدر ويتحقق برمجياً من وجوده (`evidence_verified`) لمنع الهلوسة.
   - يميّز بين المشتري الحقيقي والمحتوى التعليمي والإعلانات والباحثين عن عمل والمنشورات القديمة.
   - يعمل بمحرك NLP ثنائي اللغة (عربي + إنجليزي) محلياً فوراً بدون API Keys، مع دعم هجين لمزود واحد مشترك (`OpenAI` / `Gemini` / `Ollama`) للحفاظ على ذاكرة 16GB RAM.
3. **Separated Buyer Scoring Engine + Entity Resolution**:
   - يمنع تكرار الشركات عبر المصادر المختلفة (`rapidfuzz` + Domain Matching) ويدمج الإشارات المتعددة لنفس الشركة.
   - يُبقي على **ثلاث درجات منفصلة**: `intent_score` (0–100)، `fit_score` (0–100)، و `purchase_probability` (0–1).
   - بوابة التأهيل النشط: `80–100` أولوية مرتفعة (`approved` للإثراء)، `60–79` يحتاج تحقق إضافي (`pending_verification`)، `<60` يتوقف دون إهدار موارد الإثراء (`not_eligible`).
4. **Selective Enrichment + Sales Feedback Loop + ML Propensity**:
   - الإثراء الانتقائي محظور برمجياً إلا للمرشحين المعتمدين (`approved`)، ولا يخترع أي بيانات ناقصة.
   - استقبال نتائج المبيعات الفعلية (`contacted` → `purchased` / `rejected` / `not_qualified`) وتدريب نموذج `XGBoost` / `LightGBM` / `Calibrated Logistic Regression` مع قياس `Precision@K` و `Brier Score` و `Calibration`.

## التشغيل المحلي السريع

### 1. Backend (FastAPI + LangGraph)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend (React + TypeScript)
```powershell
cd frontend
npm install
npm run dev
```
ثم افتح المتصفح على: `http://localhost:5173` (والـ API Docs على `http://localhost:8000/docs`).

### 3. التشغيل بالبنية الكاملة (PostgreSQL + pgvector + Redis + MLflow)
```powershell
docker compose up --build
```

## تشغيل الاختبارات الآلية
```powershell
cd backend
pytest -v
```
