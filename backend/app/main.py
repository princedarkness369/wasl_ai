"""FastAPI server for Wasl AI (Jordan PDPL No. 24/2023 PostgreSQL + Phase 2 & Phase 4)."""

from __future__ import annotations

import json
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session

from app import __version__
from app.ai_pipeline import (
    LLMConfigurationError,
    NoSpeechDetectedError,
    STTConfigurationError,
    WaslAIPipeline,
)
from app.config import settings
from app.database import (
    DEMO_CLINIC_ID,
    DEMO_PHARMACY_ID,
    AuditLogModel,
    ClinicModel,
    ClinicalSafetyAlertModel,
    ConsultationModel,
    DoctorModel,
    PatientModel,
    PharmacistModel,
    PharmacyModel,
    PrescriptionModel,
    check_db_connection,
    get_db,
    hash_password,
    init_db,
    normalize_jo_phone_e164,
    sha256_hex,
)
from app.formulary import FormularyValidator, JordanianDialectMapper
from app.privacy import JordanianPIIRedactor, SecureAudioBuffer
from app.schemas import (
    AnalyzePipelineResponse,
    AuditLogOut,
    AuthResponse,
    ConsultationOut,
    FormularyValidateRequest,
    FormularyValidateResponse,
    ICD11Code,
    IssueRxRequest,
    IssueRxResponse,
    LoginRequest,
    NotifyRxRequest,
    PatientCreate,
    PatientOut,
    RedactRequest,
    RedactResponse,
    RedeemRxRequest,
    RedeemRxResponse,
    RegisterRequest,
    SafetyWarning,
    SoapNoteSchema,
    TextConsultationAnalyzeRequest,
    TranscribeOnlyResponse,
    UserProfile,
    VerifyRxRequest,
    VerifyRxResponse,
)
from app.security_rx import (
    generate_voice_guidance_mp3,
    issue_prescription,
    key_manager,
    redeem_prescription_atomic,
    send_rx_notification,
    verify_prescription,
    write_audit_log,
)

logger = logging.getLogger("wasl.main")

pipeline = WaslAIPipeline()
formulary = FormularyValidator()


@asynccontextmanager
async def lifespan(_: FastAPI):
    key_manager.ensure_keys()
    init_db()
    yield


