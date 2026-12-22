"""100-Signal Evaluation Suite for the Autonomous Research & Qualification Pipeline.

Directly implements the user's validation milestone:
"بناء Research Agent واحد متكامل واختباره على 100 إشارة شراء حقيقية، وقياس دقة اكتشافه"

Contains exactly 100 realistic signals:
- 45 genuine buying-intent signals (EN + AR, across all 7 intent types + multi-signal entities
  to exercise Entity Resolution & Active Qualification promotion)
- 55 false-positive traps (educational guides, vendor ads/launches, job seekers, stale posts,
  and generic off-topic reading) to rigorously measure Precision, Recall, F1, and False Positive Rate.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from app.agents.state import CandidateDocument


def _days_ago(days: int) -> str:
    return (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()


def get_benchmark_100_signals() -> list[CandidateDocument]:
    signals: list[CandidateDocument] = []

    # =========================================================================
    # A. 45 GENUINE BUYING SIGNALS (ground_truth_buyer=True)
    # =========================================================================

    # 1-10: High-intent Switching Intent (including multi-signal entities!)
    switching_cases = [
        (
            "Atlas Freight Logistics",
            "reddit",
            "https://reddit.com/r/sales/comments/sw01",
            "Looking for a Salesforce alternative for 45-rep logistics team",
            "Our VP of Sales at Atlas Freight Logistics is fed up with Salesforce renewal hikes. We are actively looking for an alternative to Salesforce before our contract renewal next month. Budget of $35k/yr for 45 seats.",
            3,
            34,
        ),
        (
            "Atlas Freight Logistics",
            "review",
            "https://g2.com/products/salesforce/reviews/atlas-02",
            "Migrating off Salesforce due to slow pipeline reporting",
            "At Atlas Freight Logistics we are migrating away from Salesforce this quarter. Comparing HubSpot and lightweight B2B CRM alternatives because reps are losing track of quotes.",
            1,
            19,
        ),
        (
            "شركة مدار للتقنية",
            "forum",
            "https://community.arabtech.example/t/madar-crm-03",
            "نبحث عن بديل لـ Zoho CRM لفريق مبيعات من 30 موظف",
            "نحن في شركة مدار للتقنية نبحث عن بديل لـ Zoho CRM لأن النظام بطيء في التقارير العربية. نحتاج الانتقال خلال أسبوعين ولدينا ميزانية معتمدة.",
            2,
            27,
        ),
        (
            "NorthStar BioLabs Inc",
            "hackernews",
            "https://news.ycombinator.com/item?id=990004",
            "Ask HN: Moving off HubSpot Enterprise — what B2B CRM actually works?",
            "Head of RevOps at NorthStar BioLabs Inc (80 employees, SaaS/Biotech). HubSpot Enterprise pricing just doubled on us and we are ditching it in Q1. Need pipeline forecasting + Slack alerts.",
            4,
            52,
        ),
        (
            "Cedar Cloud Systems",
            "reddit",
            "https://reddit.com/r/SaaS/comments/sw05",
            "Replacing Pipedrive for our 25-person B2B SaaS sales org",
            "Founder at Cedar Cloud Systems. We are replacing Pipedrive this month because multi-touch attribution is broken. Looking to buy a modern CRM for our 25 reps asap.",
            5,
            21,
        ),
        (
            "Vanguard Solar Solutions",
            "forum",
            "https://revops.community.example/t/vanguard-06",
            "Switching from Dynamics 365 to an agile CRM",
            "Operations Manager at Vanguard Solar Solutions. Switching away from Microsoft Dynamics 365 — it is a nightmare to manage for our 60 field reps. Need demos this week.",
            6,
            18,
        ),
        (
            "شركة نخبة الإمداد",
            "forum",
            "https://biz.arabforum.example/t/nukhba-07",
            "نريد استبدال نظام Salesforce ببرنامج إدارة عملاء أسهل",
            "فريق المبيعات في شركة نخبة الإمداد (50 موظف) يعاني من تعقيد Salesforce. نريد استبدال النظام هذا الربع ونبحث عن عرض سعر ومقارنة أسعار واضحة.",
            3,
            23,
        ),
        (
            "Kestrel FinTech Labs",
            "hackernews",
            "https://news.ycombinator.com/item?id=990008",
            "Leaving HubSpot for a developer-friendly B2B CRM",
            "CTO at Kestrel FinTech Labs (kestrelfintech.io). Leaving HubSpot for a CRM with clean APIs and predictable seat pricing. Contract ends in 30 days.",
            2,
            41,
        ),
        (
            "Redwood Medical Devices",
            "review",
            "https://capterra.com/reviews/zoho/redwood-09",
            "Ready to ditch Zoho — looking for alternatives",
            "Director of Sales Ops at Redwood Medical Devices. We are frustrated with Zoho sync bugs and actively looking for alternatives to replace it before Q2.",
            8,
            14,
        ),
        (
            "Orbit Commerce Agency",
            "reddit",
            "https://reddit.com/r/agencies/comments/sw10",
            "Migrating from Monday CRM — need real deal pipeline",
            "Managing Director at Orbit Commerce Agency (35 staff). Migrating from Monday CRM because it lacks proper lead scoring and pipeline velocity tracking.",
            4,
            16,
        ),
    ]
    for comp, src, url, title, text, days, eng in switching_cases:
        signals.append(
            CandidateDocument(
                source_type=src,
                source_url=url,
                source_title=title,
                raw_text=text,
                company_hint=comp,
                published_at=_days_ago(days),
                crawler_engine="benchmark_suite",
                engagement_count=eng,
                ground_truth_buyer=True,
            )
        )

    # 11-20: Explicit Need & RFP signals
    explicit_need_cases = [
        (
            "Al-Noor Industrial Group",
            "job_post",
            "https://jobs.example.org/alnoor-crm-11",
            "RFP: Enterprise B2B CRM & Sales Pipeline Implementation",
            "Al-Noor Industrial Group is urgently looking to purchase and implement a new CRM system for 120 sales reps across KSA and UAE. Request for proposal closes next month.",
            2,
            15,
        ),
        (
            "شركة أفق للحلول الرقمية",
            "forum",
            "https://saudi-saas.example/t/ofoq-12",
            "نحتاج إلى نظام إدارة شركات وعملاء متكامل هذا الشهر",
            "مؤسس شركة أفق للحلول الرقمية. محتاجين برنامج CRM لإدارة المبيعات ومتابعة العروض لفريق من 20 موظف. نرغب في شراء نظام جاهز خلال أسبوعين.",
            1,
            29,
        ),
        (
            "Beacon Legal Tech",
            "reddit",
            "https://reddit.com/r/startups/comments/en13",
            "We need a new CRM before scaling from 15 to 40 reps",
            "COO at Beacon Legal Tech. We urgently need a CRM solution to stop losing track of enterprise leads. Ready to buy this quarter with a $20k budget.",
            5,
            22,
        ),
        (
            "Summit Logistics Corp",
            "directory",
            "https://rfp.directory.example/summit-14",
            "Seeking B2B CRM vendor for multi-branch operations",
            "Summit Logistics Corp is shopping for a cloud CRM platform with automated lead qualification and email integration for 70 users.",
            7,
            11,
        ),
        (
            "مؤسسة روافد للتجارة",
            "forum",
            "https://gulfbiz.example/t/rawafid-15",
            "مطلوب نظام CRM لمتابعة فريق المبيعات الميداني",
            "مدير المبيعات في مؤسسة روافد للتجارة. نحتاج نظام CRM عملي لأننا نعاني من مشكلة فقدان العملاء وتشتت بيانات الإكسل. الميزانية جاهزة.",
            4,
            19,
        ),
        (
            "Veridian Robotics",
            "hackernews",
            "https://news.ycombinator.com/item?id=990016",
            "Implementing first B2B CRM for Series A hardware startup",
            "Head of Sales at Veridian Robotics. We need to implement a CRM this month to manage $10M+ pipeline and complex enterprise deals.",
            3,
            31,
        ),
        (
            "Harborview Insurance Group",
            "forum",
            "https://insurtech.example/t/harborview-17",
            "Need to buy CRM with workflow automation in Q1",
            "VP of Operations at Harborview Insurance Group. Looking to adopt a CRM with strong reporting for 90 brokers. Budget approved for Q1.",
            9,
            13,
        ),
        (
            "PixelForge Studio",
            "reddit",
            "https://reddit.com/r/Entrepreneur/comments/en18",
            "Ready to upgrade from spreadsheets to a real CRM",
            "Owner at PixelForge Studio (18 employees). Our spreadsheets are breaking and we are ready to purchase a simple CRM for agency pipelines.",
            6,
            17,
        ),
        (
            "Delta AgriTech Solutions",
            "job_post",
            "https://jobs.example.org/delta-agritech-19",
            "Hiring RevOps Lead to select and deploy new CRM",
            "Delta AgriTech Solutions is expanding rapidly and looking to deploy a new B2B CRM platform across 55 sales reps this quarter.",
            5,
            12,
        ),
        (
            "BluePeak CyberSecurity",
            "reddit",
            "https://reddit.com/r/salesops/comments/en20",
            "Shopping for a CRM with intent tracking & enrichment",
            "Sales Ops Manager at BluePeak CyberSecurity (bluepeaksec.com). We are shopping for a B2B CRM with built-in lead scoring and pipeline analytics for 40 seats.",
            2,
            28,
        ),
    ]
    for comp, src, url, title, text, days, eng in explicit_need_cases:
        signals.append(
            CandidateDocument(
                source_type=src,
                source_url=url,
                source_title=title,
                raw_text=text,
                company_hint=comp,
                published_at=_days_ago(days),
                crawler_engine="benchmark_suite",
                engagement_count=eng,
                ground_truth_buyer=True,
            )
        )

    # 21-30: Recommendation Requests & Pricing Comparisons
    rec_price_cases = [
        (
            "Lumen Energy Systems",
            "reddit",
            "https://reddit.com/r/b2b_sales/comments/rp21",
            "Can anyone recommend a CRM for a 30-person B2B team?",
            "Sales Director at Lumen Energy Systems. Can anyone recommend a CRM that beats HubSpot on pricing for 30 seats? Comparing pricing tiers right now.",
            3,
            24,
        ),
        (
            "شركة جسور للخدمات اللوجستية",
            "forum",
            "https://arab-founders.example/t/jusoor-22",
            "أحد يرشح لنا برنامج CRM مع مقارنة أسعار واضحة؟",
            "نحن في شركة جسور للخدمات اللوجستية (35 موظف). أحد يرشح لنا برنامج إدارة عملاء ويدعم اللغة العربية؟ نعمل حالياً مقارنة أسعار بين HubSpot و Pipedrive.",
            2,
            30,
        ),
        (
            "Cobalt Manufacturing LLC",
            "forum",
            "https://mfg-ops.example/t/cobalt-23",
            "Comparing pricing: Salesforce vs Pipedrive vs Zoho for 50 users",
            "COO at Cobalt Manufacturing LLC. We are comparing pricing between Salesforce, Pipedrive, and Zoho for 50 seats. Requesting quotes this week.",
            4,
            16,
        ),
        (
            "Mercury Freight Partners",
            "reddit",
            "https://reddit.com/r/CRM/comments/rp24",
            "Any recommendations for a fast B2B CRM?",
            "Head of Growth at Mercury Freight Partners. Looking for recommendations for a CRM that handles multi-stage enterprise deals without Salesforce bloat.",
            5,
            20,
        ),
        (
            "Apex Dental Supply",
            "review",
            "https://g2.com/discussions/apex-dental-25",
            "How much does HubSpot Sales Pro really cost for 25 reps?",
            "Operations Director at Apex Dental Supply. Trying to calculate how much HubSpot costs at 25 users vs alternatives — we have a $15k budget for this year.",
            7,
            15,
        ),
        (
            "شركة بوابة المستقبل",
            "forum",
            "https://tech-mena.example/t/futuregate-26",
            "بماذا تنصحون لأفضل برنامج إدارة مبيعات لشركة SaaS؟",
            "مؤسس شركة بوابة المستقبل. بماذا تنصحون لترشيح برنامج CRM لشركتنا؟ فريقنا 22 شخص ونحتاج عرض سعر سريع.",
            3,
            18,
        ),
        (
            "Stratton Consulting Group",
            "hackernews",
            "https://news.ycombinator.com/item?id=990027",
            "What CRM would you recommend for B2B consulting firm?",
            "Partner at Stratton Consulting Group (40 consultants). What CRM would you recommend for tracking enterprise proposals and renewals?",
            6,
            37,
        ),
        (
            "Helios Cloud Analytics",
            "reddit",
            "https://reddit.com/r/SaaS/comments/rp28",
            "HubSpot vs Pipedrive pricing comparison for Series A team",
            "VP Sales at Helios Cloud Analytics. Doing a full pricing comparison between HubSpot and Pipedrive for our 18-person team before signing next month.",
            4,
            26,
        ),
        (
            "NorthStar BioLabs Inc",
            "reddit",
            "https://reddit.com/r/salesops/comments/rp29",
            "Second check: requesting quote for CRM migration from HubSpot",
            "Following up from NorthStar BioLabs Inc — we are requesting a quote from two CRM vendors this week for our 80-seat HubSpot migration.",
            1,
            14,
        ),
        (
            "Vertex Packaging Ltd",
            "forum",
            "https://supplychain.example/t/vertex-30",
            "Looking for CRM recommendations with ERP sync",
            "IT Manager at Vertex Packaging Ltd. Can someone recommend a B2B CRM with strong quote-to-cash and ERP integration for 45 reps?",
            8,
            12,
        ),
    ]
    for comp, src, url, title, text, days, eng in rec_price_cases:
        signals.append(
            CandidateDocument(
                source_type=src,
                source_url=url,
                source_title=title,
                raw_text=text,
                company_hint=comp,
                published_at=_days_ago(days),
                crawler_engine="benchmark_suite",
                engagement_count=eng,
                ground_truth_buyer=True,
            )
        )

    # 31-45: Competitor Trials, Problem Awareness & Commercial Interest
    mid_funnel_cases = [
        (
            "Solstice Media Tech",
            "reddit",
            "https://reddit.com/r/CRM/comments/mf31",
            "Currently trialing HubSpot and Pipedrive — missing lead scoring",
            "RevOps Lead at Solstice Media Tech. We are currently trialing HubSpot and Pipedrive for our 20 reps, testing out automated qualification workflows.",
            3,
            15,
        ),
        (
            "شركة إتقان للصناعات",
            "forum",
            "https://arab-erp.example/t/itqan-32",
            "نجرب حالياً Zoho CRM لكن نعاني من ضعف التقارير",
            "نحن في شركة إتقان للصناعات نجرب حالياً Zoho CRM خلال الفترة التجريبية ونواجه مشكلة في متابعة فرص المبيعات.",
            5,
            11,
        ),
        (
            "Granite Construction Tech",
            "forum",
            "https://contech.example/t/granite-33",
            "Spreadsheets are breaking — losing track of B2B deals",
            "Sales Manager at Granite Construction Tech. Our spreadsheets are breaking every week and we are losing track of high-value deals. Evaluating CRM options now.",
            6,
            14,
        ),
        (
            "Pulse Health Diagnostics",
            "reddit",
            "https://reddit.com/r/sales/comments/mf34",
            "Frustrated with how clunky Salesforce reporting is for small teams",
            "Sales Ops at Pulse Health Diagnostics (30 employees). So frustrated with Salesforce being too expensive and clunky for our clinical sales team.",
            7,
            22,
        ),
        (
            "Quantum Print Solutions",
            "forum",
            "https://smb-tech.example/t/quantum-35",
            "Best CRM software for B2B wholesale distribution?",
            "Owner at Quantum Print Solutions. Researching the best CRM software for our 25-rep wholesale distribution company.",
            9,
            10,
        ),
        (
            "Aegis Fleet Services",
            "hackernews",
            "https://news.ycombinator.com/item?id=990036",
            "Evaluating Salesforce and Close CRM in a 2-week POC",
            "Head of Operations at Aegis Fleet Services. Running a proof of concept with Close and Salesforce this month for our B2B outbound team.",
            4,
            19,
        ),
        (
            "Nova Biotech Instruments",
            "review",
            "https://g2.com/reviews/pipedrive/nova-37",
            "Outgrowing Pipedrive — struggling with multi-region pipelines",
            "VP of Sales at Nova Biotech Instruments. We are struggling with Pipedrive permissions as we scale past 35 reps and evaluating enterprise CRM tools.",
            10,
            12,
        ),
        (
            "شركة المسار الذكي",
            "forum",
            "https://mena-startups.example/t/almasar-38",
            "أفضل برنامج لإدارة الشركات والمبيعات لفريق نامي؟",
            "شركة المسار الذكي تبحث عن أفضل برنامج لإدارة المبيعات والعملاء لأننا نعاني من مشكلة تشتت بيانات الفريق.",
            6,
            17,
        ),
        (
            "Crestline Logistics",
            "reddit",
            "https://reddit.com/r/smallbusiness/comments/mf39",
            "Demo scheduled with HubSpot — any other B2B CRM to test?",
            "Operations Lead at Crestline Logistics. We have a demo scheduled with HubSpot next Tuesday and want to evaluate one more B2B CRM option.",
            2,
            16,
        ),
        (
            "Ironclad Security Systems",
            "forum",
            "https://b2b-ops.example/t/ironclad-40",
            "Pain point: sales reps hate updating our legacy CRM",
            "Director of Sales at Ironclad Security Systems. Major pain point for our 50 reps — legacy CRM is too slow and we are evaluating modern tools this quarter.",
            11,
            13,
        ),
        (
            "Orion Cloud Hosting",
            "reddit",
            "https://reddit.com/r/SaaS/comments/mf41",
            "Testing out Attio and HubSpot for B2B SaaS outbound",
            "Founder at Orion Cloud Hosting. Currently testing out Attio and HubSpot for our sales pipeline — need better buying intent visibility.",
            3,
            25,
        ),
        (
            "Silverline Medical Staffing",
            "directory",
            "https://reviews.example.org/silverline-42",
            "Struggling with lead follow-ups across 40 recruiters",
            "COO at Silverline Medical Staffing. Our team is struggling with lead follow-ups and losing track of hospital accounts. Need a CRM upgrade soon.",
            8,
            9,
        ),
        (
            "TerraGrid Energy",
            "hackernews",
            "https://news.ycombinator.com/item?id=990043",
            "Top CRM tools for our 60-person B2B enterprise sales team",
            "RevOps Manager at TerraGrid Energy. Evaluating vendors for a B2B CRM with strong API webhooks and Salesforce migration support.",
            5,
            21,
        ),
        (
            "Cascade Industrial Parts",
            "reddit",
            "https://reddit.com/r/sales/comments/mf44",
            "Zoho is too slow for our reps — evaluating alternatives",
            "Sales Manager at Cascade Industrial Parts. We hate how slow Zoho has become for our 28 reps. Evaluating options before renewal.",
            9,
            15,
        ),
        (
            "مجموعة الرواد الهندسية",
            "forum",
            "https://arab-biz.example/t/alruwad-45",
            "جربنا نظام Pipedrive ونبحث عن خيارات أفضل لمتابعة العقود",
            "مدير العمليات في مجموعة الرواد الهندسية. جربنا برنامج Pipedrive لكن نبحث عن برنامج يدعم متابعة العروض والعملاء بشكل أدق.",
            4,
            14,
        ),
    ]
    for comp, src, url, title, text, days, eng in mid_funnel_cases:
        signals.append(
            CandidateDocument(
                source_type=src,
                source_url=url,
                source_title=title,
                raw_text=text,
                company_hint=comp,
                published_at=_days_ago(days),
                crawler_engine="benchmark_suite",
                engagement_count=eng,
                ground_truth_buyer=True,
            )
        )

    # =========================================================================
    # B. 55 NON-BUYER / FALSE-POSITIVE TRAPS (ground_truth_buyer=False)
    # =========================================================================

    # 46-63 (18 items): Educational / Blog / Tutorial content
    edu_texts = [
        ("What is a CRM? Complete Beginner's Guide for 2026", "In this ultimate guide to CRM systems, learn the definition of customer relationship management and 10 tips for beginners."),
        ("Top 10 Best CRM Tools in 2026 — Comprehensive Review", "Our editorial team reviewed the top 10 best CRM tools in 2026. Read this tutorial to understand key terminology."),
        ("ما هو نظام CRM؟ دليل شامل للمبتدئين", "مقال تعريفي يشرح ما هو نظام إدارة علاقات العملاء وكيفية تعلم أساسيات إدارة البيانات للطلاب."),
        ("How to Learn Salesforce Administration in 30 Days", "Free tutorial and study notes for students preparing for their CRM certification exam."),
        ("CRM Glossary: Pipeline, Funnel, and MQL Explained", "Glossary definition of common sales terms for marketing interns and university assignments."),
        ("10 Tips for Organizing Your CRM Data Cleanly", "A general educational blog post sharing 10 tips for better data hygiene in spreadsheets and CRM."),
        ("Ultimate Guide to B2B SaaS Metrics for Students", "University assignment and case study essay analyzing HubSpot and Salesforce historical growth."),
        ("تعلم أساسيات إدارة المبيعات والعملاء مجاناً", "دليل شامل للمبتدئين حول أهمية التسويق الرقمي ومقال تعريفي بدون التزام."),
        ("What is Revenue Operations? A Beginner's Guide", "Complete beginner's guide explaining the definition of RevOps and how companies structure teams."),
        ("Top 15 CRM Trends in 2026: Industry Report", "Annual analyst blog discussing AI trends across Salesforce, HubSpot, and Zoho ecosystems."),
        ("How to Build a Simple CRUD App Tutorial in React", "Coding tutorial showing developers how to learn React by building a demo CRM clone."),
        ("CRM Case Study Essay: History of Cloud Software", "Academic study notes covering how SaaS transformed enterprise software since 2005."),
        ("What is Lead Scoring? Definition and Examples", "Educational glossary article explaining what lead scoring means in B2B marketing textbooks."),
        ("Top 12 Sales Productivity Tips for 2026", "Read our weekly newsletter with 10 tips for time management and cold email templates."),
        ("مقال تعريفي: الفرق بين ERP و CRM للطلاب", "شرح نظري ومبسط لطلبة إدارة الأعمال حول ما هو نظام CRM وما هو نظام ERP."),
        ("Beginner's Tutorial: Importing CSV Files into HubSpot", "Step-by-step tutorial documentation explaining CSV column mapping."),
        ("Ultimate Guide to Customer Retention Formulas", "Educational article covering churn formula math and textbook definitions."),
        ("How to Learn SQL for Sales Analysts — Tutorial", "Free video tutorial teaching SELECT and JOIN queries for junior analysts."),
    ]
    for i, (title, body) in enumerate(edu_texts, start=46):
        signals.append(
            CandidateDocument(
                source_type="web_crawl",
                source_url=f"https://blog.academy.example/articles/edu-{i}",
                source_title=title,
                raw_text=body,
                author_hint=f"editor_{i}",
                published_at=_days_ago((i % 15) + 1),
                crawler_engine="benchmark_suite",
                engagement_count=5,
                ground_truth_buyer=False,
            )
        )

    # 64-78 (15 items): Vendor Promotional Posts & Ads
    promo_texts = [
        ("We just launched SuperCRM 2.0!", "We just launched our AI CRM! Check out our new platform and sign up today for 40% off your first year."),
        ("Introducing our new B2B Pipeline Platform", "Book a free demo with us today! Use code LAUNCH50 for a limited time offer on our CRM tool."),
        ("أطلقنا اليوم أقوى برنامج CRM عربي!", "أطلقنا اليوم منصتنا الجديدة مع خصم 50% للشركات! احجز عرضاً مجانياً معنا الآن."),
        ("Sponsored Post: Why Our CRM Beats Salesforce", "Sponsored post #ad — We built this tool to help sales teams close faster. Sign up now for 30% off!"),
        ("Check out our new HubSpot integration plugin", "We built this tool to help teams sync leads. Introducing our new chrome extension with a limited time offer."),
        ("إعلان ممول: خصم 30% على نظام إدارة المبيعات", "إعلان ممول — نقدم لكم خصم 30% لفترة محدودة! احجز عرضاً مجانياً معنا اليوم."),
        ("Black Friday CRM Deal — 60% Off Annual Plans", "Limited time offer! Sign up today for 60% off our all-in-one CRM suite. Book a free demo with us."),
        ("Show HN: We built a lightweight CRM for startups", "We just launched our new open-source CRM. Check out our platform and star us on GitHub!"),
        ("Introducing our AI Sales Assistant — Try Free", "Introducing our new product! Use code AI2026 discount and book a free demo with us."),
        ("Check out our CRM migration service!", "We built this tool to help agencies migrate faster. Sign up today for 25% off onboarding."),
        ("Sponsored Post: All-in-one ERP + CRM Bundle", "Sponsored post — upgrade your business with our limited time offer. Book a free demo with us."),
        ("أطلقنا اليوم أداة جديدة لتنظيم المبيعات", "خصم 40% لأول 100 مشترك! احجز عرضاً مجانياً معنا وجرب منصتنا."),
        ("We just launched SmartLead CRM on Product Hunt", "Check out our new tool on Product Hunt! Use code PH20 discount for 20% off."),
        ("Introducing our Zero-Config CRM for Freelancers", "We built this tool to help solo creators. Sign up now for 50% off."),
        ("Limited Time Offer: Switch to FastPipe CRM", "Sign up today for 35% off! Book a free demo with us and claim your discount."),
    ]
    for i, (title, body) in enumerate(promo_texts, start=64):
        signals.append(
            CandidateDocument(
                source_type="reddit",
                source_url=f"https://reddit.com/r/SaaS/comments/ad-{i}",
                source_title=title,
                raw_text=body,
                author_hint=f"vendor_promo_{i}",
                published_at=_days_ago((i % 10) + 1),
                crawler_engine="benchmark_suite",
                engagement_count=3,
                ground_truth_buyer=False,
            )
        )

    # 79-86 (8 items): Job Seekers (not buyers!)
    job_seeker_texts = [
        ("Open to work: Certified Salesforce Admin seeking roles", "Looking for a job as a Salesforce CRM administrator. My resume is ready, open to work remotely."),
        ("أبحث عن وظيفة مدير مبيعات بخبرة في CRM", "أبحث عن وظيفة في مجال المبيعات وإدارة العملاء، السيرة الذاتية مرفقة ولدي خبرة 5 سنوات في Zoho و HubSpot."),
        ("Looking for a job as RevOps Analyst", "Certified admin seeking roles in B2B SaaS. Open to work immediately, CV attached."),
        ("Hiring me? HubSpot specialist available for freelance", "Open to work! Looking for a job as a HubSpot implementation specialist. My resume highlights 4 years of migrations."),
        ("Seeking CRM Developer role — 6 years experience", "Looking for a job as a Salesforce and Python developer. Open to work full-time."),
        ("أبحث عن وظيفة مسؤول إدخال بيانات CRM", "خريج جديد أبحث عن وظيفة في شركة تقنية، السيرة الذاتية متاحة عند الطلب."),
        ("Certified Pipedrive Admin seeking roles", "Open to work! Certified admin seeking roles managing small business CRM pipelines."),
        ("Resume review requested: Sales Ops Intern", "Looking for a job as a junior sales operations analyst. My resume lists coursework in CRM analytics."),
    ]
    for i, (title, body) in enumerate(job_seeker_texts, start=79):
        signals.append(
            CandidateDocument(
                source_type="job_post",
                source_url=f"https://careers.forum.example/posts/js-{i}",
                source_title=title,
                raw_text=body,
                author_hint=f"candidate_{i}",
                published_at=_days_ago((i % 12) + 1),
                crawler_engine="benchmark_suite",
                engagement_count=2,
                ground_truth_buyer=False,
            )
        )

    # 87-93 (7 items): Stale / Outdated signals (> 120 days old — should NOT be treated as active buyers)
    stale_cases = [
        ("OldCorp Trading", "Looking for a Salesforce alternative back in early 2025", "We are looking for an alternative to Salesforce for our 30 reps this quarter.", 180),
        ("Legacy Retail LLC", "Can anyone recommend a CRM?", "Can anyone recommend a CRM for our team? Comparing pricing between HubSpot and Zoho.", 210),
        ("Archive Systems Inc", "Migrating off HubSpot soon", "We are migrating away from HubSpot due to renewal cost increases.", 155),
        ("شركة قديمة للخدمات", "نبحث عن بديل لـ Zoho CRM", "نبحث عن بديل لـ Zoho CRM لفريقنا ونحتاج عرض سعر.", 195),
        ("PastVenture Labs", "We need a new CRM this quarter", "We urgently need a new CRM platform for our 40 sales reps.", 165),
        ("Retro Logistics Co", "Comparing Pipedrive vs Salesforce pricing", "Comparing pricing between Pipedrive and Salesforce for 25 seats.", 240),
        ("Yesteryear Digital", "Switching from Dynamics 365", "Switching away from Dynamics 365 before contract renewal.", 140),
    ]
    for idx, (comp, title, body, age) in enumerate(stale_cases, start=87):
        signals.append(
            CandidateDocument(
                source_type="forum",
                source_url=f"https://archive.forum.example/t/stale-{idx}",
                source_title=title,
                raw_text=body,
                company_hint=comp,
                published_at=_days_ago(age),
                crawler_engine="benchmark_suite",
                engagement_count=6,
                ground_truth_buyer=False,
            )
        )

    # 94-100 (7 items): Off-topic / Generic casual chatter / Spam
    irrelevant_cases = [
        ("Coffee machine recommendations for home office", "Just moved into a new apartment and wondering which espresso machine makes the best latte."),
        ("Salesforce Tower light show tonight in SF", "Took a great photo of the skyline downtown near Salesforce Tower during sunset!"),
        ("Weekend football match discussion thread", "What a comeback in the second half! Best goal of the season by far."),
        ("طقس الرياض اليوم جميل جداً", "الأجواء رائعة هذا المساء ومناسبة للخروج مع العائلة في المنتزهات."),
        ("Reading a general book about sales psychology", "Finished chapter 3 of a classic sales book on the train today. Interesting historical stories."),
        ("Python 3.12 async performance benchmarks", "Ran some quick microbenchmarks comparing asyncio task groups vs thread pools."),
        ("Best mechanical keyboard switches for coding", "Trying to decide between tactile and linear switches for late-night programming."),
    ]
    for idx, (title, body) in enumerate(irrelevant_cases, start=94):
        signals.append(
            CandidateDocument(
                source_type="reddit",
                source_url=f"https://reddit.com/r/general/comments/off-{idx}",
                source_title=title,
                raw_text=body,
                author_hint=f"user_{idx}",
                published_at=_days_ago(2),
                crawler_engine="benchmark_suite",
                engagement_count=4,
                ground_truth_buyer=False,
            )
        )

    assert len(signals) == 100, f"Expected 100 benchmark signals, got {len(signals)}"
    return signals
