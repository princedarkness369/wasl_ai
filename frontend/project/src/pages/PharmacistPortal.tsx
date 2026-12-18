import { useState } from 'react';
import {
  AlertTriangle,
  BadgeCheck,
  Check,
  CircleCheckBig,
  CircleX,
  Loader2,
  Pill,
  ScanLine,
  ShieldCheck,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import { usePreferences } from '@/lib/preferences';
import type { UserProfile, VerifyRxResponse } from '@/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, SectionHeader } from '@/components/ui/Card';
import { Toast, type ToastState } from '@/components/ui/Toast';

interface PharmacistPortalProps {
  user: UserProfile;
  token: string;
}

export function PharmacistPortal({ user, token }: PharmacistPortalProps) {
  const { t } = usePreferences();
  const [dispenseCode, setDispenseCode] = useState('');
  const [jwtToken, setJwtToken] = useState('');
  const [loading, setLoading] = useState(false);
  const [dispensing, setDispensing] = useState(false);
  const [verified, setVerified] = useState<VerifyRxResponse | null>(null);
  const [toast, setToast] = useState<ToastState | null>(null);

  const extractJwtToken = (raw: string): string | undefined => {
    const trimmed = raw.trim();
    if (!trimmed) return undefined;
    if (trimmed.startsWith('{')) {
      try {
        const parsed = JSON.parse(trimmed) as { jwt?: string };
        if (parsed.jwt) return parsed.jwt.trim();
      } catch {
        // fall through with raw string
      }
    }
    return trimmed;
  };

  const handleVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanedJwt = extractJwtToken(jwtToken);
    if (!dispenseCode.trim() && !cleanedJwt) {
      setToast({ message: t('verifyRxSub'), tone: 'error' });
      return;
    }

    setLoading(true);
    try {
      const res = await api.verifyPrescription(
        {
          dispense_code: dispenseCode.trim() || undefined,
          jwt_token: cleanedJwt,
        },
        token
      );
      setVerified(res);
      setToast({
        message: res.valid ? t('validReady') : `${t('cannotDispense')} (${res.status})`,
        tone: res.valid ? 'success' : 'error',
      });
    } catch (err) {
      setVerified(null);
      setToast({
        message: err instanceof ApiError ? err.message : 'Verification request failed.',
        tone: 'error',
      });
    } finally {
      setLoading(false);
    }
  };

  const handleRedeem = async () => {
    if (!verified?.prescription_id) return;
    setDispensing(true);
    try {
      const res = await api.redeemPrescription(
        {
          pharmacist_id: user.id,
          prescription_id: verified.prescription_id,
          dispense_code: dispenseCode.trim() || undefined,
          jwt_token: extractJwtToken(jwtToken),
        },
        token
      );
      setToast({
        message: res.success ? res.message : res.message,
        tone: res.success ? 'success' : 'error',
      });
      if (res.success) {
        setVerified((prev) =>
          prev ? { ...prev, valid: false, status: 'DISPENSED', dispensed_at: res.dispensed_at } : prev
        );
      }
    } catch (err) {
      setToast({
        message: err instanceof ApiError ? err.message : 'Dispense transaction failed.',
        tone: 'error',
      });
    } finally {
      setDispensing(false);
    }
  };

  return (
    <div className="space-y-6 animate-fade-up">
      <Toast toast={toast} onDone={() => setToast(null)} />

      <div className="grid grid-cols-1 lg:grid-cols-5 gap-6">
        <Card className="lg:col-span-2">
          <SectionHeader
            title={t('verifyRxTitle')}
            subtitle={t('verifyRxSub')}
            icon={<ScanLine size={18} />}
          />
          <form onSubmit={handleVerify} className="space-y-4">
            <div>
              <label className="block text-xs font-semibold text-ink mb-1.5">{t('sixDigitLabel')}</label>
              <input
                type="text"
                maxLength={6}
                value={dispenseCode}
                onChange={(e) => setDispenseCode(e.target.value)}
                placeholder="482910"
                className="num w-full rounded-xl bg-subtle border border-edge px-3.5 py-2.5 text-base font-bold tracking-widest text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-ink mb-1.5">{t('pasteJwtLabel')}</label>
              <textarea
                rows={4}
                value={jwtToken}
                onChange={(e) => setJwtToken(e.target.value)}
                placeholder="eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9..."
                className="w-full rounded-xl bg-subtle border border-edge p-3 text-xs text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
              />
            </div>

            <Button type="submit" fullWidth size="lg" disabled={loading}>
              {loading ? (
                <>
                  <Loader2 size={17} className="animate-spin" />
                  {t('verifyingBtn')}
                </>
              ) : (
                t('verifyBtn')
              )}
            </Button>
          </form>
        </Card>

        <Card className="lg:col-span-3">
          <SectionHeader
            title={t('dispenseSummaryTitle')}
            subtitle={user.facility_name || t('brandTag')}
            icon={<ShieldCheck size={18} />}
            action={
              verified && (
                <Badge tone={verified.valid ? 'green' : 'red'} dot>
                  {verified.status}
                </Badge>
              )
            }
          />

          {!verified ? (
            <div className="py-12 text-center text-sm text-muted">{t('pharmacyPlaceholder')}</div>
          ) : (
            <div className="space-y-5">
              <div
                className={`rounded-xl border p-4 flex items-start gap-3 ${
                  verified.valid
                    ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-200'
                    : 'border-red-500/35 bg-red-500/10 text-red-700 dark:text-red-200'
                }`}
              >
                {verified.valid ? (
                  <CircleCheckBig size={20} className="text-emerald-500 shrink-0 mt-0.5" />
                ) : (
                  <CircleX size={20} className="text-red-500 shrink-0 mt-0.5" />
                )}
                <div className="text-xs space-y-1">
                  <p className="font-bold">
                    {verified.valid ? t('validReady') : `${t('cannotDispense')} (${verified.status})`}
                  </p>
                  <p>
                    RS256: {verified.signature_verified ? 'Verified' : 'Unverified'}
                    {verified.dispensed_at ? ` · ${new Date(verified.dispensed_at).toLocaleString()}` : ''}
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                <div className="rounded-xl bg-subtle border border-edge p-3.5">
                  <p className="text-muted">{t('rolePatient')}</p>
                  <p className="text-sm font-bold text-ink mt-1">{verified.patient_name_ar || '—'}</p>
                  {verified.confirmed_allergies.length > 0 && (
                    <div className="flex flex-wrap gap-1 mt-2">
                      {verified.confirmed_allergies.map((a) => (
                        <Badge key={a} tone="red">{a}</Badge>
                      ))}
                    </div>
                  )}
                </div>

                <div className="rounded-xl bg-subtle border border-edge p-3.5">
                  <p className="text-muted">{t('roleDoctor')}</p>
                  <p className="text-sm font-bold text-ink mt-1">{verified.doctor_name || '—'}</p>
                  <p className="text-muted mt-0.5">{verified.clinic_name || ''}</p>
                </div>
              </div>

              {verified.safety_alerts.length > 0 && (
                <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 space-y-1.5">
                  <p className="text-xs font-bold text-amber-700 dark:text-amber-300 flex items-center gap-1.5">
                    <AlertTriangle size={14} /> {t('safetyAlertsTitle')}
                  </p>
                  {verified.safety_alerts.map((a, idx) => (
                    <p key={idx} className="text-xs text-amber-800 dark:text-amber-100">
                      [{a.severity}] {a.message}
                    </p>
                  ))}
                </div>
              )}

              <div className="space-y-2">
                {verified.items.map((item, idx) => (
                  <div
                    key={idx}
                    className="rounded-xl border border-edge bg-subtle/70 p-3.5 flex items-center justify-between gap-3"
                  >
                    <div className="flex items-center gap-3">
                      <Pill size={17} className="text-teal-500 shrink-0" />
                      <div>
                        <p className="text-sm font-bold text-ink">
                          {item.generic_name} · {item.dosage}
                        </p>
                        <p className="text-xs text-muted">
                          {item.frequency} · {item.duration}
                        </p>
                      </div>
                    </div>
                    <Badge tone={item.jfda_status === 'VERIFIED' ? 'green' : 'amber'}>
                      <BadgeCheck size={11} /> {item.jfda_status}
                    </Badge>
                  </div>
                ))}
              </div>

              {verified.valid && (
                <Button
                  fullWidth
                  size="lg"
                  disabled={dispensing}
                  onClick={handleRedeem}
                  icon={dispensing ? <Loader2 size={17} className="animate-spin" /> : <Check size={17} />}
                >
                  {dispensing ? t('recordingDispense') : t('confirmDispense')}
                </Button>
              )}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
