"""End-to-end backend tests for Wasl AI (PDPL No. 24/2023 PostgreSQL schema + FastAPI)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DIR.name}/test_wasel.db"
os.environ["RX_PRIVATE_KEY_PATH"] = f"{_TMP_DIR.name}/rx_private.pem"
os.environ["RX_PUBLIC_KEY_PATH"] = f"{_TMP_DIR.name}/rx_public.pem"

from fastapi.testclient import TestClient  # noqa: E402

from app.config import normalize_database_url  # noqa: E402
from app.database import (  # noqa: E402
    DEMO_DOCTOR_ID,
    DEMO_PATIENT_2_ID,
    DEMO_PATIENT_4_ID,
    DEMO_PHARMACIST_ID,
    dispose_database,
    init_db,
)
from app.main import app  # noqa: E402
from app.privacy import JordanianPIIRedactor, SecureAudioBuffer  # noqa: E402


class TestWaslBackend(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_db(seed=True)
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        dispose_database()
        _TMP_DIR.cleanup()

    def test_01_health_and_three_role_auth(self) -> None:
        self.assertEqual(
            normalize_database_url("postgres://user:pass@host:5432/wasel"),
            "postgresql+psycopg2://user:pass@host:5432/wasel",
        )
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "ok")
        self.assertTrue(body["database_connected"])

        doc_login = self.client.post(
            "/api/v1/auth/login",
            json={"role": "doctor", "identifier": "doctor@wasl.jo", "password": "wasl2026"},
        )
        self.assertEqual(doc_login.status_code, 200)
        self.assertEqual(doc_login.json()["user"]["role"], "doctor")

        pharm_login = self.client.post(
            "/api/v1/auth/login",
            json={"role": "pharmacist", "identifier": "pharmacist@wasl.jo", "password": "wasl2026"},
        )
        self.assertEqual(pharm_login.status_code, 200)
        self.assertEqual(pharm_login.json()["user"]["role"], "pharmacist")

        pat_login = self.client.post(
            "/api/v1/auth/login",
            json={"role": "patient", "identifier": "0791234567", "password": "1234", "login_method": "phone"},
        )
        self.assertEqual(pat_login.status_code, 200)
        self.assertEqual(pat_login.json()["user"]["role"], "patient")

        pat_name_login = self.client.post(
            "/api/v1/auth/login",
            json={"role": "patient", "identifier": "أحمد محمود الخطيب", "password": "1234", "login_method": "email_username"},
        )
        self.assertEqual(pat_name_login.status_code, 200)
        self.assertEqual(pat_name_login.json()["user"]["role"], "patient")

        reg_resp = self.client.post(
            "/api/v1/auth/register",
            json={
                "role": "doctor",
                "full_name": "Dr. Tariq Al-Masri",
                "email": "tariq@wasl.jo",
                "phone": "0795550001",
                "password": "securePassword123",
                "facility_name": "Amman Care Clinic",
                "specialty": "Internal Medicine",
            },
        )
        self.assertEqual(reg_resp.status_code, 201)
        self.assertEqual(reg_resp.json()["user"]["email"], "tariq@wasl.jo")

        new_login = self.client.post(
            "/api/v1/auth/login",
            json={"role": "doctor", "identifier": "tariq@wasl.jo", "password": "securePassword123"},
        )
        self.assertEqual(new_login.status_code, 200)

        doc_phone_login = self.client.post(
            "/api/v1/auth/login",
            json={"role": "doctor", "identifier": "0795550001", "password": "securePassword123", "login_method": "phone"},
        )
        self.assertEqual(doc_phone_login.status_code, 200)

    def test_02_privacy_ram_zeroing_and_pii_redactor(self) -> None:
        buf = bytearray(b"SECRET_PATIENT_VOICE_SAMPLE_BYTES")
        with SecureAudioBuffer(buf) as secure_buf:
            self.assertEqual(secure_buf.size, len(b"SECRET_PATIENT_VOICE_SAMPLE_BYTES"))
        self.assertTrue(secure_buf.is_zeroed)
        self.assertEqual(secure_buf.size, 0)

        text = "اسمي خالد منصور، رقمي الوطني 9861204571، موبايلي ٠٧٩١٢٣٤٥٦٧، وأعاني من صداع."
        res = JordanianPIIRedactor.redact(text)
        self.assertGreaterEqual(res.redaction_count, 3)
        self.assertNotIn("9861204571", res.redacted_text)
        self.assertNotIn("0791234567", res.redacted_text)

    def test_03_formulary_allergy_and_ddi(self) -> None:
        resp = self.client.post(
            "/api/v1/formulary/validate",
            json={
                "medications": [
                    {
                        "name": "Augmentin 1000 mg",
                        "dosage": "1000 mg",
                        "frequency": "مرتين يومياً",
                        "duration": "7 أيام",
                    },
                    {
                        "name": "Paracetamol",
                        "dosage": "1000 mg",
                        "frequency": "3 مرات",
                        "duration": "5 أيام",
                    },
                ],
                "confirmed_allergies": ["البنسلين"],
                "chronic_conditions": ["يتناول Warfarin"],
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["has_critical_alert"])
        alert_types = {w["alert_type"] for w in data["safety_alerts"]}
        self.assertIn("ALLERGY_CONFLICT", alert_types)
        self.assertIn("DRUG_INTERACTION", alert_types)

    def test_04_strict_stt_soap_errors_and_rx_lifecycle(self) -> None:
        # Strict mode: missing GROQ_API_KEY / GEMINI_API_KEY returns 503, never fake 200 OK
        strict_stt = self.client.post(
            "/api/v1/ai/transcribe",
            files={"audio": ("clinic.webm", b"WEBM_BYTES", "audio/webm")},
        )
        self.assertEqual(strict_stt.status_code, 503)

        strict_llm = self.client.post(
            "/api/v1/ai/analyze-text",
            json={
                "patient_id": str(DEMO_PATIENT_4_ID),
                "doctor_id": str(DEMO_DOCTOR_ID),
                "consent_recorded": True,
                "transcript_text": "Patient reports chest tightness and wheezing.",
            },
        )
        self.assertEqual(strict_llm.status_code, 503)

        from app.ai_pipeline import WaslAIPipeline
        from app.main import pipeline
        from app.schemas import TranscriptSegment

        async def _fake_stt(buf, filename="recording.webm", language=None):
            buf.zero()
            return (
                "My phone is 0798765432. I have chest tightness and wheezing at night.",
                [TranscriptSegment(start_sec=0.0, end_sec=3.2, text="I have chest tightness and wheezing at night.")],
                "groq/whisper-large-v3",
                buf.is_zeroed,
            )

        async def _fake_soap(raw_transcript, patient_context=None, allow_fallback=False):
            return await WaslAIPipeline.structure_clinical_note(
                pipeline, raw_transcript, patient_context, allow_fallback=True
            )

        with patch.object(pipeline, "transcribe_audio_bytes", side_effect=_fake_stt), patch.object(
            pipeline, "structure_clinical_note", side_effect=_fake_soap
        ):
            stt_resp = self.client.post(
                "/api/v1/ai/transcribe",
                files={"audio": ("clinic.webm", b"WEBM_AUDIO_BYTES", "audio/webm")},
            )
            self.assertEqual(stt_resp.status_code, 200)
            self.assertTrue(stt_resp.json()["audio_purged_ram"])
            self.assertEqual(stt_resp.json()["pii_redaction_count"], 1)

            text_resp = self.client.post(
                "/api/v1/ai/analyze-text",
                json={
                    "patient_id": str(DEMO_PATIENT_4_ID),
                    "doctor_id": str(DEMO_DOCTOR_ID),
                    "consent_recorded": True,
                    "transcript_text": "رقمي 0798765432، عندي صدري بكتم بالليل وصفير بالصدر وكحة ناشفة.",
                },
            )
            self.assertEqual(text_resp.status_code, 200)
            consult_id = text_resp.json()["consultation_id"]
            self.assertEqual(text_resp.json()["pii_redaction_count"], 1)

        issue_resp = self.client.post(
            "/api/v1/rx/issue",
            json={
                "consultation_id": consult_id,
                "doctor_id": str(DEMO_DOCTOR_ID),
                "medications": [
                    {
                        "name": "Ventolin",
                        "dosage": "100 mcg/puff",
                        "frequency": "بختان عند اللزوم",
                        "duration": "30 يوماً",
                        "arabic_instructions": "يرجّ البخاخ جيداً قبل الاستعمال.",
                    }
                ],
                "notify_patient": True,
            },
        )
        self.assertEqual(issue_resp.status_code, 200)
        rx_data = issue_resp.json()
        rx_id = rx_data["prescription_id"]
        dispense_code = rx_data["dispense_code"]
        jwt_token = rx_data["jwt_token"]
        self.assertEqual(len(dispense_code), 6)
        self.assertTrue(rx_data["notification_result"]["simulated"])

        verify_resp = self.client.post("/api/v1/rx/verify", json={"jwt_token": jwt_token})
        self.assertEqual(verify_resp.status_code, 200)
        self.assertTrue(verify_resp.json()["valid"])
        self.assertTrue(verify_resp.json()["signature_verified"])

        voice_resp = self.client.get(f"/api/v1/rx/{rx_id}/voice-guidance?format=text")
        self.assertEqual(voice_resp.status_code, 200)
        self.assertIn("Salbutamol", voice_resp.json()["script_ar"])

        doc_rx_resp = self.client.get(f"/api/v1/rx/by-doctor/{DEMO_DOCTOR_ID}")
        self.assertEqual(doc_rx_resp.status_code, 200)
        self.assertTrue(any(r["prescription_id"] == rx_id for r in doc_rx_resp.json()))

        redeem_1 = self.client.post(
            "/api/v1/rx/redeem",
            json={"pharmacist_id": str(DEMO_PHARMACIST_ID), "dispense_code": dispense_code},
        )
        self.assertEqual(redeem_1.status_code, 200)
        self.assertTrue(redeem_1.json()["success"])

        redeem_2 = self.client.post(
            "/api/v1/rx/redeem",
            json={"pharmacist_id": str(DEMO_PHARMACIST_ID), "dispense_code": dispense_code},
        )
        self.assertEqual(redeem_2.status_code, 200)
        self.assertFalse(redeem_2.json()["success"])
        self.assertEqual(redeem_2.json()["status"], "DISPENSED")

        logs_resp = self.client.get("/api/v1/audit-logs?limit=15")
        self.assertEqual(logs_resp.status_code, 200)
        events = [row["event_type"] for row in logs_resp.json()]
        self.assertIn("PRESCRIPTION_ISSUED", events)
        self.assertIn("PRESCRIPTION_DISPENSED", events)
        self.assertIn("PRESCRIPTION_DISPENSE_REJECTED_ALREADY_DISPENSED", events)


if __name__ == "__main__":
    unittest.main(verbosity=2)
