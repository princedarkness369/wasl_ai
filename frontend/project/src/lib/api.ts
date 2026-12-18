import type {
  AnalyzePipelineResponse,
  AuthSession,
  Consultation,
  DeliveryChannel,
  IssuedPrescription,
  MedicationInput,
  Patient,
  PatientPrescription,
  RedeemRxResponse,
  Role,
  SoapNote,
  TranscribeResponse,
  VerifyRxResponse,
} from '@/types';

const rawApiBase = import.meta.env.VITE_API_BASE_URL as string | undefined;
const API_BASE =
  rawApiBase !== undefined
    ? rawApiBase.replace(/\/$/, '')
    : import.meta.env.PROD
      ? ''
      : 'http://localhost:8000';

const SESSION_STORAGE_KEY = 'wasl_auth_session_v1';

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export function loadStoredSession(): AuthSession | null {
  try {
    const raw = localStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as AuthSession;
  } catch {
    return null;
  }
}

export function saveStoredSession(session: AuthSession | null): void {
  try {
    if (!session) {
      localStorage.removeItem(SESSION_STORAGE_KEY);
    } else {
      localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));
    }
  } catch {
    // storage unavailable
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers = new Headers(options.headers);
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
    });
  } catch {
    const isAr =
      typeof document !== 'undefined' && document.documentElement.lang === 'ar';
    throw new ApiError(
      isAr
        ? `تعذر الاتصال بالخادم الخلفي (${API_BASE}). تأكد من تشغيل خادم FastAPI.`
        : `Cannot reach backend API at ${API_BASE}. Ensure the FastAPI server is running.`,
      0
    );
  }

  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }

  if (!res.ok) {
    const detail =
      parsed && typeof parsed === 'object' && 'detail' in parsed
        ? (parsed as { detail: unknown }).detail
        : parsed;
    let message = `Request failed (${res.status})`;
    if (typeof detail === 'string') {
      message = detail;
    } else if (detail && typeof detail === 'object' && 'message' in detail) {
      message = String((detail as { message: unknown }).message);
    }
    throw new ApiError(message, res.status, detail);
  }

  return parsed as T;
}

export const api = {
  baseUrl: API_BASE,

  health: () =>
    request<{
      status: string;
      database_connected: boolean;
      ai_providers: {
        groq_whisper_configured: boolean;
        gemini_configured: boolean;
        gemini_model: string;
      };
    }>('/health'),

  login: (payload: {
    role: Role;
    identifier: string;
    password: string;
    login_method?: 'auto' | 'phone' | 'email_username';
  }) =>
    request<AuthSession>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  register: (payload: {
    role: Role;
    full_name: string;
    email?: string;
    password: string;
    phone?: string;
    facility_name?: string;
    license_number?: string;
    specialty?: string;
    national_id?: string;
  }) =>
    request<AuthSession>('/api/v1/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listPatients: (token?: string | null) =>
    request<Patient[]>('/api/v1/patients', {}, token),

  createPatient: (
    payload: {
      national_id: string;
      pin_4digit: string;
      full_name_ar: string;
      phone: string;
      preferred_channel?: DeliveryChannel;
      has_whatsapp?: boolean;
      confirmed_allergies?: string[];
      chronic_conditions?: string[];
    },
    token?: string | null
  ) =>
    request<Patient>(
      '/api/v1/patients',
      { method: 'POST', body: JSON.stringify(payload) },
      token
    ),

  listConsultations: (
    params?: { patient_id?: string; doctor_id?: string; approval_status?: string },
    token?: string | null
  ) => {
    const qs = new URLSearchParams();
    if (params?.patient_id) qs.set('patient_id', params.patient_id);
    if (params?.doctor_id) qs.set('doctor_id', params.doctor_id);
    if (params?.approval_status) qs.set('approval_status', params.approval_status);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<Consultation[]>(`/api/v1/consultations${suffix}`, {}, token);
  },

  transcribeAudio: (
    audioBlob: Blob,
    filename: string,
    language?: string,
    token?: string | null
  ) => {
    const form = new FormData();
    form.append('audio', audioBlob, filename);
    if (language) form.append('language', language);
    return request<TranscribeResponse>(
      '/api/v1/ai/transcribe',
      { method: 'POST', body: form },
      token
    );
  },

  analyzeTranscript: (
    payload: {
      patient_id: string;
      doctor_id: string;
      consent_recorded: boolean;
      transcript_text: string;
    },
    token?: string | null
  ) =>
    request<AnalyzePipelineResponse>(
      '/api/v1/ai/analyze-text',
      { method: 'POST', body: JSON.stringify(payload) },
      token
    ),

  issuePrescription: (
    payload: {
      consultation_id: string;
      doctor_id: string;
      medications: MedicationInput[];
      soap_override?: SoapNote;
      arabic_patient_summary?: string;
      delivery_channel?: DeliveryChannel;
      acknowledge_safety_alerts?: boolean;
      notify_patient?: boolean;
    },
    token?: string | null
  ) =>
    request<IssuedPrescription>(
      '/api/v1/rx/issue',
      { method: 'POST', body: JSON.stringify(payload) },
      token
    ),

  verifyPrescription: (
    payload: { dispense_code?: string; jwt_token?: string },
    token?: string | null
  ) =>
    request<VerifyRxResponse>(
      '/api/v1/rx/verify',
      { method: 'POST', body: JSON.stringify(payload) },
      token
    ),

  redeemPrescription: (
    payload: {
      pharmacist_id: string;
      prescription_id?: string;
      dispense_code?: string;
      jwt_token?: string;
    },
    token?: string | null
  ) =>
    request<RedeemRxResponse>(
      '/api/v1/rx/redeem',
      { method: 'POST', body: JSON.stringify(payload) },
      token
    ),

  listDoctorPrescriptions: (doctorId: string, token?: string | null) =>
    request<IssuedPrescription[]>(`/api/v1/rx/by-doctor/${doctorId}`, {}, token),

  listPatientPrescriptions: (patientId: string, token?: string | null) =>
    request<PatientPrescription[]>(`/api/v1/rx/by-patient/${patientId}`, {}, token),

  notifyPrescription: (
    prescriptionId: string,
    payload: { channel: DeliveryChannel; dispense_code?: string },
    token?: string | null
  ) =>
    request<{ sent: boolean; simulated: boolean; channel: string; to: string; preview_message?: string }>(
      `/api/v1/rx/${prescriptionId}/notify`,
      { method: 'POST', body: JSON.stringify(payload) },
      token
    ),

  voiceGuidanceUrl: (prescriptionId: string) =>
    `${API_BASE}/api/v1/rx/${prescriptionId}/voice-guidance`,

  voiceGuidanceText: (prescriptionId: string, token?: string | null) =>
    request<{ prescription_id: string; script_ar: string }>(
      `/api/v1/rx/${prescriptionId}/voice-guidance?format=text`,
      {},
      token
    ),
};
