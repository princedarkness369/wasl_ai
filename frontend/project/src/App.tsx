import { useCallback, useEffect, useState } from 'react';
import { AlertCircle, Loader2 } from 'lucide-react';
import { api, ApiError, loadStoredSession, saveStoredSession } from '@/lib/api';
import { usePreferences } from '@/lib/preferences';
import type {
  AnalyzePipelineResponse,
  AuthSession,
  Consultation,
  IssuedPrescription,
  PageKey,
  Patient,
  Role,
} from '@/types';
import { AppShell } from '@/components/layout/AppShell';
import { ClinicalReview } from '@/pages/ClinicalReview';
import { Dashboard } from '@/pages/Dashboard';
import { DigitalPrescription } from '@/pages/DigitalPrescription';
import { Login } from '@/pages/Login';
import { NewConsultation } from '@/pages/NewConsultation';
import { PatientView } from '@/pages/PatientView';
import { PharmacistPortal } from '@/pages/PharmacistPortal';

const rolePages: Record<Role, PageKey[]> = {
  doctor: ['dashboard', 'consultation', 'review', 'prescription', 'pharmacy', 'patient'],
  patient: ['patient'],
  pharmacist: ['pharmacy'],
};

const roleHome: Record<Role, PageKey> = {
  doctor: 'dashboard',
  patient: 'patient',
  pharmacist: 'pharmacy',
};

