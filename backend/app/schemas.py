"""Strict Pydantic v2 JSON schemas aligned with Jordan PDPL No. 24/2023 PostgreSQL schema."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


DeliveryChannel = Literal["WHATSAPP", "SMS", "AUTO"]
ApprovalStatus = Literal["PENDING_REVIEW", "APPROVED", "REJECTED"]
RxStatus = Literal["ACTIVE", "DISPENSED", "EXPIRED", "REVOKED"]
JfdaStatus = Literal["VERIFIED", "REVIEW_REQUIRED", "UNVERIFIED"]
AlertSeverity = Literal["HIGH", "MODERATE", "INFO"]
AlertType = Literal["DRUG_INTERACTION", "ALLERGY_CONFLICT", "UNVERIFIED_DRUG", "NEGATION_CHECK"]


# ---------------------------------------------------------------------------
# Phase 2 AI Clinical Extraction
# ---------------------------------------------------------------------------


class SoapNoteSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subjective: str = Field(..., min_length=5)
    objective: str = Field(..., min_length=5)
    assessment: str = Field(..., min_length=5)
    plan: str = Field(..., min_length=5)


class ICD11Code(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., pattern=r"^[A-Z0-9]{2,6}(\.[A-Z0-9]{1,3})?$")
    title_en: str = Field(..., min_length=2)
    title_ar: str = Field(..., min_length=2)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)


class PrescriptionItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, description="Spoken generic or Jordanian brand name")
    dosage: str = Field(..., min_length=1)
    frequency: str = Field(..., min_length=1)
    duration: str = Field(..., min_length=1)
    arabic_instructions: str = Field(default="")


class PrescriptionItemValidated(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jfda_med_id: int | None = None
    spoken_name: str
    generic_name: str
    arabic_name: str
    dosage: str
    frequency: str
    duration: str
    arabic_instructions: str
    jfda_status: JfdaStatus
    jfda_match_score: float = Field(ge=0.0, le=100.0)
    who_eml_listed: bool = False
    drug_class: str = "other"


class SafetyWarning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: AlertSeverity
    alert_type: AlertType
    message: str
    drugs_involved: list[str] = Field(default_factory=list)


class ClinicalExtractionOutput(BaseModel):
    """Strict structured JSON schema enforced for Gemini 2.5 Flash extraction."""

    model_config = ConfigDict(extra="forbid")

    chief_complaint_en: str = Field(..., min_length=2)
    chief_complaint_ar: str = Field(..., min_length=2)
    soap: SoapNoteSchema
    icd11_codes: list[ICD11Code] = Field(default_factory=list)
    medications: list[PrescriptionItemInput] = Field(default_factory=list)
    negated_findings: list[str] = Field(default_factory=list)
    low_confidence_flags: list[str] = Field(default_factory=list)
    predicted_soap_bucket: str = Field(default="ASSESSMENT_AND_PLAN")
    arabic_patient_summary: str = Field(..., min_length=3)


# ---------------------------------------------------------------------------
# Privacy & Formulary
# ---------------------------------------------------------------------------


class RedactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(..., min_length=1)


class RedactResponse(BaseModel):
    redacted_text: str
    redaction_count: int
    redaction_types: list[str]


class FormularyValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    medications: list[PrescriptionItemInput]
    confirmed_allergies: list[str] = Field(default_factory=list)
    chronic_conditions: list[str] = Field(default_factory=list)
    negated_findings: list[str] = Field(default_factory=list)


class FormularyValidateResponse(BaseModel):
    validated_medications: list[PrescriptionItemValidated]
    safety_alerts: list[SafetyWarning]
    has_critical_alert: bool


# ---------------------------------------------------------------------------
# Auth (Doctor / Pharmacist / Patient 2FA PIN)
# ---------------------------------------------------------------------------


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["doctor", "patient", "pharmacist"]
    identifier: str = Field(..., min_length=2, description="Phone number, username/full name, or email")
    password: str = Field(..., min_length=4, description="Password or 4-digit PIN")
    login_method: Literal["auto", "phone", "email_username"] = "auto"


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["doctor", "patient", "pharmacist"] = "doctor"
    full_name: str = Field(..., min_length=2, max_length=150)
    email: str | None = Field(default=None, max_length=150)
    password: str = Field(..., min_length=4, max_length=128)
    phone: str | None = Field(default=None, max_length=25)
    facility_name: str | None = Field(default=None, max_length=180)
    license_number: str | None = Field(default=None, max_length=80)
    specialty: str | None = Field(default="Family Medicine", max_length=100)
    national_id: str | None = Field(default=None, pattern=r"^\d{10}$")


class TranscriptSegment(BaseModel):
    start_sec: float = 0.0
    end_sec: float = 0.0
    text: str


class TranscribeOnlyResponse(BaseModel):
    stt_provider: str
    audio_purged_ram: bool
    transcript: str
    deidentified_transcript: str
    pii_redaction_count: int
    pii_redaction_types: list[str]
    normalized_dialect_terms: dict[str, str]
    segments: list[TranscriptSegment] = Field(default_factory=list)


class UserProfile(BaseModel):
    id: str
    role: Literal["doctor", "patient", "pharmacist"]
    full_name: str
    email: str | None = None
    phone_e164: str | None = None
    license_number: str | None = None
    facility_name: str | None = None
    specialty: str | None = None


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserProfile


# ---------------------------------------------------------------------------
# Patients & Consultations
# ---------------------------------------------------------------------------


class PatientCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    national_id: str = Field(..., pattern=r"^\d{10}$")
    pin_4digit: str = Field(default="1234", pattern=r"^\d{4}$")
    full_name_ar: str = Field(..., min_length=2)
    phone: str = Field(..., min_length=9, max_length=20)
    preferred_channel: DeliveryChannel = "AUTO"
    has_whatsapp: bool = True
    confirmed_allergies: list[str] = Field(default_factory=list)
    chronic_conditions: list[str] = Field(default_factory=list)

    @field_validator("phone")
    @classmethod
    def validate_jo_phone(cls, v: str) -> str:
        cleaned = v.strip().replace(" ", "")
        if not (cleaned.startswith("07") or cleaned.startswith("+9627") or cleaned.startswith("009627")):
            raise ValueError("Phone must be a valid Jordanian number (07xxxxxxxx or +9627xxxxxxxx)")
        return cleaned


class PatientOut(BaseModel):
    patient_id: str
    full_name_ar: str
    phone_e164: str
    preferred_channel: DeliveryChannel
    has_whatsapp: bool
    confirmed_allergies: list[str]
    chronic_conditions: list[str]


class TextConsultationAnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_id: str
    doctor_id: str
    consent_recorded: bool = True
    transcript_text: str = Field(..., min_length=5)


class AnalyzePipelineResponse(BaseModel):
    consultation_id: str
    patient_id: str
    doctor_id: str
    consent_recorded: bool
    audio_purged_ram: bool
    pii_redaction_count: int
    pii_redaction_types: list[str]
    deidentified_transcript: str
    normalized_dialect_terms: dict[str, str]
    chief_complaint_en: str | None
    chief_complaint_ar: str | None
    soap: SoapNoteSchema
    icd11_codes: list[ICD11Code]
    negated_findings: list[str]
    low_confidence_flags: list[str]
    predicted_soap_bucket: str | None
    ai_latency_ms: int
    stt_provider: str
    llm_provider: str
    validated_medications: list[PrescriptionItemValidated]
    safety_alerts: list[SafetyWarning]
    arabic_patient_summary: str
    approval_status: ApprovalStatus


class ConsultationOut(BaseModel):
    consultation_id: str
    patient: PatientOut
    doctor_id: str
    consent_recorded: bool
    audio_purged_ram: bool
    pii_redaction_count: int
    deidentified_transcript: str
    chief_complaint_en: str | None = None
    chief_complaint_ar: str | None = None
    soap: SoapNoteSchema
    icd11_codes: list[ICD11Code] = Field(default_factory=list)
    negated_findings: list[str] = Field(default_factory=list)
    low_confidence_flags: list[str] = Field(default_factory=list)
    predicted_soap_bucket: str | None = None
    ai_latency_ms: int = 0
    approval_status: ApprovalStatus
    safety_alerts: list[SafetyWarning] = Field(default_factory=list)
    prescription_id: str | None = None
    rx_status: RxStatus | None = None
    created_at: datetime | None = None


# ---------------------------------------------------------------------------
# Phase 4: Digital Prescriptions & Pharmacy Atomic Dispensing
# ---------------------------------------------------------------------------


class IssueRxRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consultation_id: str
    doctor_id: str
    medications: list[PrescriptionItemInput]
    soap_override: SoapNoteSchema | None = None
    arabic_patient_summary: str | None = None
    delivery_channel: DeliveryChannel | None = None
    acknowledge_safety_alerts: bool = False
    notify_patient: bool = False


class IssueRxResponse(BaseModel):
    prescription_id: str
    consultation_id: str
    jwt_jti: str
    dispense_code: str
    jwt_token: str
    qr_payload: str
    status: RxStatus
    delivery_channel: DeliveryChannel
    delivery_status: str
    arabic_patient_summary: str
    issued_at: datetime
    expires_at: datetime
    items: list[PrescriptionItemValidated]
    safety_alerts: list[SafetyWarning]
    notification_result: dict[str, Any] | None = None


class VerifyRxRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dispense_code: str | None = None
    jwt_token: str | None = None


class VerifyRxResponse(BaseModel):
    valid: bool
    signature_verified: bool
    status: str
    prescription_id: str | None = None
    consultation_id: str | None = None
    patient_name_ar: str | None = None
    confirmed_allergies: list[str] = Field(default_factory=list)
    doctor_name: str | None = None
    clinic_name: str | None = None
    items: list[PrescriptionItemValidated] = Field(default_factory=list)
    safety_alerts: list[SafetyWarning] = Field(default_factory=list)
    expires_at: datetime | None = None
    dispensed_at: datetime | None = None
    message_ar: str


class RedeemRxRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pharmacist_id: str
    prescription_id: str | None = None
    dispense_code: str | None = None
    jwt_token: str | None = None


class RedeemRxResponse(BaseModel):
    success: bool
    prescription_id: str | None = None
    status: str
    dispensed_at: datetime | None = None
    message: str
    message_ar: str


class NotifyRxRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: DeliveryChannel = "AUTO"
    dispense_code: str | None = None


class AuditLogOut(BaseModel):
    log_id: int
    event_type: str
    actor_role: str
    actor_id: str | None
    resource_type: str
    resource_id: str | None
    ip_address: str | None
    metadata: dict[str, Any]
    created_at: datetime
