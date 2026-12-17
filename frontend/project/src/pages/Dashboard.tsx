import { useMemo, useState } from 'react';
import {
  ArrowRight,
  ClipboardCheck,
  Clock,
  FileCheck2,
  Search,
  ShieldCheck,
  Stethoscope,
  UserRound,
} from 'lucide-react';
import { usePreferences } from '@/lib/preferences';
import { cn } from '@/lib/utils';
import type { Consultation, PageKey, UserProfile } from '@/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, SectionHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';

interface DashboardProps {
  user: UserProfile;
  consultations: Consultation[];
  onSelectConsultation: (consultationId: string) => void;
  onNavigate: (page: PageKey) => void;
}

type StatusFilter = 'ALL' | 'PENDING_REVIEW' | 'ACTIVE_RX' | 'DISPENSED';

export function Dashboard({
  user,
  consultations,
  onSelectConsultation,
  onNavigate,
}: DashboardProps) {
  const { t } = usePreferences();
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<StatusFilter>('ALL');

  const counts = useMemo(() => {
    let pending = 0;
    let activeRx = 0;
    let dispensed = 0;
    for (const c of consultations) {
      if (c.rx_status === 'DISPENSED') dispensed += 1;
      else if (c.rx_status === 'ACTIVE' || c.approval_status === 'APPROVED') activeRx += 1;
      else pending += 1;
    }
    return { pending, activeRx, dispensed };
  }, [consultations]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return consultations.filter((c) => {
      if (filter === 'PENDING_REVIEW' && (c.approval_status !== 'PENDING_REVIEW' || c.rx_status)) {
        return false;
      }
      if (filter === 'ACTIVE_RX' && c.rx_status !== 'ACTIVE' && c.approval_status !== 'APPROVED') {
        return false;
      }
      if (filter === 'DISPENSED' && c.rx_status !== 'DISPENSED') {
        return false;
      }
      if (!q) return true;
      return (
        c.patient.full_name_ar.toLowerCase().includes(q) ||
        (c.chief_complaint_en || '').toLowerCase().includes(q) ||
        (c.chief_complaint_ar || '').toLowerCase().includes(q) ||
        c.patient.phone_e164.toLowerCase().includes(q)
      );
    });
  }, [consultations, filter, search]);

  return (
    <div className="space-y-6 animate-fade-up">
      <div className="rounded-2xl bg-surface border border-edge p-6 sm:p-8 shadow-card">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-6">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full bg-teal-500/15 text-teal-700 dark:text-teal-300 ring-1 ring-inset ring-teal-500/30 px-3 py-1 text-xs font-semibold">
              <ShieldCheck size={14} />
              {t('zeroRetentionTag')}
            </div>
            <h2 className="font-display text-2xl sm:text-3xl font-extrabold text-ink mt-3">
              {t('welcome')} {user.full_name}
            </h2>
            <p className="text-sm text-muted mt-1.5 max-w-xl">
              {t('pendingReviewCount')}: <span className="num font-bold text-ink">{counts.pending}</span> ·{' '}
              {t('activeRxCount')}: <span className="num font-bold text-ink">{counts.activeRx}</span>
            </p>
          </div>
          <div className="flex flex-wrap gap-3 shrink-0">
            <Button size="lg" icon={<Stethoscope size={17} />} onClick={() => onNavigate('consultation')}>
              {t('startNewConsultation')}
            </Button>
            <Button
              size="lg"
              variant="ghost"
              icon={<ClipboardCheck size={17} />}
              onClick={() => onNavigate('review')}
            >
              {t('reviewQueue')}
            </Button>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Card padding="sm" className="flex items-center justify-between">
          <div>
            <p className="text-xs font-semibold text-muted">{t('pendingReviewCount')}</p>
            <p className="num font-display text-2xl font-extrabold text-ink mt-1">{counts.pending}</p>
          </div>
          <span className="w-10 h-10 rounded-xl bg-amber-500/15 text-amber-600 dark:text-amber-300 flex items-center justify-center">
            <Clock size={20} />
          </span>
        </Card>
        <Card padding="sm" className="flex items-center justify-between">
          <div>
            <p className="text-xs font-semibold text-muted">{t('activeRxCount')}</p>
            <p className="num font-display text-2xl font-extrabold text-ink mt-1">{counts.activeRx}</p>
          </div>
          <span className="w-10 h-10 rounded-xl bg-teal-500/15 text-teal-600 dark:text-teal-300 flex items-center justify-center">
            <FileCheck2 size={20} />
          </span>
        </Card>
        <Card padding="sm" className="flex items-center justify-between">
          <div>
            <p className="text-xs font-semibold text-muted">{t('dispensedCount')}</p>
            <p className="num font-display text-2xl font-extrabold text-ink mt-1">{counts.dispensed}</p>
          </div>
          <span className="w-10 h-10 rounded-xl bg-emerald-500/15 text-emerald-600 dark:text-emerald-300 flex items-center justify-center">
            <ShieldCheck size={20} />
          </span>
        </Card>
      </div>

      <Card>
        <SectionHeader
          title={t('recentTitle')}
          subtitle={t('recentSub')}
          icon={<UserRound size={18} />}
        />

        <div className="flex flex-col sm:flex-row gap-3 mb-5">
          <div className="relative flex-1">
            <Search size={16} className="absolute start-3.5 top-1/2 -translate-y-1/2 text-muted" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t('searchPlaceholder')}
              className="w-full rounded-xl bg-subtle border border-edge ps-10 pe-3.5 py-2 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
            />
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(
              [
                { key: 'ALL', label: t('filterAll') },
                { key: 'PENDING_REVIEW', label: t('filterPending') },
                { key: 'ACTIVE_RX', label: t('filterActive') },
                { key: 'DISPENSED', label: t('filterDispensed') },
              ] as { key: StatusFilter; label: string }[]
            ).map((tab) => (
              <button
                key={tab.key}
                type="button"
                onClick={() => setFilter(tab.key)}
                className={cn(
                  'px-3 py-2 rounded-xl text-xs font-semibold border transition-colors',
                  filter === tab.key
                    ? 'bg-teal-600/20 text-teal-700 dark:text-teal-300 border-teal-500/40'
                    : 'bg-subtle text-muted border-edge hover:text-ink'
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {filtered.length === 0 ? (
          <EmptyState
            icon={Stethoscope}
            title={t('noConsultationsTitle')}
            description={t('noConsultationsDesc')}
            action={
              <Button size="sm" onClick={() => onNavigate('consultation')}>
                {t('startNewConsultation')}
              </Button>
            }
          />
        ) : (
          <div className="divide-y divide-edge">
            {filtered.map((c) => {
              const statusLabel =
                c.rx_status === 'DISPENSED'
                  ? t('statusDispensed')
                  : c.rx_status === 'ACTIVE' || c.approval_status === 'APPROVED'
                    ? t('statusActive')
                    : t('statusPending');
              const statusTone =
                c.rx_status === 'DISPENSED'
                  ? 'navy'
                  : c.rx_status === 'ACTIVE' || c.approval_status === 'APPROVED'
                    ? 'green'
                    : 'amber';

              return (
                <button
                  key={c.consultation_id}
                  type="button"
                  onClick={() => {
                    onSelectConsultation(c.consultation_id);
                    onNavigate(c.prescription_id ? 'prescription' : 'review');
                  }}
                  className="w-full text-start py-4 px-2 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-subtle/60 rounded-xl transition-colors"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2.5 flex-wrap">
                      <p className="text-sm font-bold text-ink">{c.patient.full_name_ar}</p>
                      <Badge tone={statusTone} dot>{statusLabel}</Badge>
                      {c.safety_alerts.some((a) => a.severity === 'HIGH') && (
                        <Badge tone="red">{t('highSafetyAlert')}</Badge>
                      )}
                    </div>
                    <p className="text-xs text-muted mt-1 line-clamp-1">
                      {c.chief_complaint_en || c.chief_complaint_ar || c.deidentified_transcript}
                    </p>
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    {c.icd11_codes[0] && (
                      <span className="num text-xs font-semibold text-teal-700 dark:text-teal-300 bg-teal-500/10 border border-teal-500/25 rounded-lg px-2 py-1">
                        {c.icd11_codes[0].code}
                      </span>
                    )}
                    <ArrowRight size={16} className="text-muted rtl:rotate-180" />
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
