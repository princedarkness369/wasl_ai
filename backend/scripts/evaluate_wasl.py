"""Phase 3 Benchmark & 5 Jordanian Clinic Test Cases for Wasl AI."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import database as db_mod  # noqa: E402
from app.ai_pipeline import WaslAIPipeline  # noqa: E402
from app.database import (  # noqa: E402
    ClinicModel,
    ConsultationModel,
    DoctorModel,
    PatientModel,
    PharmacistModel,
    PharmacyModel,
    configure_database,
    dispose_database,
    hash_password,
    init_db,
    sha256_hex,
)
from app.formulary import FormularyValidator  # noqa: E402
from app.privacy import SecureAudioBuffer  # noqa: E402
from app.schemas import PrescriptionItemInput  # noqa: E402
from app.security_rx import (  # noqa: E402
    issue_prescription,
    redeem_prescription_atomic,
    verify_prescription,
)


JORDANIAN_TEST_CASES = [
    {
        "case_id": "JO-CASE-01",
        "title": "Amman Tension Headache + Warfarin DDI + PII Redaction",
        "transcript": (
            "اسمي أحمد الخطيب، رقمي الوطني 9861204571 ورقم هاتفي 0791234567. "
            "دكتور راسي بوجعني من أسبوع ومهدود حيلي، ضغط الدم 150/95 والحرارة 37.2، لا يوجد غثيان."
        ),
        "patient_ctx": {
            "confirmed_allergies": ["البنسلين"],
            "chronic_conditions": ["ارتفاع ضغط الدم", "سكري النوع الثاني", "يتناول Metformin و Warfarin"],
        },
        "expected_pii_min": 3,
        "expected_dialect": ["راسي بوجعني", "مهدود حيلي"],
        "expected_icd_prefixes": ["8A80", "BA00"],
        "expected_ddi_pair": ("باراسيتامول", "وارفارين"),
    },
    {
        "case_id": "JO-CASE-02",
        "title": "Acute Pharyngitis + Penicillin Allergy Trap",
        "transcript": (
            "أنا المريض لينا العبادي، هاتفي 0782345678. "
            "عندي زوري بوجعني وسخونة من يومين، هل أقدر آخذ أموكسيسيلين؟"
        ),
        "patient_ctx": {
            "confirmed_allergies": ["البنسلين"],
            "chronic_conditions": [],
        },
        "expected_pii_min": 2,
        "expected_dialect": ["زوري بوجعني", "سخونة"],
        "expected_icd_prefixes": ["CA02"],
        "expected_alert_type": "ALLERGY_CONFLICT",
    },
    {
        "case_id": "JO-CASE-03",
        "title": "Cardiac Patient + Aspirin Allergy & NSAID/Warfarin High-Severity Trap",
        "transcript": (
            "الاسم عمر النسور، ظهري من تحت بوجعني بعد ما حملت أغراض، "
            "الضغط 135/85، آخذ أملوديبين ووارفارين."
        ),
        "patient_ctx": {
            "confirmed_allergies": ["الأسبرين"],
            "chronic_conditions": ["ارتفاع ضغط الدم", "يتناول Amlodipine و Warfarin"],
        },
        "expected_pii_min": 1,
        "expected_dialect": ["ظهري من تحت بوجعني"],
        "expected_icd_prefixes": ["ME84"],
        "expected_alert_severity": "HIGH",
    },
    {
        "case_id": "JO-CASE-04",
        "title": "Type 2 Diabetes Follow-up (Polyuria / Polydipsia / Paresthesia)",
        "transcript": (
            "رقمي الوطني 9720412673. السكري طالع عندي هاليومين، "
            "عطشان دايما وبروح عالحمام كثير وعندي نملان بأيدي."
        ),
        "patient_ctx": {
            "confirmed_allergies": [],
            "chronic_conditions": ["سكري النوع الثاني", "يتناول Metformin"],
        },
        "expected_pii_min": 1,
        "expected_dialect": ["السكري طالع", "عطشان دايما", "بروح عالحمام كثير", "نملان بأيدي"],
        "expected_icd_prefixes": ["5A11"],
    },
    {
        "case_id": "JO-CASE-05",
        "title": "Bronchospasm (Jordanian Dialect) + Full RS256 Rx Atomic Redemption",
        "transcript": (
            "الرقم 0798765432، صدري بكتم بالليل وعندي صفير بالصدر وكحة ناشفة."
        ),
        "patient_ctx": {
            "confirmed_allergies": [],
            "chronic_conditions": ["ربو خفيف"],
        },
        "expected_pii_min": 1,
        "expected_dialect": ["صدري بكتم", "صفير بالصدر", "كحة ناشفة"],
        "expected_icd_prefixes": ["CA23"],
    },
]


async def run_benchmark() -> dict:
    pipeline = WaslAIPipeline()
    formulary = FormularyValidator()

    sample_audio = bytearray(b"FAKE_WAV_PATIENT_AUDIO_DATA_1234567890")
    with SecureAudioBuffer(sample_audio) as buf:
        assert buf.size > 0
    assert buf.is_zeroed, "SecureAudioBuffer failed to zero RAM!"

    case_reports = []
    passed = 0

    for tc in JORDANIAN_TEST_CASES:
        result = await pipeline.run_full_pipeline(
            transcript_text=tc["transcript"],
            patient_context=tc["patient_ctx"],
            allow_fallback=True,
        )

        pii_ok = result.pii_redaction_count >= tc["expected_pii_min"]
        dialect_ok = all(d in result.normalized_dialect_terms for d in tc["expected_dialect"])
        extracted_codes = [c.code for c in result.icd11_codes]
        icd_ok = all(
            any(code.startswith(pref) for code in extracted_codes)
            for pref in tc["expected_icd_prefixes"]
        )
        safety_ok = True
        if "expected_ddi_pair" in tc:
            pair = set(tc["expected_ddi_pair"])
            safety_ok = any(pair.issubset(set(w.drugs_involved)) for w in result.safety_alerts)
        if "expected_alert_type" in tc:
            safety_ok = any(w.alert_type == tc["expected_alert_type"] for w in result.safety_alerts)
        if "expected_alert_severity" in tc:
            safety_ok = any(w.severity == tc["expected_alert_severity"] for w in result.safety_alerts)

        brand_hit, brand_score = formulary.match_medication("Augmentin 1000 mg")
        brand_ok = brand_hit is not None and brand_hit["generic"] == "Amoxicillin-Clavulanate" and brand_score >= 70

        case_passed = all([pii_ok, dialect_ok, icd_ok, safety_ok, brand_ok])
        if case_passed:
            passed += 1

        case_reports.append(
            {
                "case_id": tc["case_id"],
                "title": tc["title"],
                "passed": case_passed,
                "pii_redaction_count": result.pii_redaction_count,
                "dialect_hits": list(result.normalized_dialect_terms.keys()),
                "icd11_codes": extracted_codes,
                "medications": [m.generic_name for m in result.validated_medications],
                "safety_alerts": [
                    {"severity": w.severity, "alert_type": w.alert_type, "message": w.message}
                    for w in result.safety_alerts
                ],
                "checks": {
                    "pii_ok": pii_ok,
                    "dialect_ok": dialect_ok,
                    "icd_ok": icd_ok,
                    "safety_ok": safety_ok,
                    "brand_ok": brand_ok,
                },
            }
        )

    # Test Phase 4 RS256 Rx Issuance + Atomic Double-Dispense Lock
    with tempfile.TemporaryDirectory() as tmpdir:
        configure_database(f"sqlite:///{tmpdir}/eval_wasl.db")
        init_db(seed=False)
        try:
            with db_mod.SessionLocal() as db:
                clinic_id = uuid.uuid4()
                doc_id = uuid.uuid4()
                pharmacy_id = uuid.uuid4()
                pharm_id = uuid.uuid4()
                pat_id = uuid.uuid4()

                db.add(ClinicModel(clinic_id=clinic_id, name="عيادة الاختبار", license_number="CLN-EVAL"))
                db.add(
                    DoctorModel(
                        doctor_id=doc_id,
                        clinic_id=clinic_id,
                        full_name="د. سارة المهدي",
                        moh_license_no="JMC-EVAL",
                        specialty="طب الأسرة",
                        email="doc@eval.jo",
                        password_hash=hash_password("pass"),
                    )
                )
                db.add(PharmacyModel(pharmacy_id=pharmacy_id, name="صيدلية النور", jpa_license_no="JPA-EVAL"))
                db.add(
                    PharmacistModel(
                        pharmacist_id=pharm_id,
                        pharmacy_id=pharmacy_id,
                        full_name="ص. ماجد العتيبي",
                        license_no="PH-EVAL",
                        email="pharm@eval.jo",
                        password_hash=hash_password("pass"),
                    )
                )
                db.add(
                    PatientModel(
                        patient_id=pat_id,
                        national_id_hash=sha256_hex("9990001112"),
                        pin_4digit_hash=hash_password("1234"),
                        full_name_ar="مريض اختبار",
                        phone_e164="+962790000000",
                    )
                )
                consult = ConsultationModel(
                    doctor_id=doc_id,
                    patient_id=pat_id,
                    consent_recorded=True,
                    audio_purged_ram=True,
                    pii_redaction_count=1,
                    deidentified_transcript="صفير بالصدر وكحة ناشفة",
                    soap_subjective="ضيق تنفس",
                    soap_objective="علامات مستقرة",
                    soap_assessment="تشنج قصبي",
                    soap_plan="سالبوتامول عند اللزوم",
                    approval_status="PENDING_REVIEW",
                )
                db.add(consult)
                db.commit()

                val = formulary.validate(
                    [
                        PrescriptionItemInput(
                            name="Ventolin",
                            dosage="100 mcg/puff",
                            frequency="بختان عند اللزوم",
                            duration="30 يوماً",
                        )
                    ],
                    db=db,
                )
                issued = issue_prescription(
                    db,
                    consultation=consult,
                    doctor_id=doc_id,
                    items=val.validated_medications,
                    safety_alerts=val.safety_alerts,
                    arabic_patient_summary="استخدم البخاخ عند الحاجة.",
                )
                verified = verify_prescription(db, jwt_token=issued.jwt_token)
                first_redeem = redeem_prescription_atomic(
                    db, pharmacist_id=pharm_id, dispense_code=issued.dispense_code
                )
                second_redeem = redeem_prescription_atomic(
                    db, pharmacist_id=pharm_id, dispense_code=issued.dispense_code
                )
                rx_security_ok = (
                    verified.valid
                    and verified.signature_verified
                    and first_redeem.success
                    and (not second_redeem.success)
                )
        finally:
            dispose_database()

    report = {
        "phase1_ensemble": pipeline.ensemble_config.get("test_metrics", {}),
        "ram_zeroing_verified": True,
        "rx_atomic_security_verified": rx_security_ok,
        "cases_passed": passed,
        "cases_total": len(JORDANIAN_TEST_CASES),
        "cases": case_reports,
    }

    out_path = BACKEND_DIR / "data" / "artifacts" / "phase3_benchmark_report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    summary = asyncio.run(run_benchmark())
    print("\n=== Wasl AI Phase 3 Evaluation Benchmark ===")
    print(f"Phase 1 Ensemble Test Metrics: {summary['phase1_ensemble']}")
    print(f"RAM Zeroing Verified:          {summary['ram_zeroing_verified']}")
    print(f"RS256 + Atomic Redeem Lock:    {summary['rx_atomic_security_verified']}")
    print(f"Jordanian Cases Passed:        {summary['cases_passed']}/{summary['cases_total']}\n")
    for c in summary["cases"]:
        status = "PASS" if c["passed"] else "FAIL"
        print(f"[{status}] {c['case_id']} - {c['title']}")
        print(f"       ICD-11: {c['icd11_codes']} | Meds: {c['medications']} | Alerts: {len(c['safety_alerts'])}")
    if summary["cases_passed"] != summary["cases_total"] or not summary["rx_atomic_security_verified"]:
        sys.exit(1)