export default function App() {
  const { t } = usePreferences();
  const [session, setSession] = useState<AuthSession | null>(() => loadStoredSession());
  const [page, setPage] = useState<PageKey>(() =>
    session ? roleHome[session.user.role] : 'dashboard'
  );

  const [patients, setPatients] = useState<Patient[]>([]);
  const [consultations, setConsultations] = useState<Consultation[]>([]);
  const [selectedPatientId, setSelectedPatientId] = useState<string | null>(null);
  const [activeConsultationId, setActiveConsultationId] = useState<string | null>(null);
  const [latestAnalysis, setLatestAnalysis] = useState<AnalyzePipelineResponse | null>(null);
  const [issuedPrescriptions, setIssuedPrescriptions] = useState<IssuedPrescription[]>([]);
  const [activePrescriptionId, setActivePrescriptionId] = useState<string | null>(null);

  const [loadingWorkspace, setLoadingWorkspace] = useState(false);
  const [workspaceError, setWorkspaceError] = useState<string | null>(null);

  const loadClinicalData = useCallback(async (auth: AuthSession) => {
    setLoadingWorkspace(true);
    setWorkspaceError(null);
    try {
      if (auth.user.role === 'doctor') {
        const [pts, consults, doctorRxs] = await Promise.all([
          api.listPatients(auth.access_token),
          api.listConsultations({}, auth.access_token),
          api.listDoctorPrescriptions(auth.user.id, auth.access_token),
        ]);
        setPatients(pts);
        setConsultations(consults);
        setIssuedPrescriptions((prev) => {
          const codeById = new Map(prev.map((rx) => [rx.prescription_id, rx.dispense_code]));
          return doctorRxs.map((rx) => {
            const localCode = codeById.get(rx.prescription_id);
            return localCode && localCode !== '******'
              ? { ...rx, dispense_code: localCode }
              : rx;
          });
        });
        if (pts[0]) setSelectedPatientId((prev) => prev ?? pts[0].patient_id);
        if (consults[0]) setActiveConsultationId((prev) => prev ?? consults[0].consultation_id);
      }
    } catch (err) {
      setWorkspaceError(
        err instanceof ApiError ? err.message : 'Unable to load workspace data from backend.'
      );
    } finally {
      setLoadingWorkspace(false);
    }
  }, []);

  useEffect(() => {
    if (session) {
      void loadClinicalData(session);
    }
  }, [session, loadClinicalData]);

  const navigate = (next: PageKey) => {
    if (!session) return;
    const allowed = rolePages[session.user.role];
    setPage(allowed.includes(next) ? next : roleHome[session.user.role]);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleAuthenticated = (auth: AuthSession) => {
    saveStoredSession(auth);
    setSession(auth);
    setPage(roleHome[auth.user.role]);
    window.history.replaceState(null, '', `/${auth.user.role}/dashboard`);
  };

  const handleLogout = () => {
    saveStoredSession(null);
    setSession(null);
    setPatients([]);
    setConsultations([]);
    setLatestAnalysis(null);
    setIssuedPrescriptions([]);
    setPage('dashboard');
    window.history.replaceState(null, '', '/');
  };

  const handleSelectConsultation = (consultationId: string) => {
    setActiveConsultationId(consultationId);
    const matched = consultations.find((c) => c.consultation_id === consultationId);
    if (matched?.prescription_id) {
      setActivePrescriptionId(matched.prescription_id);
    }
  };

  const handleAnalysisComplete = (result: AnalyzePipelineResponse) => {
    setLatestAnalysis(result);
    setActiveConsultationId(result.consultation_id);
    if (session) {
      void loadClinicalData(session);
    }
  };

  const handlePrescriptionIssued = (rx: IssuedPrescription) => {
    setIssuedPrescriptions((prev) => [
      rx,
      ...prev.filter((p) => p.prescription_id !== rx.prescription_id),
    ]);
    setActivePrescriptionId(rx.prescription_id);
    if (session) {
      void loadClinicalData(session);
    }
  };

  if (!session) {
    return <Login onAuthenticated={handleAuthenticated} />;
  }

  const currentPage = rolePages[session.user.role].includes(page)
    ? page
    : roleHome[session.user.role];

  return (
    <AppShell
      user={session.user}
      page={currentPage}
      onNavigate={navigate}
      onLogout={handleLogout}
    >
      {workspaceError && (
        <div
          role="alert"
          className="mb-6 rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-3 flex items-center justify-between gap-3 text-xs text-red-700 dark:text-red-200"
        >
          <span className="flex items-center gap-2">
            <AlertCircle size={16} className="text-red-500 shrink-0" />
            {workspaceError}
          </span>
          <button
            type="button"
            onClick={() => void loadClinicalData(session)}
            className="text-teal-600 dark:text-teal-300 font-semibold hover:underline shrink-0"
          >
            {t('retry')}
          </button>
        </div>
      )}

      {loadingWorkspace && consultations.length === 0 && session.user.role === 'doctor' ? (
        <div className="flex items-center justify-center py-20 gap-2.5 text-sm text-muted">
          <Loader2 size={20} className="animate-spin text-teal-500" />
          {t('connectingBackend')}
        </div>
      ) : (
        <>
          {currentPage === 'dashboard' && (
            <Dashboard
              user={session.user}
              consultations={consultations}
              onSelectConsultation={handleSelectConsultation}
              onNavigate={navigate}
            />
          )}
          {currentPage === 'consultation' && (
            <NewConsultation
              user={session.user}
              token={session.access_token}
              patients={patients}
              selectedPatientId={selectedPatientId}
              onSelectPatient={setSelectedPatientId}
              onPatientCreated={(p) => setPatients((prev) => [p, ...prev])}
              onAnalysisComplete={handleAnalysisComplete}
              onNavigate={navigate}
            />
          )}
          {currentPage === 'review' && (
            <ClinicalReview
              user={session.user}
              token={session.access_token}
              consultations={consultations}
              latestAnalysis={latestAnalysis}
              activeConsultationId={activeConsultationId}
              onSelectConsultation={setActiveConsultationId}
              onPrescriptionIssued={handlePrescriptionIssued}
              onNavigate={navigate}
            />
          )}
          {currentPage === 'prescription' && (
            <DigitalPrescription
              token={session.access_token}
              issuedPrescriptions={issuedPrescriptions}
              activePrescriptionId={activePrescriptionId}
              onSelectPrescription={setActivePrescriptionId}
              onNavigate={navigate}
            />
          )}
          {currentPage === 'pharmacy' && (
            <PharmacistPortal user={session.user} token={session.access_token} />
          )}
          {currentPage === 'patient' && (
            <PatientView user={session.user} token={session.access_token} patients={patients} />
          )}
        </>
      )}
    </AppShell>
  );
}
