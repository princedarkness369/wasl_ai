import { useEffect, useState } from 'react';
import {
  CirclePlay,
  CircleStop,
  Loader2,
  Pill,
  QrCode as QrIcon,
  ShieldCheck,
  Volume2,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import { usePreferences } from '@/lib/preferences';
import type { Patient, PatientPrescription, UserProfile } from '@/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, SectionHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { QrCode } from '@/components/ui/QrCode';
import { Toast, type ToastState } from '@/components/ui/Toast';

interface PatientViewProps {
  user: UserProfile;
  token: string;
  patients: Patient[];
}

export function PatientView({ user, token, patients }: PatientViewProps) {
  const { t } = usePreferences();
  const [selectedPatientId, setSelectedPatientId] = useState<string>(
    user.role === 'patient' ? user.id : patients[0]?.patient_id ?? ''
  );
  const [prescriptions, setPrescriptions] = useState<PatientPrescription[]>([]);
  const [loading, setLoading] = useState(false);
  const [playingRxId, setPlayingRxId] = useState<string | null>(null);
  const [audioEl, setAudioEl] = useState<HTMLAudioElement | null>(null);
  const [voiceScript, setVoiceScript] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastState | null>(null);

  useEffect(() => {
    if (user.role === 'patient') {
      setSelectedPatientId(user.id);
    } else if (!selectedPatientId && patients[0]) {
      setSelectedPatientId(patients[0].patient_id);
    }
  }, [user, patients, selectedPatientId]);

  useEffect(() => {
    if (!selectedPatientId) return;
    setLoading(true);
    api
      .listPatientPrescriptions(selectedPatientId, token)
      .then((rows) => setPrescriptions(rows))
      .catch((err) => {
        setToast({
          message: err instanceof ApiError ? err.message : 'Unable to load prescriptions.',
          tone: 'error',
        });
      })
      .finally(() => setLoading(false));
  }, [selectedPatientId, token]);

  useEffect(() => {
    return () => {
      audioEl?.pause();
    };
  }, [audioEl]);

  const toggleVoiceGuidance = async (rxId: string) => {
    if (playingRxId === rxId && audioEl) {
      audioEl.pause();
      setPlayingRxId(null);
      return;
    }
    audioEl?.pause();
    setVoiceScript(null);

    try {
      const url = api.voiceGuidanceUrl(rxId);
      const audio = new Audio(url);
      audio.onended = () => setPlayingRxId(null);
      audio.onerror = async () => {
        setPlayingRxId(null);
        try {
          const fallback = await api.voiceGuidanceText(rxId, token);
          setVoiceScript(fallback.script_ar);
        } catch {
          setToast({ message: 'Voice guidance audio is currently unavailable.', tone: 'error' });
        }
      };
      setAudioEl(audio);
      setPlayingRxId(rxId);
      await audio.play();
    } catch {
      setPlayingRxId(null);
      try {
        const fallback = await api.voiceGuidanceText(rxId, token);
        setVoiceScript(fallback.script_ar);
      } catch {
        setToast({ message: 'Unable to play voice guidance.', tone: 'error' });
      }
    }
  };

  return (
    <div className="space-y-6 animate-fade-up">
      <Toast toast={toast} onDone={() => setToast(null)} />

      {user.role === 'doctor' && patients.length > 0 && (
        <Card padding="sm" className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-xs font-semibold text-ink">{t('previewPatient')}</span>
          <select
            value={selectedPatientId}
            onChange={(e) => setSelectedPatientId(e.target.value)}
            className="rounded-xl bg-subtle border border-edge px-3 py-2 text-xs text-ink"
          >
            {patients.map((p) => (
              <option key={p.patient_id} value={p.patient_id}>
                {p.full_name_ar} ({p.phone_e164})
              </option>
            ))}
          </select>
        </Card>
      )}

      {loading ? (
        <Card className="flex items-center justify-center py-12 gap-2 text-sm text-muted">
          <Loader2 size={18} className="animate-spin text-teal-500" />
          {t('loadingRx')}
        </Card>
      ) : prescriptions.length === 0 ? (
        <Card>
          <EmptyState
            icon={Pill}
            title={t('noPatientRxTitle')}
            description={t('noPatientRxDesc')}
          />
        </Card>
      ) : (
        <div className="space-y-6">
          {prescriptions.map((rx) => (
            <div key={rx.prescription_id} className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              <Card className="lg:col-span-2">
                <SectionHeader
                  title={t('patientRxTitle')}
                  subtitle={new Date(rx.issued_at).toLocaleString()}
                  icon={<Pill size={18} />}
                  action={
                    <Badge tone={rx.status === 'DISPENSED' ? 'navy' : 'green'} dot>
                      {rx.status}
                    </Badge>
                  }
                />

                <div className="space-y-3 mb-5">
                  {rx.items.map((item) => (
                    <div key={item.item_id} className="rounded-xl border border-edge bg-subtle/70 p-4">
                      <div className="flex items-center justify-between gap-2">
                        <p className="text-sm font-bold text-ink">
                          {item.generic_name} · {item.dosage}
                        </p>
                        <Badge tone="teal">{item.jfda_status}</Badge>
                      </div>
                      <p className="text-xs text-muted mt-1">
                        {item.frequency} · {item.duration}
                      </p>
                      <p className="text-xs text-ink mt-2">{item.arabic_instructions}</p>
                    </div>
                  ))}
                </div>

                <div className="rounded-xl border border-edge bg-subtle p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5 text-xs text-ink">
                    <Volume2 size={17} className="text-teal-500 shrink-0" />
                    <span>{t('voiceGuidanceLabel')}</span>
                  </div>
                  <Button
                    size="sm"
                    variant={playingRxId === rx.prescription_id ? 'danger' : 'secondary'}
                    icon={
                      playingRxId === rx.prescription_id ? (
                        <CircleStop size={15} />
                      ) : (
                        <CirclePlay size={15} />
                      )
                    }
                    onClick={() => void toggleVoiceGuidance(rx.prescription_id)}
                  >
                    {playingRxId === rx.prescription_id ? t('stopAudio') : t('playGuidance')}
                  </Button>
                </div>

                {voiceScript && (
                  <p className="mt-3 rounded-xl bg-subtle border border-edge p-3 text-xs text-ink leading-relaxed">
                    {voiceScript}
                  </p>
                )}
              </Card>

              <Card className="flex flex-col items-center text-center justify-center">
                <SectionHeader
                  title={t('pickupQrTitle')}
                  subtitle={rx.delivery_channel}
                  icon={<QrIcon size={18} />}
                />
                <div className="inline-flex p-3 rounded-2xl bg-subtle border border-edge">
                  <QrCode value={rx.jwt_jti} size={160} />
                </div>
                <p className="text-xs text-muted mt-3 flex items-center gap-1.5">
                  <ShieldCheck size={14} className="text-teal-500" />
                  {t('singleUseSigned')}
                </p>
              </Card>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
