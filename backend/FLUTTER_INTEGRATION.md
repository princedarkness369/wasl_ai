# Wasl AI (وصل) — PostgreSQL (`wasel`) & Flutter Integration Guide

## 1. Your `wasel` Database in pgAdmin 4

Your PostgreSQL schema (`backend/db/schema.sql`, compliant with Jordan Personal Data Protection Law No. 24 of 2023) is 1:1 integrated with the FastAPI backend:
- `clinics`, `doctors`, `pharmacies`, `pharmacists`
- `patients` (`national_id_hash`, `pin_4digit_hash`, `phone_e164`, `preferred_channel`, `confirmed_allergies`, `chronic_conditions`)
- `jfda_medications` (auto-seeded from `data/artifacts/jfda_who_formulary.json` on first startup)
- `consultations` (`consent_recorded=TRUE`, `audio_purged_ram=TRUE`, `deidentified_transcript`, SOAP, `icd11_codes`, `negated_findings`, `low_confidence_flags`)
- `clinical_safety_alerts`, `prescriptions` (`jwt_jti`, `dispense_code_hash`), `prescription_items`
- `audit_logs` (strictly append-only with your immutability trigger)
- `dispense_prescription_atomic(p_prescription_id, p_pharmacist_id)` PostgreSQL stored function (invoked directly by `POST /api/v1/rx/redeem`!)

## 2. Configure & Run the FastAPI Backend

```powershell
cd backend
copy .env.example .env
# Edit .env: set your pgAdmin PostgreSQL password in DATABASE_URL, GEMINI_API_KEY, and GROQ_API_KEY
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

- Interactive Swagger Docs: `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/health`

On first startup, if `clinics` is empty, FastAPI automatically seeds `jfda_medications` and demo records:
- **Doctor:** `doctor@wasl.jo` / `wasl2026` (`doctor_id`: `22222222-2222-2222-2222-222222222222`)
- **Pharmacist:** `pharmacist@wasl.jo` / `wasl2026` (`pharmacist_id`: `44444444-4444-4444-4444-444444444444`)
- **Patient:** `+962791234567` (or `0791234567`) / PIN `1234` (`patient_id`: `55555555-5555-5555-5555-555555555501`)

## 3. Connecting Your Flutter App

| Flutter Target | Base URL |
|---|---|
| Android Emulator | `http://10.0.2.2:8000` |
| iOS Simulator / Desktop | `http://127.0.0.1:8000` |
| Physical Device (LAN) | `http://<YOUR_PC_LAN_IP>:8000` |

### Key Endpoints for Flutter

1. **Login** (`POST /api/v1/auth/login`)
   - Doctor/Pharmacist: `{"role": "doctor", "identifier": "doctor@wasl.jo", "password": "wasl2026"}`
   - Patient: `{"role": "patient", "identifier": "0791234567", "password": "1234"}`
2. **Patients & Consultations**
   - `GET /api/v1/patients` | `POST /api/v1/patients`
   - `GET /api/v1/consultations` | `GET /api/v1/consultations/{consultation_id}`
3. **Audio -> Whisper -> RAM Purge -> Gemini 2.5 Flash SOAP/ICD-11**
   - `POST /api/v1/ai/transcribe-and-analyze` (`multipart/form-data`: `patient_id`, `doctor_id`, `consent_recorded=true`, `audio`)
   - `POST /api/v1/ai/analyze-text` (JSON text fallback)
4. **Issue Digital Rx** (`POST /api/v1/rx/issue`)
   - Returns `prescription_id`, `dispense_code` (6-digit, sent via Twilio & hashed in DB), `jwt_token` (RS256), `qr_payload`, `items`, `safety_alerts`.
5. **Pharmacist Verify & Atomic Dispense**
   - `POST /api/v1/rx/verify` (`{"dispense_code": "..."}` or `{"jwt_token": "..."}`)
   - `POST /api/v1/rx/redeem` (`{"pharmacist_id": "...", "dispense_code": "..."}` -> calls PostgreSQL `dispense_prescription_atomic()`)
6. **Patient Prescriptions & Voice Guidance**
   - `GET /api/v1/rx/by-patient/{patient_id}`
   - `GET /api/v1/rx/{prescription_id}/voice-guidance` (`audio/mpeg` MP3 stream, or `?format=text`)
