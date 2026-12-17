-- =========================================================================
-- Wasl AI (وصل) — PostgreSQL Schema
-- Compliant with Jordan Personal Data Protection Law No. 24 of 2023
-- =========================================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- Custom ENUM Types
CREATE TYPE delivery_channel_enum AS ENUM ('WHATSAPP', 'SMS', 'AUTO');
CREATE TYPE approval_status_enum AS ENUM ('PENDING_REVIEW', 'APPROVED', 'REJECTED');
CREATE TYPE rx_status_enum AS ENUM ('ACTIVE', 'DISPENSED', 'EXPIRED', 'REVOKED');
CREATE TYPE jfda_status_enum AS ENUM ('VERIFIED', 'REVIEW_REQUIRED', 'UNVERIFIED');
CREATE TYPE alert_severity_enum AS ENUM ('HIGH', 'MODERATE', 'INFO');
CREATE TYPE alert_type_enum AS ENUM ('DRUG_INTERACTION', 'ALLERGY_CONFLICT', 'UNVERIFIED_DRUG', 'NEGATION_CHECK');

-- 1. Clinics & Doctors
CREATE TABLE clinics (
    clinic_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(180) NOT NULL,
    license_number  VARCHAR(80) UNIQUE NOT NULL,
    governorate     VARCHAR(60) NOT NULL DEFAULT 'Aqaba',
    phone           VARCHAR(25),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE doctors (
    doctor_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    clinic_id       UUID NOT NULL REFERENCES clinics(clinic_id) ON DELETE RESTRICT,
    full_name       VARCHAR(150) NOT NULL,
    moh_license_no  VARCHAR(80) UNIQUE NOT NULL,
    specialty       VARCHAR(100) NOT NULL,
    email           VARCHAR(150) UNIQUE NOT NULL,
    password_hash   TEXT NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Pharmacies & Pharmacists
CREATE TABLE pharmacies (
    pharmacy_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(180) NOT NULL,
    jpa_license_no  VARCHAR(80) UNIQUE NOT NULL,
    governorate     VARCHAR(60) NOT NULL DEFAULT 'Aqaba',
    phone           VARCHAR(25),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE pharmacists (
    pharmacist_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pharmacy_id     UUID NOT NULL REFERENCES pharmacies(pharmacy_id) ON DELETE RESTRICT,
    full_name       VARCHAR(150) NOT NULL,
    license_no      VARCHAR(80) UNIQUE NOT NULL,
    email           VARCHAR(150) UNIQUE NOT NULL,
    password_hash   TEXT NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Patients (Hashed National ID & 4-Digit 2FA PIN)
CREATE TABLE patients (
    patient_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    national_id_hash    VARCHAR(64) UNIQUE NOT NULL,
    pin_4digit_hash     TEXT NOT NULL,
    full_name_ar        VARCHAR(150) NOT NULL,
    phone_e164          VARCHAR(20) UNIQUE NOT NULL,
    preferred_channel   delivery_channel_enum NOT NULL DEFAULT 'AUTO',
    has_whatsapp        BOOLEAN NOT NULL DEFAULT TRUE,
    confirmed_allergies JSONB NOT NULL DEFAULT '[]'::jsonb,
    chronic_conditions  JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. JFDA & WHO Essential Medicine List Formulary
CREATE TABLE jfda_medications (
    med_id               SERIAL PRIMARY KEY,
    generic_name         VARCHAR(200) NOT NULL,
    normalized_key       VARCHAR(200) NOT NULL,
    dosage_form          VARCHAR(150),
    strength             VARCHAR(150),
    therapeutic_category VARCHAR(150),
    source_list          VARCHAR(40) NOT NULL DEFAULT 'JFDA_EML'
);

CREATE INDEX idx_jfda_normalized_key ON jfda_medications (normalized_key);

-- 5. Consultations (Zero Audio Persistence, De-Identified Text Only)
CREATE TABLE consultations (
    consultation_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    doctor_id               UUID NOT NULL REFERENCES doctors(doctor_id) ON DELETE RESTRICT,
    patient_id              UUID NOT NULL REFERENCES patients(patient_id) ON DELETE RESTRICT,
    consent_recorded        BOOLEAN NOT NULL CHECK (consent_recorded = TRUE),
    audio_purged_ram        BOOLEAN NOT NULL DEFAULT TRUE CHECK (audio_purged_ram = TRUE),
    pii_redaction_count     INT NOT NULL DEFAULT 0 CHECK (pii_redaction_count >= 0),
    deidentified_transcript TEXT NOT NULL,
    chief_complaint_en      TEXT,
    chief_complaint_ar      TEXT,
    soap_subjective         TEXT NOT NULL,
    soap_objective          TEXT NOT NULL,
    soap_assessment         TEXT NOT NULL,
    soap_plan               TEXT NOT NULL,
    icd11_codes             JSONB NOT NULL DEFAULT '[]'::jsonb,
    negated_findings        JSONB NOT NULL DEFAULT '[]'::jsonb,
    low_confidence_flags    JSONB NOT NULL DEFAULT '[]'::jsonb,
    predicted_soap_bucket   VARCHAR(40),
    ai_latency_ms           INT NOT NULL DEFAULT 0,
    approval_status         approval_status_enum NOT NULL DEFAULT 'PENDING_REVIEW',
    approved_at             TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_consultations_doctor ON consultations (doctor_id, created_at DESC);
CREATE INDEX idx_consultations_patient ON consultations (patient_id, created_at DESC);

-- 6. Clinical Safety Alerts (DDI, Allergy, Negation Verification)
CREATE TABLE clinical_safety_alerts (
    alert_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    consultation_id         UUID NOT NULL REFERENCES consultations(consultation_id) ON DELETE CASCADE,
    severity                alert_severity_enum NOT NULL,
    alert_type              alert_type_enum NOT NULL,
    message                 TEXT NOT NULL,
    acknowledged_by_doctor  BOOLEAN NOT NULL DEFAULT FALSE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_alerts_consultation ON clinical_safety_alerts (consultation_id);

-- 7. Single-Use Digital Prescriptions (RS256 JWT + 6-Digit SMS Fallback)
CREATE TABLE prescriptions (
    prescription_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    consultation_id             UUID UNIQUE NOT NULL REFERENCES consultations(consultation_id) ON DELETE RESTRICT,
    doctor_id                   UUID NOT NULL REFERENCES doctors(doctor_id) ON DELETE RESTRICT,
    patient_id                  UUID NOT NULL REFERENCES patients(patient_id) ON DELETE RESTRICT,
    dispensed_by_pharmacist_id  UUID REFERENCES pharmacists(pharmacist_id) ON DELETE RESTRICT,
    jwt_jti                     VARCHAR(64) UNIQUE NOT NULL,
    dispense_code_hash          VARCHAR(64) UNIQUE NOT NULL,
    status                      rx_status_enum NOT NULL DEFAULT 'ACTIVE',
    delivery_channel            delivery_channel_enum NOT NULL DEFAULT 'WHATSAPP',
    delivery_status             VARCHAR(40) NOT NULL DEFAULT 'QUEUED',
    arabic_patient_summary      TEXT NOT NULL,
    expires_at                  TIMESTAMPTZ NOT NULL,
    dispensed_at                TIMESTAMPTZ,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_dispensed_metadata CHECK (
        (status = 'DISPENSED' AND dispensed_by_pharmacist_id IS NOT NULL AND dispensed_at IS NOT NULL)
        OR (status <> 'DISPENSED')
    )
);

CREATE INDEX idx_rx_status_expires ON prescriptions (status, expires_at);
CREATE INDEX idx_rx_patient ON prescriptions (patient_id, created_at DESC);

-- 8. Prescription Line Items (Grounded in JFDA Formulary)
CREATE TABLE prescription_items (
    item_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    prescription_id     UUID NOT NULL REFERENCES prescriptions(prescription_id) ON DELETE CASCADE,
    jfda_med_id         INT REFERENCES jfda_medications(med_id) ON DELETE SET NULL,
    spoken_name         VARCHAR(150) NOT NULL,
    generic_name        VARCHAR(150) NOT NULL,
    dosage              VARCHAR(100) NOT NULL,
    frequency           VARCHAR(120) NOT NULL,
    duration            VARCHAR(80) NOT NULL,
    arabic_instructions TEXT NOT NULL,
    jfda_status         jfda_status_enum NOT NULL,
    jfda_match_score    NUMERIC(5,2) NOT NULL DEFAULT 0.00
);

CREATE INDEX idx_rx_items_prescription ON prescription_items (prescription_id);

-- 9. Immutable Append-Only Audit Log
CREATE TABLE audit_logs (
    log_id          BIGSERIAL PRIMARY KEY,
    event_type      VARCHAR(80) NOT NULL,
    actor_role      VARCHAR(30) NOT NULL,
    actor_id        UUID,
    resource_type   VARCHAR(50) NOT NULL,
    resource_id     UUID,
    ip_address      INET,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_audit_resource ON audit_logs (resource_type, resource_id, created_at DESC);

-- Prevent UPDATE or DELETE on audit_logs (Strict Immutability)
CREATE OR REPLACE FUNCTION prevent_audit_log_modification()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is immutable and append-only; UPDATE and DELETE are prohibited.';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_logs_immutable
BEFORE UPDATE OR DELETE ON audit_logs
FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_modification();

-- Atomic Single-Use Dispense Function (Prevents Double-Dispensing Race Conditions)
CREATE OR REPLACE FUNCTION dispense_prescription_atomic(
    p_prescription_id UUID,
    p_pharmacist_id   UUID
) RETURNS TABLE (
    success BOOLEAN,
    message TEXT,
    dispensed_timestamp TIMESTAMPTZ
) AS $$
DECLARE
    v_status rx_status_enum;
    v_expires TIMESTAMPTZ;
    v_now TIMESTAMPTZ := NOW();
BEGIN
    SELECT status, expires_at
    INTO v_status, v_expires
    FROM prescriptions
    WHERE prescription_id = p_prescription_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN QUERY SELECT FALSE, 'Prescription not found', NULL::TIMESTAMPTZ;
        RETURN;
    END IF;

    IF v_status = 'DISPENSED' THEN
        RETURN QUERY SELECT FALSE, 'Prescription already dispensed', NULL::TIMESTAMPTZ;
        RETURN;
    END IF;

    IF v_status <> 'ACTIVE' THEN
        RETURN QUERY SELECT FALSE, 'Prescription is not active (' || v_status::TEXT || ')', NULL::TIMESTAMPTZ;
        RETURN;
    END IF;

    IF v_expires < v_now THEN
        UPDATE prescriptions SET status = 'EXPIRED' WHERE prescription_id = p_prescription_id;
        RETURN QUERY SELECT FALSE, 'Prescription has expired', NULL::TIMESTAMPTZ;
        RETURN;
    END IF;

    UPDATE prescriptions
    SET status = 'DISPENSED',
        dispensed_by_pharmacist_id = p_pharmacist_id,
        dispensed_at = v_now
    WHERE prescription_id = p_prescription_id;

    INSERT INTO audit_logs (event_type, actor_role, actor_id, resource_type, resource_id, metadata)
    VALUES ('PRESCRIPTION_DISPENSED', 'PHARMACIST', p_pharmacist_id, 'PRESCRIPTION', p_prescription_id,
            jsonb_build_object('dispensed_at', v_now));

    RETURN QUERY SELECT TRUE, 'Dispensed successfully', v_now;
END;
$$ LANGUAGE plpgsql;
