# Wasl AI (وصل)

**Ambient Clinical Co-Pilot & Single-Use Digital Prescription Platform**  
Digital Transformation Hackathon 2026 — Aqaba (Track 02: Health Tech)

Wasl AI bridges private clinics, patients, and community pharmacies in Jordan by turning live doctor-patient consultations (code-switched Jordanian Arabic and English medical terms) into structured clinical notes and single-use digital prescriptions—without requiring patients or pharmacists to install a mobile app.

---

## Problem Statement

Private clinics outside national EHR networks face three core bottlenecks:

1. **Documentation Burden:** Physicians spend a significant portion of each visit writing notes and prescriptions manually, reducing patient focus.
2. **Medication & Interaction Risk:** Relying on memory alone for dosing, allergies, and drug-drug interactions increases prescribing risk.
3. **Last-Mile Dispensing & Adherence Gaps:** Handwritten prescriptions are prone to misreading or loss, and elderly or chronic-care patients often struggle to follow written dosing instructions.

## Core Workflow (4 Steps)

1. **Ephemeral Ambient Documentation:** With explicit patient consent, the system captures live clinic audio, processes it in memory (no raw audio persistence; RAM buffer zeroed via `SecureAudioBuffer`), and redacts PII before LLM processing.
2. **Constrained Clinical Decision Support (CDS):** Generates a structured SOAP note linked to WHO ICD-11 codes, preserves clinical negations (e.g., denying penicillin allergy), and validates medications against JFDA and WHO Essential Medicines lists.
3. **Human-in-the-Loop Approval:** Displays a focused review card on the doctor's dashboard for quick verification and one-click approval. The physician retains full clinical authority.
4. **Omnichannel Single-Use Prescription:** Delivers a signed RS256 JWT QR link via WhatsApp (with Arabic TTS dosing guidance) or an SMS fallback containing a 6-digit single-use dispense code. Scanning or entering the code atomically transitions the prescription state from `ACTIVE` to `DISPENSED`.

---

## Repository Structure

```text
wasel_fullpor/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── ai_pipeline.py          # Async Whisper STT -> RAM purge -> Gemini 2.5 Flash
│   │   ├── config.py               # Environment & settings loader
│   │   ├── database.py             # SQLAlchemy models & PostgreSQL connection
│   │   ├── formulary.py            # JFDA/WHO validator, DDI/allergy checker, dialect map
│   │   ├── main.py                 # FastAPI server (Auth, Phase 2 AI, Phase 4 Rx)
│   │   ├── privacy.py              # RAM audio zeroing + Jordanian/Arabic PII redactor
│   │   ├── schemas.py              # Strict Pydantic v2 JSON schemas
│   │   └── security_rx.py          # RS256 JWT, 6-digit code, atomic DB, audit log, Twilio, gTTS
│   ├── data/artifacts/
│   │   ├── ensemble_config.json    # Clinical classification ensemble config
│   │   ├── jfda_who_formulary.json # Cleaned JFDA & WHO EML formulary
│   │   ├── jordanian_dialect_map.json # Jordanian Arabic to clinical mapping
│   │   └── phase3_benchmark_report.json # Evaluation benchmark results
│   ├── db/schema.sql               # PostgreSQL database schema (Jordan PDPL No. 24/2023)
│   ├── keys/                       # RS256 key directory (private keys excluded via .gitignore)
│   ├── model/                      # Local model artifacts
│   ├── scripts/evaluate_wasl.py    # Phase 3 benchmark & 5 Jordanian clinic test cases
│   ├── tests/test_backend.py       # Unit & FastAPI TestClient suite
│   ├── .env.example                # Environment variables template
│   ├── FLUTTER_INTEGRATION.md      # Mobile integration guide
│   └── requirements.txt            # Python dependencies
├── frontend/project/               # React + TypeScript (Vite) web application
│   ├── .env.example
│   ├── index.html
│   ├── package.json
│   └── src/
│       ├── components/             # Reusable UI primitives, AppShell, ThemeLangControls
│       ├── lib/                    # API client, i18n (EN/AR), preferences (Light/Dark), utils
│       ├── pages/                  # Login/SignUp, Dashboard, NewConsultation, ClinicalReview, DigitalPrescription, PharmacistPortal, PatientView
│       ├── App.tsx
│       ├── main.tsx
│       └── types.ts
├── .gitignore
└── README.md
```

---

## Quick Start

### 1. Database Setup (PostgreSQL / pgAdmin 4)

1. In **pgAdmin 4**, create a PostgreSQL database named `wasel`.
2. Run [`backend/db/schema.sql`](backend/db/schema.sql) in the Query Tool on `wasel`.

### 2. Backend (FastAPI)

```powershell
cd backend
copy .env.example .env
# Edit .env with your PostgreSQL credentials (DATABASE_URL), GROQ_API_KEY, and GEMINI_API_KEY
pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

- Health Check: `http://localhost:8000/health`
- Swagger API Docs: `http://localhost:8000/docs`

### 3. Frontend (React + Vite + TypeScript)

```powershell
cd frontend\project
npm install
npm run dev -- --open
```

---

## Key Features & Compliance

- **Bilingual & Theme-Adaptive UI:** Instant **Arabic (`RTL`) / English (`LTR`)** and **Light / Dark** clinical theme toggles across all screens.
- **Multi-Method Authentication:** Supports Sign In and Sign Up across **Clinician**, **Pharmacist**, and **Patient** roles via Phone Number + PIN/Password or Username/Email + Password.
- **Live Microphone Capture:** Real `MediaRecorder` + Web Audio `AnalyserNode` waveform capturing audio to RAM only and sending to Whisper STT (`POST /api/v1/ai/transcribe`), followed by structured SOAP/ICD-11 extraction (`POST /api/v1/ai/analyze-text`).
- **Jordan PDPL No. 24/2023 Alignment:** Hashed National IDs (`national_id_hash`), hashed 6-digit dispense codes (`dispense_code_hash`), immutable append-only `audit_logs` trigger, and PostgreSQL `dispense_prescription_atomic()` lock preventing double dispensing.

## Verification

```powershell
# Backend tests & Phase 3 benchmark
python backend\tests\test_backend.py
python backend\scripts\evaluate_wasl.py

# Frontend checks
cd frontend\project
npm run typecheck
npm run lint
npm run build
```
