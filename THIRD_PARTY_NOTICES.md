# Third-Party Notices

This project incorporates conceptual design inspiration from the following open-source repositories.
No Reddit scraping code was copied or adapted from any third-party project.

---

## 1. Subreach (`niihhhall/subreach`)
- **Source:** https://github.com/niihhhall/subreach
- **Commit:** `03ab3d0`
- **Referenced file:** `reddit_outreach/agents/qualification.py`
- **Scope used:** Conceptual design inspiration for `poster_role` (`asker` / `advice` / `vendor` / `unclear`) and `is_prospect` buyer-role qualification in `backend/app/agents/qualification_agent.py`.
- **License:** MIT License (`Copyright (c) 2026 Subreach`)

```text
MIT License

Copyright (c) 2026 Subreach

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 2. LeadRadar (`frankdotdev/LeadRadar`)
- **Source:** https://github.com/frankdotdev/LeadRadar
- **Commit:** `3b1675d`
- **Scope used:** Conceptual design inspiration for cheap pre-filtering before invoking the LLM qualification judge (`backend/app/agents/qualification_agent.py`).
- **License:** MIT License (`Copyright (c) 2026 Frank Oge (Hackverse Technologies)`)

```text
MIT License

Copyright (c) 2026 Frank Oge (Hackverse Technologies)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 3. OpenOutFind (`eracle/OpenOutFind`)
- **Source:** https://github.com/eracle/OpenOutFind
- **Commit:** `1fd0370`
- **Scope used:** Conceptual design inspiration for search query learning via multi-armed bandit / Thompson sampling (`backend/app/search/query_learner.py`). No source code copied.
- **License:** Apache License 2.0 (https://www.apache.org/licenses/LICENSE-2.0)

---

## 4. LeadForge (`AbdulrahmanAmer/leadforge`)
- **Source:** https://github.com/AbdulrahmanAmer/leadforge
- **Commit:** `4506fbd`
- **Scope used:** Conceptual design inspiration for `robots.txt` compliance and deduplication hygiene (`backend/app/agents/crawlers.py`).
- **License:** MIT License (`Copyright (c) 2026 Striker & partner (internal tool)`)

```text
MIT License

Copyright (c) 2026 Striker & partner (internal tool)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 5. ProspectFinder (`pluggedspace/ProspectFinder`)
- **Source:** https://github.com/pluggedspace/ProspectFinder
- **Commit:** `e323705`
- **Scope used:** Conceptual design inspiration for a pluggable `SearchProvider` abstraction with primary and fallback providers (`backend/app/search/providers.py`). No source code copied.
- **License:** Apache License 2.0 (https://www.apache.org/licenses/LICENSE-2.0)
