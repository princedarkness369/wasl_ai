import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Check,
  FileText,
  Loader2,
  Pill,
  Plus,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  UserRound,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import { usePreferences } from '@/lib/preferences';
import { cn } from '@/lib/utils';
import type {
  AnalyzePipelineResponse,
  Consultation,
  DeliveryChannel,
  IssuedPrescription,
  MedicationInput,
  PageKey,
  SoapNote,
  UserProfile,
} from '@/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, SectionHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Toast, type ToastState } from '@/components/ui/Toast';

interface ClinicalReviewProps {
  user: UserProfile;
  token: string;
  consultations: Consultation[];
  latestAnalysis: AnalyzePipelineResponse | null;
  activeConsultationId: string | null;
  onSelectConsultation: (id: string) => void;
  onPrescriptionIssued: (rx: IssuedPrescription) => void;
  onNavigate: (page: PageKey) => void;
}

export function ClinicalReview({
  user,
  token,
  consultations,
  latestAnalysis,
  activeConsultationId,
  onSelectConsultation,
  onPrescriptionIssued,
  onNavigate,
}: ClinicalReviewProps) {
  const { t } = usePreferences();
  const active =
    consultations.find((c) => c.consultation_id === activeConsultationId) ??
    consultations.find((c) => c.approval_status === 'PENDING_REVIEW') ??
    consultations[0] ??
    null;

  const [soapDraft, setSoapDraft] = useState<SoapNote>({
    subjective: '',
    objective: '',
    assessment: '',
    plan: '',
  });
  const [meds, setMeds] = useState<MedicationInput[]>([]);
  const [patientSummary, setPatientSummary] = useState('');
  const [channel, setChannel] = useState<DeliveryChannel>('AUTO');
  const [notifyPatient, setNotifyPatient] = useState(true);
  const [acknowledgeAlerts, setAcknowledgeAlerts] = useState(false);
  const [issuing, setIssuing] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastState | null>(null);

  useEffect(() => {
    if (!active) return;
    setSoapDraft({ ...active.soap });
    setErrorMsg(null);
    setAcknowledgeAlerts(false);

    if (latestAnalysis && latestAnalysis.consultation_id === active.consultation_id) {
      setMeds(
        latestAnalysis.validated_medications.map((m) => ({
          name: m.generic_name,
          dosage: m.dosage,
          frequency: m.frequency,
          duration: m.duration,
          arabic_instructions: m.arabic_instructions,
        }))
      );
      setPatientSummary(latestAnalysis.arabic_patient_summary);
    } else {
      setMeds([]);
      setPatientSummary('يرجى الالتزام بالجرعات الموصوفة وإتمام مدة العلاج.');
    }
    setChannel(active.patient.preferred_channel || 'AUTO');
  }, [active, latestAnalysis]);

  if (!active) {
    return (
      <Card>
        <EmptyState
          icon={FileText}
          title={t('noReviewTitle')}
          description={t('noReviewDesc')}
          action={<Button onClick={() => onNavigate('consultation')}>{t('startNewConsultation')}</Button>}
        />
      </Card>
    );
  }

  const hasHighAlert = active.safety_alerts.some((a) => a.severity === 'HIGH');

  const addEmptyMed = () => {
    setMeds((prev) => [
      ...prev,
      {
        name: '',
        dosage: '500 mg',
        frequency: 'Twice daily',
        duration: '7 days',
        arabic_instructions: 'يؤخذ بعد الطعام.',
      },
    ]);
  };

  const updateMed = (index: number, patch: Partial<MedicationInput>) => {
    setMeds((prev) => prev.map((m, i) => (i === index ? { ...m, ...patch } : m)));
  };

  const removeMed = (index: number) => {
    setMeds((prev) => prev.filter((_, i) => i !== index));
  };

  const handleIssue = async () => {
    setErrorMsg(null);
    const cleanedMeds = meds.filter((m) => m.name.trim().length >= 2);
    if (cleanedMeds.length === 0) {
      setErrorMsg('Add at least one medication before issuing a digital prescription.');
      return;
    }
    if (hasHighAlert && !acknowledgeAlerts) {
      setErrorMsg('Acknowledge the high-severity clinical safety alert or adjust the medication.');
      return;
    }

    setIssuing(true);
    try {
      const issued = await api.issuePrescription(
        {
          consultation_id: active.consultation_id,
          doctor_id: user.id,
          medications: cleanedMeds,
          soap_override: soapDraft,
          arabic_patient_summary: patientSummary,
          delivery_channel: channel,
          acknowledge_safety_alerts: acknowledgeAlerts,
          notify_patient: notifyPatient,
        },
        token
      );
      onPrescriptionIssued(issued);
      setToast({ message: t('signedRxTitle'), tone: 'success' });
      onNavigate('prescription');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Failed to issue digital prescription.';
      setErrorMsg(msg);
      setToast({ message: msg, tone: 'error' });
    } finally {
      setIssuing(false);
    }
  };

  return (
    <div className="space-y-6 animate-fade-up">
      <Toast toast={toast} onDone={() => setToast(null)} />

      <div className="flex gap-3 overflow-x-auto pb-1">
        {consultations.map((c) => {
          const isCurrent = c.consultation_id === active.consultation_id;
          return (
            <button
              key={c.consultation_id}
              type="button"
              onClick={() => onSelectConsultation(c.consultation_id)}
              className={cn(
                'shrink-0 min-w-60 text-start rounded-xl border p-3.5 transition-all',
                isCurrent ? 'border-teal-500 bg-teal-500/10' : 'border-edge bg-surface hover:border-teal-500/40'
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <p className="text-sm font-bold text-ink truncate">{c.patient.full_name_ar}</p>
                <Badge tone={c.approval_status === 'APPROVED' ? 'green' : 'amber'}>
                  {c.rx_status || c.approval_status}
                </Badge>
              </div>
              <p className="text-xs text-muted mt-1.5 line-clamp-1">
                {c.chief_complaint_en || c.chief_complaint_ar || ''}
              </p>
            </button>
          );
        })}
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-3 flex items-start gap-2.5 text-sm text-red-700 dark:text-red-200"
        >
          <AlertTriangle size={18} className="shrink-0 mt-0.5 text-red-500" />
          <span>{errorMsg}</span>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-6">
          <Card>
            <SectionHeader
              title={t('patientSummary')}
              subtitle={active.chief_complaint_en || active.chief_complaint_ar || ''}
              icon={<UserRound size={18} />}
              action={
                <div className="flex gap-1.5">
                  {active.audio_purged_ram && <Badge tone="green">{t('ramPurged')}</Badge>}
                  <Badge tone="teal">
                    {active.pii_redaction_count} {t('piiRedacted')}
                  </Badge>
                </div>
              }
            />

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-4">
              <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-3.5">
                <p className="flex items-center gap-1.5 text-xs font-bold text-red-600 dark:text-red-300 mb-2">
                  <ShieldAlert size={14} /> {t('confirmedAllergies')}
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {active.patient.confirmed_allergies.length > 0 ? (
                    active.patient.confirmed_allergies.map((a) => (
                      <Badge key={a} tone="red">{a}</Badge>
                    ))
                  ) : (
                    <span className="text-xs text-muted">{t('noAllergies')}</span>
                  )}
                </div>
              </div>

              <div className="rounded-xl border border-edge bg-subtle/70 p-3.5">
                <p className="text-xs font-bold text-ink mb-2">{t('chronicAndMeds')}</p>
                <div className="flex flex-wrap gap-1.5">
                  {active.patient.chronic_conditions.length > 0 ? (
                    active.patient.chronic_conditions.map((c) => (
                      <Badge key={c} tone="navy">{c}</Badge>
                    ))
                  ) : (
                    <span className="text-xs text-muted">{t('noneRecorded')}</span>
                  )}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {active.icd11_codes.map((code) => (
                <Badge key={code.code} tone="teal">
                  ICD-11 {code.code}: {code.title_en}
                </Badge>
              ))}
              {active.negated_findings.map((nf) => (
                <Badge key={nf} tone="gray">
                  {nf}
                </Badge>
              ))}
            </div>
          </Card>

          <Card>
            <SectionHeader
              title={t('structuredSoap')}
              subtitle={t('structuredSoapSub')}
              icon={<FileText size={18} />}
            />
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {(
                [
                  { key: 'subjective', label: 'Subjective (S)' },
                  { key: 'objective', label: 'Objective (O)' },
                  { key: 'assessment', label: 'Assessment (A)' },
                  { key: 'plan', label: 'Plan (P)' },
                ] as { key: keyof SoapNote; label: string }[]
              ).map((sec) => (
                <div key={sec.key}>
                  <label className="block text-xs font-bold text-teal-600 dark:text-teal-300 mb-1.5">
                    {sec.label}
                  </label>
                  <textarea
                    rows={4}
                    value={soapDraft[sec.key]}
                    onChange={(e) => setSoapDraft((prev) => ({ ...prev, [sec.key]: e.target.value }))}
                    className="w-full rounded-xl bg-subtle border border-edge p-3 text-sm text-ink focus:outline-none focus:border-teal-500 leading-relaxed"
                  />
                </div>
              ))}
            </div>
          </Card>

          <Card>
            <SectionHeader
              title={t('medicationsTitle')}
              subtitle={t('medicationsSub')}
              icon={<Pill size={18} />}
              action={
                <Button size="sm" variant="secondary" icon={<Plus size={14} />} onClick={addEmptyMed}>
                  {t('addMedication')}
                </Button>
              }
            />

            {meds.length === 0 ? (
              <p className="text-xs text-muted">{t('noMedsAdded')}</p>
            ) : (
              <div className="space-y-3">
                {meds.map((med, idx) => (
                  <div key={idx} className="rounded-xl border border-edge bg-subtle/70 p-3.5 space-y-2.5">
                    <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5">
                      <input
                        type="text"
                        placeholder="Generic / Brand"
                        value={med.name}
                        onChange={(e) => updateMed(idx, { name: e.target.value })}
                        className="rounded-lg bg-surface border border-edge px-3 py-2 text-xs text-ink"
                      />
                      <input
                        type="text"
                        placeholder="Dosage"
                        value={med.dosage}
                        onChange={(e) => updateMed(idx, { dosage: e.target.value })}
                        className="rounded-lg bg-surface border border-edge px-3 py-2 text-xs text-ink"
                      />
                      <input
                        type="text"
                        placeholder="Frequency"
                        value={med.frequency}
                        onChange={(e) => updateMed(idx, { frequency: e.target.value })}
                        className="rounded-lg bg-surface border border-edge px-3 py-2 text-xs text-ink"
                      />
                      <div className="flex gap-2">
                        <input
                          type="text"
                          placeholder="Duration"
                          value={med.duration}
                          onChange={(e) => updateMed(idx, { duration: e.target.value })}
                          className="flex-1 rounded-lg bg-surface border border-edge px-3 py-2 text-xs text-ink"
                        />
                        <button
                          type="button"
                          onClick={() => removeMed(idx)}
                          className="p-2 rounded-lg text-red-500 hover:bg-red-500/15"
                          aria-label="Remove medication"
                        >
                          <Trash2 size={15} />
                        </button>
                      </div>
                    </div>
                    <input
                      type="text"
                      placeholder="Patient instructions"
                      value={med.arabic_instructions}
                      onChange={(e) => updateMed(idx, { arabic_instructions: e.target.value })}
                      className="w-full rounded-lg bg-surface border border-edge px-3 py-2 text-xs text-ink"
                    />
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>

        <div className="space-y-6">
          <Card>
            <SectionHeader
              title={t('safetyAlertsTitle')}
              subtitle={t('safetyAlertsSub')}
              icon={<AlertTriangle size={18} />}
            />
            {active.safety_alerts.length === 0 ? (
              <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-4 text-xs text-emerald-700 dark:text-emerald-200 flex items-center gap-2.5">
                <ShieldCheck size={18} className="text-emerald-500 shrink-0" />
                <span>{t('noAlerts')}</span>
              </div>
            ) : (
              <div className="space-y-3">
                {active.safety_alerts.map((alert, idx) => (
                  <div
                    key={idx}
                    className={cn(
                      'rounded-xl border p-3.5 text-xs space-y-1',
                      alert.severity === 'HIGH'
                        ? 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-200'
                        : alert.severity === 'MODERATE'
                          ? 'border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-200'
                          : 'border-edge bg-subtle text-muted'
                    )}
                  >
                    <Badge
                      tone={
                        alert.severity === 'HIGH'
                          ? 'red'
                          : alert.severity === 'MODERATE'
                            ? 'amber'
                            : 'navy'
                      }
                    >
                      {alert.severity} · {alert.alert_type}
                    </Badge>
                    <p className="leading-relaxed pt-1">{alert.message}</p>
                  </div>
                ))}
              </div>
            )}

            {hasHighAlert && (
              <label className="mt-4 flex items-start gap-2.5 text-xs text-red-600 dark:text-red-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={acknowledgeAlerts}
                  onChange={(e) => setAcknowledgeAlerts(e.target.checked)}
                  className="mt-0.5 rounded border-red-500 bg-subtle text-red-500"
                />
                <span>{t('acknowledgeAlert')}</span>
              </label>
            )}
          </Card>

          <Card>
            <SectionHeader
              title={t('approveSignTitle')}
              subtitle={t('approveSignSub')}
              icon={<ShieldCheck size={18} />}
            />

            <div className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-ink mb-1.5">{t('deliveryChannel')}</label>
                <select
                  value={channel}
                  onChange={(e) => setChannel(e.target.value as DeliveryChannel)}
                  className="w-full rounded-xl bg-subtle border border-edge px-3 py-2.5 text-xs text-ink"
                >
                  <option value="AUTO">AUTO</option>
                  <option value="WHATSAPP">WHATSAPP</option>
                  <option value="SMS">SMS</option>
                </select>
              </div>

              <label className="flex items-center gap-2.5 text-xs text-muted cursor-pointer">
                <input
                  type="checkbox"
                  checked={notifyPatient}
                  onChange={(e) => setNotifyPatient(e.target.checked)}
                  className="rounded border-edge bg-subtle text-teal-500"
                />
                <span>{t('notifyOnIssue')}</span>
              </label>

              <Button
                fullWidth
                size="lg"
                disabled={issuing || Boolean(active.prescription_id)}
                onClick={handleIssue}
                icon={issuing ? <Loader2 size={17} className="animate-spin" /> : <Check size={17} />}
              >
                {active.prescription_id ? t('alreadyIssuedBtn') : t('approveIssueBtn')}
              </Button>

              {active.prescription_id && (
                <Button fullWidth variant="secondary" onClick={() => onNavigate('prescription')}>
                  {t('viewIssuedRx')}
                </Button>
              )}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
