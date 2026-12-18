"""SQLAlchemy ORM models matching Jordan PDPL No. 24/2023 PostgreSQL schema."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Generator

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, declarative_base, relationship, sessionmaker

from app.config import normalize_database_url, settings

logger = logging.getLogger("wasl.database")

Base = declarative_base()

# Variant column types: PostgreSQL native types in prod, portable types in SQLite tests
JSONBType = JSON().with_variant(JSONB(), "postgresql")
INETType = String(64).with_variant(INET(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sha256_hex(value: str) -> str:
    """Deterministic SHA-256 hex digest (used for national_id_hash and dispense_code_hash)."""
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    """Salted SHA-256 hash for doctor/pharmacist passwords and patient 4-digit PIN."""
    salt = "wasl-jo-salt-v1"
    return hashlib.sha256(f"{salt}:{password.strip()}".encode("utf-8")).hexdigest()


def normalize_jo_phone_e164(phone: str) -> str:
    """Convert Jordanian phone (0791234567) to E.164 (+962791234567)."""
    cleaned = phone.strip().replace(" ", "").replace("-", "")
    if cleaned.startswith("+962"):
        return cleaned
    if cleaned.startswith("00962"):
        return "+" + cleaned[2:]
    if cleaned.startswith("07") and len(cleaned) == 10:
        return "+962" + cleaned[1:]
    return cleaned


# PostgreSQL ENUM definitions (create_type=False so existing schema.sql ENUMs are reused)
DeliveryChannelEnum = Enum("WHATSAPP", "SMS", "AUTO", name="delivery_channel_enum", create_type=False)
ApprovalStatusEnum = Enum("PENDING_REVIEW", "APPROVED", "REJECTED", name="approval_status_enum", create_type=False)
RxStatusEnum = Enum("ACTIVE", "DISPENSED", "EXPIRED", "REVOKED", name="rx_status_enum", create_type=False)
JfdaStatusEnum = Enum("VERIFIED", "REVIEW_REQUIRED", "UNVERIFIED", name="jfda_status_enum", create_type=False)
AlertSeverityEnum = Enum("HIGH", "MODERATE", "INFO", name="alert_severity_enum", create_type=False)
AlertTypeEnum = Enum(
    "DRUG_INTERACTION",
    "ALLERGY_CONFLICT",
    "UNVERIFIED_DRUG",
    "NEGATION_CHECK",
    name="alert_type_enum",
    create_type=False,
)


# ---------------------------------------------------------------------------
# ORM Models (1:1 with backend/db/schema.sql)
# ---------------------------------------------------------------------------


class ClinicModel(Base):
    __tablename__ = "clinics"

    clinic_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(180), nullable=False)
    license_number = Column(String(80), unique=True, nullable=False)
    governorate = Column(String(60), nullable=False, default="Aqaba")
    phone = Column(String(25), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class DoctorModel(Base):
    __tablename__ = "doctors"

    doctor_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    clinic_id = Column(Uuid(as_uuid=True), ForeignKey("clinics.clinic_id", ondelete="RESTRICT"), nullable=False)
    full_name = Column(String(150), nullable=False)
    moh_license_no = Column(String(80), unique=True, nullable=False)
    specialty = Column(String(100), nullable=False)
    email = Column(String(150), unique=True, nullable=False)
    password_hash = Column(Text, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    clinic = relationship("ClinicModel")


class PharmacyModel(Base):
    __tablename__ = "pharmacies"

    pharmacy_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(180), nullable=False)
    jpa_license_no = Column(String(80), unique=True, nullable=False)
    governorate = Column(String(60), nullable=False, default="Aqaba")
    phone = Column(String(25), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class PharmacistModel(Base):
    __tablename__ = "pharmacists"

    pharmacist_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    pharmacy_id = Column(Uuid(as_uuid=True), ForeignKey("pharmacies.pharmacy_id", ondelete="RESTRICT"), nullable=False)
    full_name = Column(String(150), nullable=False)
    license_no = Column(String(80), unique=True, nullable=False)
    email = Column(String(150), unique=True, nullable=False)
    password_hash = Column(Text, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    pharmacy = relationship("PharmacyModel")


class PatientModel(Base):
    __tablename__ = "patients"

    patient_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    national_id_hash = Column(String(64), unique=True, nullable=False)
    pin_4digit_hash = Column(Text, nullable=False)
    full_name_ar = Column(String(150), nullable=False)
    phone_e164 = Column(String(20), unique=True, nullable=False)
    preferred_channel = Column(DeliveryChannelEnum, nullable=False, default="AUTO")
    has_whatsapp = Column(Boolean, nullable=False, default=True)
    confirmed_allergies = Column(JSONBType, nullable=False, default=list)
    chronic_conditions = Column(JSONBType, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    consultations = relationship("ConsultationModel", back_populates="patient")


class JfdaMedicationModel(Base):
    __tablename__ = "jfda_medications"

    med_id = Column(Integer, primary_key=True, autoincrement=True)
    generic_name = Column(String(200), nullable=False)
    normalized_key = Column(String(200), nullable=False, index=True)
    dosage_form = Column(String(150), nullable=True)
    strength = Column(String(150), nullable=True)
    therapeutic_category = Column(String(150), nullable=True)
    source_list = Column(String(40), nullable=False, default="JFDA_EML")


class ConsultationModel(Base):
    __tablename__ = "consultations"

    consultation_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    doctor_id = Column(Uuid(as_uuid=True), ForeignKey("doctors.doctor_id", ondelete="RESTRICT"), nullable=False, index=True)
    patient_id = Column(Uuid(as_uuid=True), ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False, index=True)
    consent_recorded = Column(Boolean, nullable=False, default=True)
    audio_purged_ram = Column(Boolean, nullable=False, default=True)
    pii_redaction_count = Column(Integer, nullable=False, default=0)
    deidentified_transcript = Column(Text, nullable=False)
    chief_complaint_en = Column(Text, nullable=True)
    chief_complaint_ar = Column(Text, nullable=True)
    soap_subjective = Column(Text, nullable=False)
    soap_objective = Column(Text, nullable=False)
    soap_assessment = Column(Text, nullable=False)
    soap_plan = Column(Text, nullable=False)
    icd11_codes = Column(JSONBType, nullable=False, default=list)
    negated_findings = Column(JSONBType, nullable=False, default=list)
    low_confidence_flags = Column(JSONBType, nullable=False, default=list)
    predicted_soap_bucket = Column(String(40), nullable=True)
    ai_latency_ms = Column(Integer, nullable=False, default=0)
    approval_status = Column(ApprovalStatusEnum, nullable=False, default="PENDING_REVIEW")
    approved_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    patient = relationship("PatientModel", back_populates="consultations")
    doctor = relationship("DoctorModel")
    alerts = relationship("ClinicalSafetyAlertModel", back_populates="consultation", cascade="all, delete-orphan")
    prescription = relationship("PrescriptionModel", back_populates="consultation", uselist=False)


class ClinicalSafetyAlertModel(Base):
    __tablename__ = "clinical_safety_alerts"

    alert_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    consultation_id = Column(
        Uuid(as_uuid=True), ForeignKey("consultations.consultation_id", ondelete="CASCADE"), nullable=False, index=True
    )
    severity = Column(AlertSeverityEnum, nullable=False)
    alert_type = Column(AlertTypeEnum, nullable=False)
    message = Column(Text, nullable=False)
    acknowledged_by_doctor = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    consultation = relationship("ConsultationModel", back_populates="alerts")


class PrescriptionModel(Base):
    __tablename__ = "prescriptions"

    prescription_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    consultation_id = Column(
        Uuid(as_uuid=True), ForeignKey("consultations.consultation_id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    doctor_id = Column(Uuid(as_uuid=True), ForeignKey("doctors.doctor_id", ondelete="RESTRICT"), nullable=False)
    patient_id = Column(Uuid(as_uuid=True), ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False, index=True)
    dispensed_by_pharmacist_id = Column(
        Uuid(as_uuid=True), ForeignKey("pharmacists.pharmacist_id", ondelete="RESTRICT"), nullable=True
    )
    jwt_jti = Column(String(64), unique=True, nullable=False)
    dispense_code_hash = Column(String(64), unique=True, nullable=False)
    status = Column(RxStatusEnum, nullable=False, default="ACTIVE", index=True)
    delivery_channel = Column(DeliveryChannelEnum, nullable=False, default="WHATSAPP")
    delivery_status = Column(String(40), nullable=False, default="QUEUED")
    arabic_patient_summary = Column(Text, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    dispensed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    consultation = relationship("ConsultationModel", back_populates="prescription")
    items = relationship("PrescriptionItemModel", back_populates="prescription", cascade="all, delete-orphan")
    dispensed_by_pharmacist = relationship("PharmacistModel")


class PrescriptionItemModel(Base):
    __tablename__ = "prescription_items"

    item_id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    prescription_id = Column(
        Uuid(as_uuid=True), ForeignKey("prescriptions.prescription_id", ondelete="CASCADE"), nullable=False, index=True
    )
    jfda_med_id = Column(Integer, ForeignKey("jfda_medications.med_id", ondelete="SET NULL"), nullable=True)
    spoken_name = Column(String(150), nullable=False)
    generic_name = Column(String(150), nullable=False)
    dosage = Column(String(100), nullable=False)
    frequency = Column(String(120), nullable=False)
    duration = Column(String(80), nullable=False)
    arabic_instructions = Column(Text, nullable=False)
    jfda_status = Column(JfdaStatusEnum, nullable=False)
    jfda_match_score = Column(Numeric(5, 2), nullable=False, default=0.00)

    prescription = relationship("PrescriptionModel", back_populates="items")


class AuditLogModel(Base):
    __tablename__ = "audit_logs"

    log_id = Column(Integer, primary_key=True, autoincrement=True)
    event_type = Column(String(80), nullable=False)
    actor_role = Column(String(30), nullable=False)
    actor_id = Column(Uuid(as_uuid=True), nullable=True)
    resource_type = Column(String(50), nullable=False)
    resource_id = Column(Uuid(as_uuid=True), nullable=True)
    ip_address = Column(INETType, nullable=True)
    event_metadata = Column("metadata", JSONBType, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


# ---------------------------------------------------------------------------
# Engine / Session Management
# ---------------------------------------------------------------------------


def build_engine(database_url: str | None = None) -> Engine:
    url = normalize_database_url(database_url or settings.database_url)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, pool_pre_ping=True, future=True, connect_args=connect_args)


engine: Engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def configure_database(database_url: str) -> None:
    """Rebind global engine and sessionmaker (used in tests or custom startup)."""
    global engine, SessionLocal
    if engine is not None:
        engine.dispose()
    engine = build_engine(database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def dispose_database() -> None:
    if engine is not None:
        engine.dispose()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db_connection() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("Database connection check failed: %s", exc)
        return False


def init_db(seed: bool | None = None) -> bool:
    """Verify/create tables (running db/schema.sql on fresh PostgreSQL) and seed demo data."""
    try:
        insp = inspect(engine)
        existing_tables = set(insp.get_table_names())
        if settings.auto_create_tables and "clinics" not in existing_tables:
            schema_sql_path = settings.artifacts_dir.parent.parent / "db" / "schema.sql"
            if engine.dialect.name == "postgresql" and schema_sql_path.exists():
                raw_sql = schema_sql_path.read_text(encoding="utf-8")
                with engine.begin() as conn:
                    conn.exec_driver_sql(raw_sql)
            else:
                Base.metadata.create_all(bind=engine)
        should_seed = settings.seed_demo_data if seed is None else seed
        if should_seed:
            with SessionLocal() as db:
                seed_jfda_medications(db)
                seed_demo_data(db)
        return True
    except Exception as exc:
        logger.error("Failed to initialize database (%s): %s", settings.database_url, exc)
        return False


def seed_jfda_medications(db: Session) -> None:
    """Populate jfda_medications table from data/artifacts/jfda_who_formulary.json if empty."""
    if db.query(JfdaMedicationModel).count() > 0:
        return
    formulary_path = settings.artifacts_dir / "jfda_who_formulary.json"
    if not formulary_path.exists():
        return
    data = json.loads(formulary_path.read_text(encoding="utf-8"))
    for med in data.get("medications", []):
        doses = med.get("standard_doses", [])
        db.add(
            JfdaMedicationModel(
                generic_name=med["generic"],
                normalized_key=med["generic"].strip().lower(),
                dosage_form=med.get("route", "oral"),
                strength=", ".join(doses),
                therapeutic_category=med.get("drug_class", "general"),
                source_list="WHO_EML_JFDA" if med.get("who_eml") else "JFDA_EML",
            )
        )
    db.commit()


# Fixed UUIDs for reproducible Flutter/Swagger demo logins
DEMO_CLINIC_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
DEMO_DOCTOR_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
DEMO_PHARMACY_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")
DEMO_PHARMACIST_ID = uuid.UUID("44444444-4444-4444-4444-444444444444")
DEMO_PATIENT_1_ID = uuid.UUID("55555555-5555-5555-5555-555555555501")
DEMO_PATIENT_2_ID = uuid.UUID("55555555-5555-5555-5555-555555555502")
DEMO_PATIENT_3_ID = uuid.UUID("55555555-5555-5555-5555-555555555503")
DEMO_PATIENT_4_ID = uuid.UUID("55555555-5555-5555-5555-555555555504")
DEMO_PATIENT_5_ID = uuid.UUID("55555555-5555-5555-5555-555555555505")


def seed_demo_data(db: Session) -> None:
    """Populate initial Jordanian clinic, doctor, pharmacy, pharmacist, and patients if empty."""
    if db.query(ClinicModel).count() > 0:
        return

    default_pw = hash_password("wasl2026")
    default_pin = hash_password("1234")

    clinic = ClinicModel(
        clinic_id=DEMO_CLINIC_ID,
        name="عيادة الوصل الشاملة — العقبة / عمّان",
        license_number="MOH-CLN-1001",
        governorate="Aqaba",
        phone="+96232010000",
    )
    doctor = DoctorModel(
        doctor_id=DEMO_DOCTOR_ID,
        clinic_id=DEMO_CLINIC_ID,
        full_name="د. سارة المهدي",
        moh_license_no="JMC-45291",
        specialty="طب الأسرة",
        email="doctor@wasl.jo",
        password_hash=default_pw,
        is_active=True,
    )
    pharmacy = PharmacyModel(
        pharmacy_id=DEMO_PHARMACY_ID,
        name="صيدلية النور",
        jpa_license_no="JPA-PH-11042",
        governorate="Aqaba",
        phone="+96232020000",
    )
    pharmacist = PharmacistModel(
        pharmacist_id=DEMO_PHARMACIST_ID,
        pharmacy_id=DEMO_PHARMACY_ID,
        full_name="ص. ماجد العتيبي",
        license_no="PH-11042",
        email="pharmacist@wasl.jo",
        password_hash=default_pw,
        is_active=True,
    )
    db.add_all([clinic, doctor, pharmacy, pharmacist])
    db.flush()

    patients = [
        PatientModel(
            patient_id=DEMO_PATIENT_1_ID,
            national_id_hash=sha256_hex("9861204571"),
            pin_4digit_hash=default_pin,
            full_name_ar="أحمد محمود الخطيب",
            phone_e164="+962791234567",
            preferred_channel="WHATSAPP",
            has_whatsapp=True,
            confirmed_allergies=["البنسلين"],
            chronic_conditions=["ارتفاع ضغط الدم", "سكري النوع الثاني", "يتناول Warfarin و Metformin"],
        ),
        PatientModel(
            patient_id=DEMO_PATIENT_2_ID,
            national_id_hash=sha256_hex("9950301224"),
            pin_4digit_hash=default_pin,
            full_name_ar="لينا خالد العبادي",
            phone_e164="+962782345678",
            preferred_channel="AUTO",
            has_whatsapp=True,
            confirmed_allergies=[],
            chronic_conditions=["التهاب مفاصل خفيف"],
        ),
        PatientModel(
            patient_id=DEMO_PATIENT_3_ID,
            national_id_hash=sha256_hex("9650812340"),
            pin_4digit_hash=default_pin,
            full_name_ar="عمر سامي النسور",
            phone_e164="+962773456789",
            preferred_channel="SMS",
            has_whatsapp=False,
            confirmed_allergies=["الأسبرين"],
            chronic_conditions=["ارتفاع ضغط الدم", "يتناول Warfarin و Amlodipine"],
        ),
        PatientModel(
            patient_id=DEMO_PATIENT_4_ID,
            national_id_hash=sha256_hex("9981245782"),
            pin_4digit_hash=default_pin,
            full_name_ar="هالة يوسف الزعبي",
            phone_e164="+962798765432",
            preferred_channel="WHATSAPP",
            has_whatsapp=True,
            confirmed_allergies=[],
            chronic_conditions=[],
        ),
        PatientModel(
            patient_id=DEMO_PATIENT_5_ID,
            national_id_hash=sha256_hex("9720412673"),
            pin_4digit_hash=default_pin,
            full_name_ar="فادي نمر الحوراني",
            phone_e164="+962785551234",
            preferred_channel="AUTO",
            has_whatsapp=True,
            confirmed_allergies=[],
            chronic_conditions=["سكري النوع الثاني", "يتناول Metformin"],
        ),
    ]
    db.add_all(patients)
    db.flush()

    db.add(
        ConsultationModel(
            doctor_id=DEMO_DOCTOR_ID,
            patient_id=DEMO_PATIENT_1_ID,
            consent_recorded=True,
            audio_purged_ram=True,
            pii_redaction_count=0,
            deidentified_transcript="المريض يشكو من صداع مستمر وإرهاق عام منذ أسبوع، ضغط الدم 150/95.",
            chief_complaint_en="Persistent headache and fatigue for one week",
            chief_complaint_ar="صداع مستمر وإرهاق عام منذ أسبوع",
            soap_subjective="مريض 47 عاماً يشكو من صداع مستمر منذ أسبوع مع إرهاق عام. لديه حساسية من البنسلين ويتناول ميتفورمين ووارفارين.",
            soap_objective="ضغط الدم: 150/95 ملم زئبق، النبض: 82/دقيقة منتظم.",
            soap_assessment="صداع توتري مع احتمال ارتفاع ضغط دم غير منضبط.",
            soap_plan="1. مسكن مناسب مع مراقبة الوارفارين.\n2. متابعة ضغط الدم خلال أسبوع.",
            icd11_codes=[{"code": "8A80.0", "title_en": "Tension-type headache", "title_ar": "صداع توتري", "confidence": 0.88}],
            negated_findings=["لا توجد أعراض عصبية بؤرية"],
            low_confidence_flags=[],
            predicted_soap_bucket="ASSESSMENT_AND_PLAN",
            ai_latency_ms=420,
            approval_status="PENDING_REVIEW",
        )
    )
    db.commit()
