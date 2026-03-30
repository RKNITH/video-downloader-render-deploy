# VideoSnap 🎬

Download videos from YouTube, Instagram, TikTok, Facebook, Twitter, Vimeo and more.

---

## Run Locally

```bash
python -m venv venv
venv\Scripts\activate        # Windows
pip install -r requirements.txt
python app.py
```
Open http://localhost:5000

---

## Deploy on Render

1. Push this repo to GitHub
2. Go to render.com → New → Web Service → connect your repo
3. Render auto-reads `render.yaml` — just click **Deploy**

### Fix YouTube "bot" error on Render

YouTube blocks server IPs. Fix it with cookies:

**Step 1** — Install Chrome extension: **"Get cookies.txt LOCALLY"**

**Step 2** — Go to youtube.com (logged in) → click extension → Export → save as `cookies.txt`

**Step 3** — In Render dashboard:
- Go to your service → **Environment** tab
- Under **Secret Files** → Add secret file
  - Filename: `/etc/secrets/cookies.txt`
  - Contents: paste your cookies.txt content
- Under **Environment Variables** → Add
  - Key: `COOKIES_PATH`
  - Value: `/etc/secrets/cookies.txt`

**Step 4** → Redeploy

Cookies expire every few weeks — re-export when bot error appears again.

---

## Deploy on Vercel (limited)

Vercel has a 10s timeout on free tier — not ideal for video downloads.
Use Render instead (no timeout on any plan).