app = FastAPI(
    title="Wasl AI (وصل) Clinical & Prescription API",
    version=__version__,
    description=(
        "Jordan PDPL No. 24/2023 compliant clinical AI backend: RAM-zeroed Whisper STT, "
        "PII redaction, Gemini 2.5 Flash SOAP/ICD-11, JFDA/WHO EML validation, RS256 digital "
        "prescriptions, and atomic PostgreSQL dispensing."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins if settings.cors_origins != ["*"] else [],
    allow_origin_regex=r".*" if settings.cors_origins == ["*"] else None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_uuid(raw: str, label: str = "ID") -> uuid.UUID:
    try:
        return uuid.UUID(raw.strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid {label} UUID: {raw}") from exc


def _patient_to_out(p: PatientModel) -> PatientOut:
    return PatientOut(
        patient_id=str(p.patient_id),
        full_name_ar=p.full_name_ar,
        phone_e164=p.phone_e164,
        preferred_channel=p.preferred_channel,  # type: ignore[arg-type]
        has_whatsapp=p.has_whatsapp,
        confirmed_allergies=p.confirmed_allergies or [],
        chronic_conditions=p.chronic_conditions or [],
    )


def _consultation_to_out(c: ConsultationModel) -> ConsultationOut:
    return ConsultationOut(
        consultation_id=str(c.consultation_id),
        patient=_patient_to_out(c.patient),
        doctor_id=str(c.doctor_id),
        consent_recorded=c.consent_recorded,
        audio_purged_ram=c.audio_purged_ram,
        pii_redaction_count=c.pii_redaction_count,
        deidentified_transcript=c.deidentified_transcript,
        chief_complaint_en=c.chief_complaint_en,
        chief_complaint_ar=c.chief_complaint_ar,
        soap=SoapNoteSchema(
            subjective=c.soap_subjective,
            objective=c.soap_objective,
            assessment=c.soap_assessment,
            plan=c.soap_plan,
        ),
        icd11_codes=[ICD11Code(**x) for x in (c.icd11_codes or [])],
        negated_findings=c.negated_findings or [],
        low_confidence_flags=c.low_confidence_flags or [],
        predicted_soap_bucket=c.predicted_soap_bucket,
        ai_latency_ms=c.ai_latency_ms,
        approval_status=c.approval_status,  # type: ignore[arg-type]
        safety_alerts=[
            SafetyWarning(severity=a.severity, alert_type=a.alert_type, message=a.message)  # type: ignore[arg-type]
            for a in (c.alerts or [])
        ],
        prescription_id=str(c.prescription.prescription_id) if c.prescription else None,
        rx_status=c.prescription.status if c.prescription else None,  # type: ignore[arg-type]
        created_at=c.created_at,
    )


def _persist_consultation(
    db: Session,
    *,
    patient: PatientModel,
    doctor_id: uuid.UUID,
    consent_recorded: bool,
    result,
    ip_address: str | None,
) -> ConsultationModel:
    consult = ConsultationModel(
        doctor_id=doctor_id,
        patient_id=patient.patient_id,
        consent_recorded=consent_recorded,
        audio_purged_ram=result.audio_purged_ram,
        pii_redaction_count=result.pii_redaction_count,
        deidentified_transcript=result.deidentified_transcript,
        chief_complaint_en=result.chief_complaint_en,
        chief_complaint_ar=result.chief_complaint_ar,
        soap_subjective=result.soap.subjective,
        soap_objective=result.soap.objective,
        soap_assessment=result.soap.assessment,
        soap_plan=result.soap.plan,
        icd11_codes=[c.model_dump() for c in result.icd11_codes],
        negated_findings=result.negated_findings,
        low_confidence_flags=result.low_confidence_flags,
        predicted_soap_bucket=result.predicted_soap_bucket,
        ai_latency_ms=result.ai_latency_ms,
        approval_status="PENDING_REVIEW",
    )
    db.add(consult)
    db.flush()

    for alert in result.safety_alerts:
        db.add(
            ClinicalSafetyAlertModel(
                consultation_id=consult.consultation_id,
                severity=alert.severity,
                alert_type=alert.alert_type,
                message=alert.message,
                acknowledged_by_doctor=False,
            )
        )

    write_audit_log(
        db,
        event_type="CONSULTATION_AI_GENERATED",
        actor_role="DOCTOR",
        actor_id=doctor_id,
        resource_type="CONSULTATION",
        resource_id=consult.consultation_id,
        ip_address=ip_address,
        metadata={
            "stt_provider": result.stt_provider,
            "llm_provider": result.llm_provider,
            "pii_redaction_count": result.pii_redaction_count,
            "ai_latency_ms": result.ai_latency_ms,
        },
    )
    db.commit()
    db.refresh(consult)
    return consult


# ---------------------------------------------------------------------------
# System & Health
# ---------------------------------------------------------------------------


@app.get("/health", tags=["System"])
def health_check() -> dict[str, Any]:
    db_ok = check_db_connection()
    return {
        "status": "ok" if db_ok else "degraded_no_db",
        "service": settings.app_name,
        "version": __version__,
        "database_connected": db_ok,
        "ai_providers": {
            "groq_whisper_configured": bool(settings.groq_api_key),
            "gemini_configured": bool(settings.gemini_api_key),
            "gemini_model": settings.gemini_model,
        },
        "phase1_ensemble_metrics": pipeline.ensemble_config.get("test_metrics", {}),
    }


# ---------------------------------------------------------------------------
# Auth (Doctor / Pharmacist / Patient 2FA PIN)
# ---------------------------------------------------------------------------


@app.post("/api/v1/auth/login", response_model=AuthResponse, tags=["Auth"])
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    ident = payload.identifier.strip()
    ident_lower = ident.lower()
    phone_e164 = normalize_jo_phone_e164(ident)
    pw_hash = hash_password(payload.password)
    method = payload.login_method

    if payload.role == "doctor":
        query = db.query(DoctorModel).join(ClinicModel).filter(DoctorModel.is_active.is_(True))
        if method == "phone":
            query = query.filter(ClinicModel.phone == phone_e164)
        elif method == "email_username":
            query = query.filter(
                or_(
                    func.lower(DoctorModel.email) == ident_lower,
                    func.lower(DoctorModel.full_name) == ident_lower,
                )
            )
        else:
            query = query.filter(
                or_(
                    func.lower(DoctorModel.email) == ident_lower,
                    func.lower(DoctorModel.full_name) == ident_lower,
                    ClinicModel.phone == phone_e164,
                )
            )
        doc = query.first()
        if not doc or doc.password_hash != pw_hash:
            raise HTTPException(status_code=401, detail="Invalid credentials. Check your identifier and password.")
        profile = UserProfile(
            id=str(doc.doctor_id),
            role="doctor",
            full_name=doc.full_name,
            email=doc.email,
            phone_e164=doc.clinic.phone if doc.clinic else None,
            license_number=doc.moh_license_no,
            facility_name=doc.clinic.name if doc.clinic else None,
            specialty=doc.specialty,
        )
    elif payload.role == "pharmacist":
        query = db.query(PharmacistModel).join(PharmacyModel).filter(PharmacistModel.is_active.is_(True))
        if method == "phone":
            query = query.filter(PharmacyModel.phone == phone_e164)
        elif method == "email_username":
            query = query.filter(
                or_(
                    func.lower(PharmacistModel.email) == ident_lower,
                    func.lower(PharmacistModel.full_name) == ident_lower,
                )
            )
        else:
            query = query.filter(
                or_(
                    func.lower(PharmacistModel.email) == ident_lower,
                    func.lower(PharmacistModel.full_name) == ident_lower,
                    PharmacyModel.phone == phone_e164,
                )
            )
        pharm = query.first()
        if not pharm or pharm.password_hash != pw_hash:
            raise HTTPException(status_code=401, detail="Invalid credentials. Check your identifier and password.")
        profile = UserProfile(
            id=str(pharm.pharmacist_id),
            role="pharmacist",
            full_name=pharm.full_name,
            email=pharm.email,
            phone_e164=pharm.pharmacy.phone if pharm.pharmacy else None,
            license_number=pharm.license_no,
            facility_name=pharm.pharmacy.name if pharm.pharmacy else None,
        )
    else:
        query = db.query(PatientModel)
        if method == "phone":
            query = query.filter(PatientModel.phone_e164 == phone_e164)
        elif method == "email_username":
            query = query.filter(func.lower(PatientModel.full_name_ar) == ident_lower)
        else:
            conditions = [
                PatientModel.phone_e164 == phone_e164,
                func.lower(PatientModel.full_name_ar) == ident_lower,
            ]
            if ident.isdigit() and len(ident) == 10:
                conditions.append(PatientModel.national_id_hash == sha256_hex(ident))
            query = query.filter(or_(*conditions))
        pat = query.first()
        if not pat or pat.pin_4digit_hash != pw_hash:
            raise HTTPException(status_code=401, detail="Invalid credentials. Check your phone/username and PIN or password.")
        profile = UserProfile(
            id=str(pat.patient_id),
            role="patient",
            full_name=pat.full_name_ar,
            phone_e164=pat.phone_e164,
        )

    token = key_manager.sign_rs256(
        {"sub": profile.id, "role": profile.role, "name": profile.full_name, "iss": "wasl-ai-auth"}
    )
    return AuthResponse(access_token=token, user=profile)


@app.post("/api/v1/auth/register", response_model=AuthResponse, status_code=201, tags=["Auth"])
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)) -> AuthResponse:
    pw_hash = hash_password(payload.password)
    client_ip = request.client.host if request.client else None

    if payload.role == "doctor":
        if not payload.email:
            raise HTTPException(status_code=400, detail="Email is required for doctor registration.")
        email = payload.email.strip().lower()
        if db.query(DoctorModel).filter(DoctorModel.email == email).first():
            raise HTTPException(status_code=409, detail="An account with this email already exists.")

        license_no = (payload.license_number or f"MOH-{uuid.uuid4().hex[:8].upper()}").strip()
        if db.query(DoctorModel).filter(DoctorModel.moh_license_no == license_no).first():
            raise HTTPException(status_code=409, detail="This medical license number is already registered.")

        clinic_phone = normalize_jo_phone_e164(payload.phone) if payload.phone else None
        clinic = db.query(ClinicModel).filter(ClinicModel.clinic_id == DEMO_CLINIC_ID).first()
        if payload.facility_name and payload.facility_name.strip():
            clinic = ClinicModel(
                name=payload.facility_name.strip(),
                license_number=f"CLN-{uuid.uuid4().hex[:8].upper()}",
                governorate="Amman",
                phone=clinic_phone,
            )
            db.add(clinic)
            db.flush()
        elif not clinic:
            clinic = ClinicModel(
                clinic_id=DEMO_CLINIC_ID,
                name="Wasl Primary Clinic",
                license_number=f"CLN-{uuid.uuid4().hex[:8].upper()}",
                governorate="Amman",
                phone=clinic_phone,
            )
            db.add(clinic)
            db.flush()

        doc = DoctorModel(
            clinic_id=clinic.clinic_id,
            full_name=payload.full_name.strip(),
            moh_license_no=license_no,
            specialty=(payload.specialty or "Family Medicine").strip(),
            email=email,
            password_hash=pw_hash,
            is_active=True,
        )
        db.add(doc)
        db.flush()
        write_audit_log(
            db,
            event_type="DOCTOR_REGISTERED",
            actor_role="DOCTOR",
            actor_id=doc.doctor_id,
            resource_type="DOCTOR",
            resource_id=doc.doctor_id,
            ip_address=client_ip,
            metadata={"email": email},
        )
        db.commit()
        db.refresh(doc)
        profile = UserProfile(
            id=str(doc.doctor_id),
            role="doctor",
            full_name=doc.full_name,
            email=doc.email,
            license_number=doc.moh_license_no,
            facility_name=clinic.name,
            specialty=doc.specialty,
        )

    elif payload.role == "pharmacist":
        if not payload.email:
            raise HTTPException(status_code=400, detail="Email is required for pharmacist registration.")
        email = payload.email.strip().lower()
        if db.query(PharmacistModel).filter(PharmacistModel.email == email).first():
            raise HTTPException(status_code=409, detail="An account with this email already exists.")

        license_no = (payload.license_number or f"JPA-{uuid.uuid4().hex[:8].upper()}").strip()
        if db.query(PharmacistModel).filter(PharmacistModel.license_no == license_no).first():
            raise HTTPException(status_code=409, detail="This pharmacy license number is already registered.")

        pharmacy_phone = normalize_jo_phone_e164(payload.phone) if payload.phone else None
        pharmacy = db.query(PharmacyModel).filter(PharmacyModel.pharmacy_id == DEMO_PHARMACY_ID).first()
        if payload.facility_name and payload.facility_name.strip():
            pharmacy = PharmacyModel(
                name=payload.facility_name.strip(),
                jpa_license_no=f"PHM-{uuid.uuid4().hex[:8].upper()}",
                governorate="Amman",
                phone=pharmacy_phone,
            )
            db.add(pharmacy)
            db.flush()
        elif not pharmacy:
            pharmacy = PharmacyModel(
                pharmacy_id=DEMO_PHARMACY_ID,
                name="Wasl Partner Pharmacy",
                jpa_license_no=f"PHM-{uuid.uuid4().hex[:8].upper()}",
                governorate="Amman",
                phone=pharmacy_phone,
            )
            db.add(pharmacy)
            db.flush()

        pharm = PharmacistModel(
            pharmacy_id=pharmacy.pharmacy_id,
            full_name=payload.full_name.strip(),
            license_no=license_no,
            email=email,
            password_hash=pw_hash,
            is_active=True,
        )
        db.add(pharm)
        db.flush()
        write_audit_log(
            db,
            event_type="PHARMACIST_REGISTERED",
            actor_role="PHARMACIST",
            actor_id=pharm.pharmacist_id,
            resource_type="PHARMACIST",
            resource_id=pharm.pharmacist_id,
            ip_address=client_ip,
            metadata={"email": email},
        )
        db.commit()
        db.refresh(pharm)
        profile = UserProfile(
            id=str(pharm.pharmacist_id),
            role="pharmacist",
            full_name=pharm.full_name,
            email=pharm.email,
            license_number=pharm.license_no,
            facility_name=pharmacy.name,
        )

    else:
        if not payload.phone:
            raise HTTPException(status_code=400, detail="Phone number is required for patient registration.")
        phone_e164 = normalize_jo_phone_e164(payload.phone)
        if db.query(PatientModel).filter(PatientModel.phone_e164 == phone_e164).first():
            raise HTTPException(status_code=409, detail="A patient account with this phone number already exists.")
        if (
            db.query(PatientModel)
            .filter(func.lower(PatientModel.full_name_ar) == payload.full_name.strip().lower())
            .first()
        ):
            raise HTTPException(status_code=409, detail="A patient account with this username/full name already exists.")

        nid_raw = payload.national_id or uuid.uuid4().hex[:10]
        nid_hash = sha256_hex(nid_raw)
        if db.query(PatientModel).filter(PatientModel.national_id_hash == nid_hash).first():
            raise HTTPException(status_code=409, detail="A patient account with this National ID already exists.")

        pat = PatientModel(
            national_id_hash=nid_hash,
            pin_4digit_hash=pw_hash,
            full_name_ar=payload.full_name.strip(),
            phone_e164=phone_e164,
            preferred_channel="AUTO",
            has_whatsapp=True,
            confirmed_allergies=[],
            chronic_conditions=[],
        )
        db.add(pat)
        db.flush()
        write_audit_log(
            db,
            event_type="PATIENT_REGISTERED",
            actor_role="PATIENT",
            actor_id=pat.patient_id,
            resource_type="PATIENT",
            resource_id=pat.patient_id,
            ip_address=client_ip,
        )
        db.commit()
        db.refresh(pat)
        profile = UserProfile(
            id=str(pat.patient_id),
            role="patient",
            full_name=pat.full_name_ar,
            phone_e164=pat.phone_e164,
        )

    token = key_manager.sign_rs256(
        {"sub": profile.id, "role": profile.role, "name": profile.full_name, "iss": "wasl-ai-auth"}
    )
    return AuthResponse(access_token=token, user=profile)


# ---------------------------------------------------------------------------
# Patients & Consultations
# ---------------------------------------------------------------------------


@app.get("/api/v1/patients", response_model=list[PatientOut], tags=["Patients & Consultations"])
def list_patients(db: Session = Depends(get_db)) -> list[PatientOut]:
    rows = db.query(PatientModel).order_by(PatientModel.created_at.desc()).all()
    return [_patient_to_out(p) for p in rows]


@app.post("/api/v1/patients", response_model=PatientOut, status_code=201, tags=["Patients & Consultations"])
def create_patient(payload: PatientCreate, request: Request, db: Session = Depends(get_db)) -> PatientOut:
    nid_hash = sha256_hex(payload.national_id)
    phone_e164 = normalize_jo_phone_e164(payload.phone)

    if db.query(PatientModel).filter(PatientModel.national_id_hash == nid_hash).first():
        raise HTTPException(status_code=409, detail="يوجد مريض مسجل بهذا الرقم الوطني مسبقاً")
    if db.query(PatientModel).filter(PatientModel.phone_e164 == phone_e164).first():
        raise HTTPException(status_code=409, detail="رقم الهاتف مسجل لمريض آخر مسبقاً")

    patient = PatientModel(
        national_id_hash=nid_hash,
        pin_4digit_hash=hash_password(payload.pin_4digit),
        full_name_ar=payload.full_name_ar,
        phone_e164=phone_e164,
        preferred_channel=payload.preferred_channel,
        has_whatsapp=payload.has_whatsapp,
        confirmed_allergies=payload.confirmed_allergies,
        chronic_conditions=payload.chronic_conditions,
    )
    db.add(patient)
    db.flush()
    write_audit_log(
        db,
        event_type="PATIENT_CREATED",
        actor_role="DOCTOR",
        resource_type="PATIENT",
        resource_id=patient.patient_id,
        ip_address=request.client.host if request.client else None,
        metadata={"preferred_channel": payload.preferred_channel},
    )
    db.commit()
    db.refresh(patient)
    return _patient_to_out(patient)


@app.get("/api/v1/consultations", response_model=list[ConsultationOut], tags=["Patients & Consultations"])
def list_consultations(
    patient_id: str | None = None,
    doctor_id: str | None = None,
    approval_status: str | None = None,
    db: Session = Depends(get_db),
) -> list[ConsultationOut]:
    query = db.query(ConsultationModel)
    if patient_id:
        query = query.filter(ConsultationModel.patient_id == _parse_uuid(patient_id, "patient_id"))
    if doctor_id:
        query = query.filter(ConsultationModel.doctor_id == _parse_uuid(doctor_id, "doctor_id"))
    if approval_status:
        query = query.filter(ConsultationModel.approval_status == approval_status)
    rows = query.order_by(ConsultationModel.created_at.desc()).all()
    return [_consultation_to_out(c) for c in rows]


@app.get("/api/v1/consultations/{consultation_id}", response_model=ConsultationOut, tags=["Patients & Consultations"])
def get_consultation(consultation_id: str, db: Session = Depends(get_db)) -> ConsultationOut:
    cid = _parse_uuid(consultation_id, "consultation_id")
    consult = db.query(ConsultationModel).filter(ConsultationModel.consultation_id == cid).first()
    if not consult:
        raise HTTPException(status_code=404, detail="Consultation not found")
    return _consultation_to_out(consult)


# ---------------------------------------------------------------------------
# Phase 2: Privacy, Formulary & AI Clinical Pipeline
# ---------------------------------------------------------------------------


@app.post("/api/v1/privacy/redact", response_model=RedactResponse, tags=["Phase 2: AI & Privacy Pipeline"])
def redact_pii(payload: RedactRequest) -> RedactResponse:
    res = JordanianPIIRedactor.redact(payload.text)
    return RedactResponse(
        redacted_text=res.redacted_text,
        redaction_count=res.redaction_count,
        redaction_types=res.redaction_types,
    )


@app.post(
    "/api/v1/formulary/validate",
    response_model=FormularyValidateResponse,
    tags=["Phase 2: AI & Privacy Pipeline"],
)
def validate_formulary(
    payload: FormularyValidateRequest,
    db: Session = Depends(get_db),
) -> FormularyValidateResponse:
    return formulary.validate(
        medications=payload.medications,
        confirmed_allergies=payload.confirmed_allergies,
        chronic_conditions=payload.chronic_conditions,
        negated_findings=payload.negated_findings,
        db=db,
    )


@app.post(
    "/api/v1/ai/transcribe",
    response_model=TranscribeOnlyResponse,
    tags=["Phase 2: AI & Privacy Pipeline"],
)
async def transcribe_audio_only(
    language: str | None = Form(None),
    audio: UploadFile = File(...),
) -> TranscribeOnlyResponse:
    """Transcribe real microphone audio in-memory via Whisper, zero RAM, and redact PII."""
    raw_bytes = await audio.read()
    audio_buf = bytearray(raw_bytes)
    del raw_bytes
    if not audio_buf:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")

    try:
        with SecureAudioBuffer(audio_buf) as buf:
            raw_transcript, segments, stt_provider, purged = await pipeline.transcribe_audio_bytes(
                buf,
                filename=audio.filename or "recording.webm",
                language=language,
            )
    except STTConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except NoSpeechDetectedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Speech transcription failed: {exc}") from exc

    redaction = JordanianPIIRedactor.redact(raw_transcript)
    _, dialect_terms = JordanianDialectMapper().normalize(redaction.redacted_text)
    return TranscribeOnlyResponse(
        stt_provider=stt_provider,
        audio_purged_ram=purged,
        transcript=raw_transcript,
        deidentified_transcript=redaction.redacted_text,
        pii_redaction_count=redaction.redaction_count,
        pii_redaction_types=redaction.redaction_types,
        normalized_dialect_terms=dialect_terms,
        segments=segments,
    )


@app.post(
    "/api/v1/ai/transcribe-and-analyze",
    response_model=AnalyzePipelineResponse,
    tags=["Phase 2: AI & Privacy Pipeline"],
)
async def transcribe_and_analyze_audio(
    request: Request,
    patient_id: str = Form(...),
    doctor_id: str = Form(...),
    consent_recorded: bool = Form(True),
    language: str | None = Form(None),
    audio: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> AnalyzePipelineResponse:
    if not consent_recorded:
        raise HTTPException(status_code=400, detail="Patient consent (consent_recorded=true) is required by law.")

    pid = _parse_uuid(patient_id, "patient_id")
    did = _parse_uuid(doctor_id, "doctor_id")
    patient = db.query(PatientModel).filter(PatientModel.patient_id == pid).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    if not db.query(DoctorModel).filter(DoctorModel.doctor_id == did).first():
        raise HTTPException(status_code=404, detail="Doctor not found")

    raw_bytes = await audio.read()
    audio_buf = bytearray(raw_bytes)
    del raw_bytes
    if not audio_buf:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty")

    try:
        result = await pipeline.run_full_pipeline(
            audio_bytes=audio_buf,
            filename=audio.filename or "recording.webm",
            language=language,
            patient_context={
                "confirmed_allergies": patient.confirmed_allergies or [],
                "chronic_conditions": patient.chronic_conditions or [],
            },
            db=db,
            allow_fallback=False,
        )
    except (STTConfigurationError, LLMConfigurationError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except NoSpeechDetectedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI pipeline failed: {exc}") from exc
    consult = _persist_consultation(
        db,
        patient=patient,
        doctor_id=did,
        consent_recorded=consent_recorded,
        result=result,
        ip_address=request.client.host if request.client else None,
    )
    return AnalyzePipelineResponse(
        consultation_id=str(consult.consultation_id),
        patient_id=str(patient.patient_id),
        doctor_id=str(did),
        consent_recorded=consult.consent_recorded,
        audio_purged_ram=result.audio_purged_ram,
        pii_redaction_count=result.pii_redaction_count,
        pii_redaction_types=result.pii_redaction_types,
        deidentified_transcript=result.deidentified_transcript,
        normalized_dialect_terms=result.normalized_dialect_terms,
        chief_complaint_en=result.chief_complaint_en,
        chief_complaint_ar=result.chief_complaint_ar,
        soap=result.soap,
        icd11_codes=result.icd11_codes,
        negated_findings=result.negated_findings,
        low_confidence_flags=result.low_confidence_flags,
        predicted_soap_bucket=result.predicted_soap_bucket,
        ai_latency_ms=result.ai_latency_ms,
        stt_provider=result.stt_provider,
        llm_provider=result.llm_provider,
        validated_medications=result.validated_medications,
        safety_alerts=result.safety_alerts,
        arabic_patient_summary=result.arabic_patient_summary,
        approval_status=consult.approval_status,  # type: ignore[arg-type]
    )


@app.post(
    "/api/v1/ai/analyze-text",
    response_model=AnalyzePipelineResponse,
    tags=["Phase 2: AI & Privacy Pipeline"],
)
async def analyze_text_consultation(
    payload: TextConsultationAnalyzeRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AnalyzePipelineResponse:
    if not payload.consent_recorded:
        raise HTTPException(status_code=400, detail="Patient consent (consent_recorded=true) is required by law.")

    pid = _parse_uuid(payload.patient_id, "patient_id")
    did = _parse_uuid(payload.doctor_id, "doctor_id")
    patient = db.query(PatientModel).filter(PatientModel.patient_id == pid).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    if not db.query(DoctorModel).filter(DoctorModel.doctor_id == did).first():
        raise HTTPException(status_code=404, detail="Doctor not found")

    try:
        result = await pipeline.run_full_pipeline(
            transcript_text=payload.transcript_text,
            patient_context={
                "confirmed_allergies": patient.confirmed_allergies or [],
                "chronic_conditions": patient.chronic_conditions or [],
            },
            db=db,
            allow_fallback=False,
        )
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"SOAP generation failed: {exc}") from exc
    consult = _persist_consultation(
        db,
        patient=patient,
        doctor_id=did,
        consent_recorded=payload.consent_recorded,
        result=result,
        ip_address=request.client.host if request.client else None,
    )
    return AnalyzePipelineResponse(
        consultation_id=str(consult.consultation_id),
        patient_id=str(patient.patient_id),
        doctor_id=str(did),
        consent_recorded=consult.consent_recorded,
        audio_purged_ram=result.audio_purged_ram,
        pii_redaction_count=result.pii_redaction_count,
        pii_redaction_types=result.pii_redaction_types,
        deidentified_transcript=result.deidentified_transcript,
        normalized_dialect_terms=result.normalized_dialect_terms,
        chief_complaint_en=result.chief_complaint_en,
        chief_complaint_ar=result.chief_complaint_ar,
        soap=result.soap,
        icd11_codes=result.icd11_codes,
        negated_findings=result.negated_findings,
        low_confidence_flags=result.low_confidence_flags,
        predicted_soap_bucket=result.predicted_soap_bucket,
        ai_latency_ms=result.ai_latency_ms,
        stt_provider=result.stt_provider,
        llm_provider=result.llm_provider,
        validated_medications=result.validated_medications,
        safety_alerts=result.safety_alerts,
        arabic_patient_summary=result.arabic_patient_summary,
        approval_status=consult.approval_status,  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------------------
# Phase 4: Digital Prescriptions, Atomic Pharmacy Redemption, Twilio, gTTS
# ---------------------------------------------------------------------------


@app.post("/api/v1/rx/issue", response_model=IssueRxResponse, tags=["Phase 4: Digital Rx & Pharmacy"])
def issue_digital_rx(
    payload: IssueRxRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> IssueRxResponse:
    cid = _parse_uuid(payload.consultation_id, "consultation_id")
    did = _parse_uuid(payload.doctor_id, "doctor_id")
    consult = db.query(ConsultationModel).filter(ConsultationModel.consultation_id == cid).first()
    if not consult:
        raise HTTPException(status_code=404, detail="Consultation not found")

    patient = consult.patient
    if payload.soap_override:
        consult.soap_subjective = payload.soap_override.subjective
        consult.soap_objective = payload.soap_override.objective
        consult.soap_assessment = payload.soap_override.assessment
        consult.soap_plan = payload.soap_override.plan

    val = formulary.validate(
        medications=payload.medications,
        confirmed_allergies=patient.confirmed_allergies or [],
        chronic_conditions=patient.chronic_conditions or [],
        negated_findings=consult.negated_findings or [],
        db=db,
    )

    if val.has_critical_alert and not payload.acknowledge_safety_alerts:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "توجد تحذيرات سريرية خطيرة (HIGH). يرجى تعديل الدواء أو تأكيد الاعتماد (acknowledge_safety_alerts=true).",
                "safety_alerts": [w.model_dump() for w in val.safety_alerts],
            },
        )

    # Persist/update safety alerts for the consultation
    for alert in val.safety_alerts:
        db.add(
            ClinicalSafetyAlertModel(
                consultation_id=consult.consultation_id,
                severity=alert.severity,
                alert_type=alert.alert_type,
                message=alert.message,
                acknowledged_by_doctor=payload.acknowledge_safety_alerts,
            )
        )

    summary = payload.arabic_patient_summary or "يرجى الالتزام بالجرعات الموصوفة وإتمام مدة العلاج."
    rx_resp = issue_prescription(
        db,
        consultation=consult,
        doctor_id=did,
        items=val.validated_medications,
        safety_alerts=val.safety_alerts,
        arabic_patient_summary=summary,
        delivery_channel=payload.delivery_channel,
        ip_address=request.client.host if request.client else None,
    )

    if payload.notify_patient and rx_resp.dispense_code != "******":
        notif = send_rx_notification(
            phone_e164=patient.phone_e164,
            dispense_code=rx_resp.dispense_code,
            patient_name_ar=patient.full_name_ar,
            items=val.validated_medications,
            channel=rx_resp.delivery_channel,
        )
        rx_resp.notification_result = notif
        rx_row = (
            db.query(PrescriptionModel)
            .filter(PrescriptionModel.prescription_id == uuid.UUID(rx_resp.prescription_id))
            .first()
        )
        if rx_row:
            rx_row.delivery_status = "SIMULATED" if notif.get("simulated") else "SENT"
            db.commit()
            rx_resp.delivery_status = rx_row.delivery_status

    return rx_resp


@app.post("/api/v1/rx/verify", response_model=VerifyRxResponse, tags=["Phase 4: Digital Rx & Pharmacy"])
def verify_digital_rx(
    payload: VerifyRxRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> VerifyRxResponse:
    return verify_prescription(
        db,
        dispense_code=payload.dispense_code,
        jwt_token=payload.jwt_token,
        ip_address=request.client.host if request.client else None,
    )


@app.post("/api/v1/rx/redeem", response_model=RedeemRxResponse, tags=["Phase 4: Digital Rx & Pharmacy"])
def redeem_digital_rx(
    payload: RedeemRxRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> RedeemRxResponse:
    pharm_id = _parse_uuid(payload.pharmacist_id, "pharmacist_id")
    return redeem_prescription_atomic(
        db,
        pharmacist_id=pharm_id,
        prescription_id=payload.prescription_id,
        dispense_code=payload.dispense_code,
        jwt_token=payload.jwt_token,
        ip_address=request.client.host if request.client else None,
    )


@app.get("/api/v1/rx/public-key", tags=["Phase 4: Digital Rx & Pharmacy"])
def get_rx_public_key() -> dict[str, str]:
    _, pub_pem = key_manager.ensure_keys()
    return {"algorithm": "RS256", "public_key_pem": pub_pem.decode("utf-8")}


@app.get("/api/v1/rx/by-doctor/{doctor_id}", response_model=list[IssueRxResponse], tags=["Phase 4: Digital Rx & Pharmacy"])
def list_doctor_prescriptions(doctor_id: str, db: Session = Depends(get_db)) -> list[IssueRxResponse]:
    did = _parse_uuid(doctor_id, "doctor_id")
    rows = (
        db.query(PrescriptionModel)
        .filter(PrescriptionModel.doctor_id == did)
        .order_by(PrescriptionModel.created_at.desc())
        .all()
    )
    from app.security_rx import _items_from_models

    result: list[IssueRxResponse] = []
    for r in rows:
        payload = {
            "iss": "wasl-ai-jordan",
            "sub": str(r.patient_id),
            "jti": r.jwt_jti,
            "rx_id": str(r.prescription_id),
            "consultation_id": str(r.consultation_id),
            "doctor_id": str(r.doctor_id),
            "iat": int(r.created_at.timestamp()),
            "exp": int(r.expires_at.timestamp()),
        }
        token = key_manager.sign_rs256(payload)
        qr_payload = json.dumps({"prescription_id": str(r.prescription_id), "jwt": token}, ensure_ascii=False)
        alerts = [
            SafetyWarning(severity=a.severity, alert_type=a.alert_type, message=a.message)  # type: ignore[arg-type]
            for a in (r.consultation.alerts if r.consultation else [])
        ]
        result.append(
            IssueRxResponse(
                prescription_id=str(r.prescription_id),
                consultation_id=str(r.consultation_id),
                jwt_jti=r.jwt_jti,
                dispense_code="******",
                jwt_token=token,
                qr_payload=qr_payload,
                status=r.status,  # type: ignore[arg-type]
                delivery_channel=r.delivery_channel,  # type: ignore[arg-type]
                delivery_status=r.delivery_status,
                arabic_patient_summary=r.arabic_patient_summary,
                issued_at=r.created_at,
                expires_at=r.expires_at,
                items=_items_from_models(r.items),
                safety_alerts=alerts,
            )
        )
    return result


@app.get("/api/v1/rx/by-patient/{patient_id}", tags=["Phase 4: Digital Rx & Pharmacy"])
def list_patient_prescriptions(patient_id: str, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    pid = _parse_uuid(patient_id, "patient_id")
    rows = (
        db.query(PrescriptionModel)
        .filter(PrescriptionModel.patient_id == pid)
        .order_by(PrescriptionModel.created_at.desc())
        .all()
    )
    return [
        {
            "prescription_id": str(r.prescription_id),
            "consultation_id": str(r.consultation_id),
            "jwt_jti": r.jwt_jti,
            "status": r.status,
            "delivery_channel": r.delivery_channel,
            "delivery_status": r.delivery_status,
            "arabic_patient_summary": r.arabic_patient_summary,
            "issued_at": r.created_at,
            "expires_at": r.expires_at,
            "dispensed_at": r.dispensed_at,
            "items": [
                {
                    "item_id": str(it.item_id),
                    "spoken_name": it.spoken_name,
                    "generic_name": it.generic_name,
                    "dosage": it.dosage,
                    "frequency": it.frequency,
                    "duration": it.duration,
                    "arabic_instructions": it.arabic_instructions,
                    "jfda_status": it.jfda_status,
                    "jfda_match_score": float(it.jfda_match_score),
                }
                for it in r.items
            ],
        }
        for r in rows
    ]


@app.post("/api/v1/rx/{prescription_id}/notify", tags=["Phase 4: Digital Rx & Pharmacy"])
def notify_patient_rx(
    prescription_id: str,
    payload: NotifyRxRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rx_id = _parse_uuid(prescription_id, "prescription_id")
    rx = db.query(PrescriptionModel).filter(PrescriptionModel.prescription_id == rx_id).first()
    if not rx:
        raise HTTPException(status_code=404, detail="Prescription not found")
    patient = db.query(PatientModel).filter(PatientModel.patient_id == rx.patient_id).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    channel = payload.channel
    if channel == "AUTO":
        channel = "WHATSAPP" if patient.has_whatsapp else "SMS"

    from app.security_rx import _items_from_models

    return send_rx_notification(
        phone_e164=patient.phone_e164,
        dispense_code=payload.dispense_code or "******",
        patient_name_ar=patient.full_name_ar,
        items=_items_from_models(rx.items),
        channel=channel,
    )


@app.get("/api/v1/rx/{prescription_id}/voice-guidance", tags=["Phase 4: Digital Rx & Pharmacy"])
def get_rx_voice_guidance(
    prescription_id: str,
    format: str = "mp3",
    db: Session = Depends(get_db),
):
    rx_id = _parse_uuid(prescription_id, "prescription_id")
    rx = db.query(PrescriptionModel).filter(PrescriptionModel.prescription_id == rx_id).first()
    if not rx:
        raise HTTPException(status_code=404, detail="Prescription not found")
    patient = db.query(PatientModel).filter(PatientModel.patient_id == rx.patient_id).first()
    patient_name = patient.full_name_ar if patient else "المريض"

    from app.security_rx import _items_from_models

    items = _items_from_models(rx.items)
    if format == "text":
        parts = [f"مرحباً {patient_name}. إليك تعليمات وصفتك الطبية من منصة وصل."]
        for idx, item in enumerate(items, start=1):
            parts.append(
                f"الدواء رقم {idx}: {item.generic_name}، {item.dosage}، {item.frequency}، لمدة {item.duration}."
            )
        return {"prescription_id": str(rx.prescription_id), "script_ar": " ".join(parts)}

    try:
        mp3_bytes, _ = generate_voice_guidance_mp3(
            patient_name_ar=patient_name,
            items=items,
            arabic_patient_summary=rx.arabic_patient_summary,
        )
        return Response(
            content=mp3_bytes,
            media_type="audio/mpeg",
            headers={"Content-Disposition": f'inline; filename="wasl_rx_{rx.prescription_id}.mp3"'},
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Voice synthesis unavailable: {exc}")


@app.get("/api/v1/audit-logs", response_model=list[AuditLogOut], tags=["Phase 4: Digital Rx & Pharmacy"])
def get_audit_logs(limit: int = 50, db: Session = Depends(get_db)) -> list[AuditLogOut]:
    rows = db.query(AuditLogModel).order_by(desc(AuditLogModel.created_at)).limit(min(limit, 200)).all()
    return [
        AuditLogOut(
            log_id=r.log_id,
            event_type=r.event_type,
            actor_role=r.actor_role,
            actor_id=str(r.actor_id) if r.actor_id else None,
            resource_type=r.resource_type,
            resource_id=str(r.resource_id) if r.resource_id else None,
            ip_address=str(r.ip_address) if r.ip_address else None,
            metadata=r.event_metadata or {},
            created_at=r.created_at,
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Optional Single-Container Production SPA Serving (Fly.io Docker Build)
# ---------------------------------------------------------------------------

_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if (_STATIC_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(_STATIC_DIR / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa(full_path: str):
    if full_path.startswith(("api/", "health", "docs", "redoc", "openapi.json")):
        raise HTTPException(status_code=404, detail="Not found")
    index_file = _STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend bundle not found")
    candidate = _STATIC_DIR / full_path
    if full_path and candidate.is_file():
        return FileResponse(candidate)
    return FileResponse(index_file)
