# Deploying Wasl AI (وصل) to Fly.io + Connecting pgAdmin 4

This repository deploys **both the React frontend and FastAPI backend** as a single Fly.io app (`Dockerfile` + `fly.toml`), eliminating CORS issues and minimizing Fly.io hosting cost.

---

## 1. Important Note About PostgreSQL & pgAdmin 4

A cloud container on Fly.io **cannot** connect to `localhost:5432` on your personal laptop. Instead:
1. Create your PostgreSQL database on **Fly.io** (or a cloud Postgres provider like Neon / Supabase).
2. Connect **pgAdmin 4** on your laptop directly to that Fly Postgres database via a secure Fly tunnel!

---

## 2. Step-by-Step Fly.io Deployment

### Step 1: Install Fly CLI & Sign In
```powershell
powershell -Command "iwr https://fly.io/install.ps1 -useb | iex"
fly auth login
```

### Step 2: Launch the App & Create Fly PostgreSQL
From the repository root (`wasel_fullpor`):
```powershell
fly launch --copy-config --no-deploy
```
*(Choose a unique app name if `wasl-ai` is taken, and confirm creating a Fly Postgres database when prompted—or create it manually:)*
```powershell
fly postgres create --name wasl-db --region fra
fly postgres attach wasl-db
```
`fly postgres attach` automatically injects `DATABASE_URL` into your Fly app secrets! On first startup, FastAPI automatically executes `backend/db/schema.sql` (creating all tables, ENUMs, triggers, `dispense_prescription_atomic`, and demo records) if `clinics` does not exist yet.

### Step 3: Set Your API Keys as Fly Secrets
```powershell
fly secrets set `
  GEMINI_API_KEY="YOUR_GEMINI_KEY" `
  GROQ_API_KEY="YOUR_GROQ_KEY" `
  AUTH_SECRET_KEY="CHANGE_TO_A_LONG_RANDOM_SECRET"
```

### Step 4: Deploy
```powershell
fly deploy
```
Once deployed, open `https://<your-app-name>.fly.dev` and `https://<your-app-name>.fly.dev/health`!

---

## 3. Connect pgAdmin 4 to Your Fly.io Database

To inspect or edit your cloud `wasel` tables in **pgAdmin 4**:
1. Run a local proxy tunnel in PowerShell:
   ```powershell
   fly proxy 15432:5432 -a wasl-db
   ```
2. In **pgAdmin 4**:
   - **Host:** `localhost`
   - **Port:** `15432`
   - **Username / Password / Database:** use the credentials printed when `fly postgres create` / `fly postgres attach` ran.

---

## 4. Auto-Deploy From GitHub (`princedarkness369/wasl_ai`)

You can connect your GitHub repository directly in the **Fly.io Dashboard** (or generate a deploy token with `fly tokens create deploy` and add it as `FLY_API_TOKEN` in GitHub Secrets).
