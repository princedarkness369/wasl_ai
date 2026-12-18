import { useState } from 'react';
import {
  BadgeCheck,
  Check,
  Copy,
  MessageSquare,
  Pill,
  QrCode as QrIcon,
  Send,
  ShieldCheck,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import { usePreferences } from '@/lib/preferences';
import type { DeliveryChannel, IssuedPrescription, PageKey } from '@/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, SectionHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { QrCode } from '@/components/ui/QrCode';
import { Toast, type ToastState } from '@/components/ui/Toast';

interface DigitalPrescriptionProps {
  token: string;
  issuedPrescriptions: IssuedPrescription[];
  activePrescriptionId: string | null;
  onSelectPrescription: (id: string) => void;
  onNavigate: (page: PageKey) => void;
}

export function DigitalPrescription({
  token,
  issuedPrescriptions,
  activePrescriptionId,
  onSelectPrescription,
  onNavigate,
}: DigitalPrescriptionProps) {
  const { t } = usePreferences();
  const [copiedCode, setCopiedCode] = useState(false);
  const [sending, setSending] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);

  const active =
    issuedPrescriptions.find((p) => p.prescription_id === activePrescriptionId) ??
    issuedPrescriptions[0] ??
    null;

  if (!active) {
    return (
      <Card>
        <EmptyState
          icon={QrIcon}
          title={t('noIssuedTitle')}
          description={t('noIssuedDesc')}
          action={<Button onClick={() => onNavigate('review')}>{t('openReview')}</Button>}
        />
      </Card>
    );
  }

  const copyDispenseCode = async () => {
    if (active.dispense_code === '******') {
      setToast({
        message: '6-digit code is only visible right after issue (hashed in database). Use the QR token.',
        tone: 'error',
      });
      return;
    }
    try {
      await navigator.clipboard.writeText(active.dispense_code);
      setCopiedCode(true);
      setToast({ message: t('dispenseCodeLabel'), tone: 'success' });
      setTimeout(() => setCopiedCode(false), 2000);
    } catch {
      setToast({ message: 'Clipboard copy unavailable in this browser.', tone: 'error' });
    }
  };

  const resendNotification = async (channel: DeliveryChannel) => {
    setSending(true);
    try {
      const res = await api.notifyPrescription(
        active.prescription_id,
        { channel, dispense_code: active.dispense_code },
        token
      );
      setToast({
        message: res.simulated
          ? `Notification simulated (${res.channel}) -> ${res.to}`
          : `Sent via ${res.channel} -> ${res.to}`,
        tone: 'success',
      });
    } catch (err) {
      setToast({
        message: err instanceof ApiError ? err.message : 'Notification dispatch failed.',
        tone: 'error',
      });
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="space-y-6 animate-fade-up">
      <Toast toast={toast} onDone={() => setToast(null)} />

      {issuedPrescriptions.length > 1 && (
        <div className="flex gap-3 overflow-x-auto pb-1">
          {issuedPrescriptions.map((rx) => (
            <button
              key={rx.prescription_id}
              type="button"
              onClick={() => onSelectPrescription(rx.prescription_id)}
              className={`shrink-0 min-w-56 text-start rounded-xl border p-3.5 transition-all ${
                rx.prescription_id === active.prescription_id
                  ? 'border-teal-500 bg-teal-500/10'
                  : 'border-edge bg-surface hover:border-teal-500/40'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="num text-xs font-bold text-ink">{rx.dispense_code}</span>
                <Badge tone={rx.status === 'DISPENSED' ? 'navy' : 'green'}>{rx.status}</Badge>
              </div>
              <p className="text-[11px] text-muted mt-1 truncate">{rx.prescription_id}</p>
            </button>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card className="lg:col-span-2">
          <SectionHeader
            title={t('signedRxTitle')}
            subtitle={active.prescription_id}
            icon={<BadgeCheck size={18} />}
            action={
              <Badge tone={active.status === 'DISPENSED' ? 'navy' : 'green'} dot>
                {active.status}
              </Badge>
            }
          />

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-6">
            <div className="rounded-xl bg-subtle border border-edge p-3.5">
              <p className="text-[11px] text-muted">{t('dispenseCodeLabel')}</p>
              <div className="flex items-center justify-between mt-1">
                <span className="num font-display text-xl font-extrabold text-teal-600 dark:text-teal-300 tracking-widest">
                  {active.dispense_code}
                </span>
                <button
                  type="button"
                  onClick={copyDispenseCode}
                  className="p-1.5 rounded-lg text-muted hover:text-teal-500 hover:bg-surface"
                  aria-label="Copy dispense code"
                >
                  {copiedCode ? <Check size={15} /> : <Copy size={15} />}
                </button>
              </div>
            </div>

            <div className="rounded-xl bg-subtle border border-edge p-3.5">
              <p className="text-[11px] text-muted">{t('signatureJtiLabel')}</p>
              <p className="num text-xs font-semibold text-ink mt-1.5 truncate">
                RS256 · {active.jwt_jti}
              </p>
            </div>

            <div className="rounded-xl bg-subtle border border-edge p-3.5">
              <p className="text-[11px] text-muted">{t('deliveryStatusLabel')}</p>
              <p className="text-xs font-semibold text-ink mt-1.5">
                {active.delivery_channel} · {active.delivery_status}
              </p>
            </div>
          </div>

          <h3 className="text-xs font-bold uppercase tracking-wider text-muted mb-3">
            {t('prescribedMedsLabel')}
          </h3>
          <div className="space-y-2.5">
            {active.items.map((item, idx) => (
              <div
                key={idx}
                className="rounded-xl border border-edge bg-subtle/70 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
              >
                <div className="flex items-start gap-3">
                  <span className="w-9 h-9 rounded-xl bg-teal-500/15 text-teal-600 dark:text-teal-300 flex items-center justify-center shrink-0">
                    <Pill size={17} />
                  </span>
                  <div>
                    <p className="text-sm font-bold text-ink">
                      {item.generic_name} ({item.dosage})
                    </p>
                    <p className="text-xs text-muted mt-0.5">
                      {item.frequency} · {item.duration}
                    </p>
                    <p className="text-xs text-ink mt-1">{item.arabic_instructions}</p>
                  </div>
                </div>
                <Badge tone={item.jfda_status === 'VERIFIED' ? 'green' : 'amber'}>
                  JFDA: {item.jfda_status}
                </Badge>
              </div>
            ))}
          </div>
        </Card>

        <Card className="flex flex-col items-center text-center justify-between">
          <div className="w-full">
            <SectionHeader
              title={t('pharmacyQrTitle')}
              subtitle={t('pharmacyQrSub')}
              icon={<ShieldCheck size={18} />}
            />
            <div className="inline-flex p-3 rounded-2xl bg-subtle border border-edge mx-auto">
              <QrCode value={active.qr_payload} size={180} />
            </div>
            <p className="text-xs text-muted mt-3">
              {new Date(active.expires_at).toLocaleString()}
            </p>
          </div>

          <div className="w-full space-y-2.5 mt-6">
            <Button
              fullWidth
              variant="secondary"
              disabled={sending}
              icon={<MessageSquare size={15} />}
              onClick={() => resendNotification('WHATSAPP')}
            >
              {t('sendWhatsapp')}
            </Button>
            <Button
              fullWidth
              variant="ghost"
              disabled={sending}
              icon={<Send size={15} />}
              onClick={() => resendNotification('SMS')}
            >
              {t('sendSms')}
            </Button>
            <Button fullWidth onClick={() => onNavigate('pharmacy')}>
              {t('openPharmacyPortal')}
            </Button>
          </div>
        </Card>
      </div>
    </div>
  );
}
