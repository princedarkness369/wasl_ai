export type PageKey =
  | 'dashboard'
  | 'consultation'
  | 'review'
  | 'prescription'
  | 'pharmacy'
  | 'patient';

export type Role = 'doctor' | 'patient' | 'pharmacist';

export type DeliveryChannel = 'WHATSAPP' | 'SMS' | 'AUTO';
export type ApprovalStatus = 'PENDING_REVIEW' | 'APPROVED' | 'REJECTED';
export type RxStatus = 'ACTIVE' | 'DISPENSED' | 'EXPIRED' | 'REVOKED';
export type JfdaStatus = 'VERIFIED' | 'REVIEW_REQUIRED' | 'UNVERIFIED';
export type AlertSeverity = 'HIGH' | 'MODERATE' | 'INFO';
export type AlertType =
  | 'DRUG_INTERACTION'
  | 'ALLERGY_CONFLICT'
  | 'UNVERIFIED_DRUG'
  | 'NEGATION_CHECK';

export interface UserProfile {
  id: string;
  role: Role;
  full_name: string;
  email?: string | null;
  phone_e164?: string | null;
  license_number?: string | null;
  facility_name?: string | null;
  specialty?: string | null;
}

export interface AuthSession {
  access_token: string;
  token_type: string;
  user: UserProfile;
}

export interface Patient {
  patient_id: string;
  full_name_ar: string;
  phone_e164: string;
  preferred_channel: DeliveryChannel;
  has_whatsapp: boolean;
  confirmed_allergies: string[];
  chronic_conditions: string[];
}

export interface SoapNote {
  subjective: string;
  objective: string;
  assessment: string;
  plan: string;
}

export interface ICD11Code {
  code: string;
  title_en: string;
  title_ar: string;
  confidence: number;
}

export interface SafetyAlert {
  severity: AlertSeverity;
  alert_type: AlertType;
  message: string;
  drugs_involved?: string[];
}

export interface MedicationInput {
  name: string;
  dosage: string;
  frequency: string;
  duration: string;
  arabic_instructions: string;
}

export interface MedicationValidated {
  jfda_med_id?: number | null;
  spoken_name: string;
  generic_name: string;
  arabic_name: string;
  dosage: string;
  frequency: string;
  duration: string;
  arabic_instructions: string;
  jfda_status: JfdaStatus;
  jfda_match_score: number;
  who_eml_listed?: boolean;
  drug_class?: string;
}

export interface TranscriptSegment {
  start_sec: number;
  end_sec: number;
  text: string;
}

export interface TranscribeResponse {
  stt_provider: string;
  audio_purged_ram: boolean;
  transcript: string;
  deidentified_transcript: string;
  pii_redaction_count: number;
  pii_redaction_types: string[];
  normalized_dialect_terms: Record<string, string>;
  segments: TranscriptSegment[];
}

export interface AnalyzePipelineResponse {
  consultation_id: string;
  patient_id: string;
  doctor_id: string;
  consent_recorded: boolean;
  audio_purged_ram: boolean;
  pii_redaction_count: number;
  pii_redaction_types: string[];
  deidentified_transcript: string;
  normalized_dialect_terms: Record<string, string>;
  chief_complaint_en: string | null;
  chief_complaint_ar: string | null;
  soap: SoapNote;
  icd11_codes: ICD11Code[];
  negated_findings: string[];
  low_confidence_flags: string[];
  predicted_soap_bucket: string | null;
  ai_latency_ms: number;
  stt_provider: string;
  llm_provider: string;
  validated_medications: MedicationValidated[];
  safety_alerts: SafetyAlert[];
  arabic_patient_summary: string;
  approval_status: ApprovalStatus;
}

export interface Consultation {
  consultation_id: string;
  patient: Patient;
  doctor_id: string;
  consent_recorded: boolean;
  audio_purged_ram: boolean;
  pii_redaction_count: number;
  deidentified_transcript: string;
  chief_complaint_en: string | null;
  chief_complaint_ar: string | null;
  soap: SoapNote;
  icd11_codes: ICD11Code[];
  negated_findings: string[];
  low_confidence_flags: string[];
  predicted_soap_bucket: string | null;
  ai_latency_ms: number;
  approval_status: ApprovalStatus;
  safety_alerts: SafetyAlert[];
  prescription_id: string | null;
  rx_status: RxStatus | null;
  created_at: string | null;
}

export interface IssuedPrescription {
  prescription_id: string;
  consultation_id: string;
  jwt_jti: string;
  dispense_code: string;
  jwt_token: string;
  qr_payload: string;
  status: RxStatus;
  delivery_channel: DeliveryChannel;
  delivery_status: string;
  arabic_patient_summary: string;
  issued_at: string;
  expires_at: string;
  items: MedicationValidated[];
  safety_alerts: SafetyAlert[];
  notification_result?: Record<string, unknown> | null;
}

export interface VerifyRxResponse {
  valid: boolean;
  signature_verified: boolean;
  status: string;
  prescription_id: string | null;
  consultation_id: string | null;
  patient_name_ar: string | null;
  confirmed_allergies: string[];
  doctor_name: string | null;
  clinic_name: string | null;
  items: MedicationValidated[];
  safety_alerts: SafetyAlert[];
  expires_at: string | null;
  dispensed_at: string | null;
  message_ar: string;
}

export interface RedeemRxResponse {
  success: boolean;
  prescription_id: string | null;
  status: string;
  dispensed_at: string | null;
  message: string;
  message_ar: string;
}

export interface PatientPrescription {
  prescription_id: string;
  consultation_id: string;
  jwt_jti: string;
  status: RxStatus;
  delivery_channel: DeliveryChannel;
  delivery_status: string;
  arabic_patient_summary: string;
  issued_at: string;
  expires_at: string;
  dispensed_at: string | null;
  items: {
    item_id: string;
    spoken_name: string;
    generic_name: string;
    dosage: string;
    frequency: string;
    duration: string;
    arabic_instructions: string;
    jfda_status: JfdaStatus;
    jfda_match_score: number;
  }[];
}
