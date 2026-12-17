import { useState } from 'react';
import {
  Activity,
  ClipboardList,
  FileCheck2,
  LayoutDashboard,
  Lock,
  LogOut,
  Menu,
  Pill,
  ScanLine,
  Stethoscope,
  UserRound,
  X,
} from 'lucide-react';
import type { TranslationKey } from '@/lib/i18n';
import { usePreferences } from '@/lib/preferences';
import { cn } from '@/lib/utils';
import type { PageKey, Role, UserProfile } from '@/types';
import { ThemeLangControls } from '@/components/ui/ThemeLangControls';

interface AppShellProps {
  user: UserProfile;
  page: PageKey;
  onNavigate: (page: PageKey) => void;
  onLogout: () => void;
  children: React.ReactNode;
}

const roleNav: Record<Role, { key: PageKey; labelKey: TranslationKey; icon: typeof LayoutDashboard; groupKey: TranslationKey }[]> = {
  doctor: [
    { key: 'dashboard', labelKey: 'navDashboard', icon: LayoutDashboard, groupKey: 'navGroupClinic' },
    { key: 'consultation', labelKey: 'navConsultation', icon: Stethoscope, groupKey: 'navGroupClinic' },
    { key: 'review', labelKey: 'navReview', icon: ClipboardList, groupKey: 'navGroupClinic' },
    { key: 'prescription', labelKey: 'navPrescription', icon: FileCheck2, groupKey: 'navGroupRx' },
    { key: 'pharmacy', labelKey: 'navPharmacy', icon: ScanLine, groupKey: 'navGroupTools' },
    { key: 'patient', labelKey: 'navPatient', icon: Pill, groupKey: 'navGroupTools' },
  ],
  patient: [
    { key: 'patient', labelKey: 'navMyRx', icon: Pill, groupKey: 'navGroupPatient' },
  ],
  pharmacist: [
    { key: 'pharmacy', labelKey: 'navVerifyRx', icon: ScanLine, groupKey: 'navGroupPharmacy' },
  ],
};

const roleLabelKeys: Record<Role, TranslationKey> = {
  doctor: 'roleDoctor',
  patient: 'rolePatient',
  pharmacist: 'rolePharmacist',
};

function NavLinks({
  page,
  links,
  onNavigate,
  onNavigateMobile,
}: {
  page: PageKey;
  links: typeof roleNav.doctor;
  onNavigate: (p: PageKey) => void;
  onNavigateMobile?: () => void;
}) {
  const { t } = usePreferences();
  const groups = [...new Set(links.map((n) => n.groupKey))];
  return (
    <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-5">
      {groups.map((groupKey) => (
        <div key={groupKey}>
          <p className="px-3 mb-1.5 text-[11px] font-bold uppercase tracking-wider text-muted">
            {t(groupKey)}
          </p>
          <div className="space-y-1">
            {links
              .filter((n) => n.groupKey === groupKey)
              .map(({ key, labelKey, icon: Icon }) => (
                <button
                  key={key}
                  onClick={() => {
                    onNavigate(key);
                    onNavigateMobile?.();
                  }}
                  className={cn(
                    'w-full flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold transition-all duration-150',
                    page === key
                      ? 'bg-teal-500/15 text-teal-700 dark:text-teal-300 ring-1 ring-inset ring-teal-500/30'
                      : 'text-muted hover:bg-subtle hover:text-ink'
                  )}
                >
                  <Icon size={18} className="shrink-0" />
                  <span className="truncate">{t(labelKey)}</span>
                  {page === key && <span className="ms-auto w-1.5 h-1.5 rounded-full bg-teal-500" />}
                </button>
              ))}
          </div>
        </div>
      ))}
    </nav>
  );
}

function Brand() {
  const { t } = usePreferences();
  return (
    <div className="flex items-center gap-3 px-5 py-5 border-b border-edge">
      <span className="w-10 h-10 rounded-xl bg-teal-600/20 text-teal-600 dark:text-teal-300 ring-1 ring-inset ring-teal-500/30 flex items-center justify-center shrink-0">
        <Activity size={21} />
      </span>
      <div>
        <p className="font-display font-extrabold text-ink text-lg leading-tight">{t('brandName')}</p>
        <p className="text-[11px] text-muted">{t('brandShort')}</p>
      </div>
    </div>
  );
}

function UserChip({ user, onLogout }: { user: UserProfile; onLogout: () => void }) {
  const { t } = usePreferences();
  return (
    <div className="px-4 py-4 border-t border-edge">
      <div className="flex items-center gap-3 rounded-xl bg-subtle border border-edge px-3 py-2.5">
        <span className="w-9 h-9 rounded-full bg-teal-600/20 text-teal-700 dark:text-teal-300 flex items-center justify-center font-display font-bold text-sm shrink-0">
          {user.full_name.charAt(0).toUpperCase()}
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-bold text-ink truncate">{user.full_name}</p>
          <p className="text-[11px] text-muted truncate">
            {t(roleLabelKeys[user.role])}
            {user.specialty ? ` · ${user.specialty}` : user.facility_name ? ` · ${user.facility_name}` : ''}
          </p>
        </div>
        <button
          onClick={onLogout}
          className="p-2 rounded-lg text-muted hover:text-red-500 hover:bg-red-500/10 transition-colors"
          aria-label={t('signOut')}
          title={t('signOut')}
        >
          <LogOut size={16} />
        </button>
      </div>
    </div>
  );
}

export function AppShell({ user, page, onNavigate, onLogout, children }: AppShellProps) {
  const { t } = usePreferences();
  const [mobileOpen, setMobileOpen] = useState(false);
  const links = roleNav[user.role];
  const activeKey = links.find((n) => n.key === page)?.labelKey ?? roleLabelKeys[user.role];

  return (
    <div className="min-h-screen bg-canvas text-ink">
      {/* Desktop Sidebar (logical start-0 works for both LTR and RTL) */}
      <aside className="hidden lg:flex fixed inset-y-0 start-0 w-72 bg-surface border-e border-edge flex-col z-40">
        <Brand />
        <NavLinks page={page} links={links} onNavigate={onNavigate} />
        <UserChip user={user} onLogout={onLogout} />
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="lg:hidden fixed inset-0 z-50">
          <div
            className="absolute inset-0 bg-black/60 backdrop-blur-sm"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="absolute inset-y-0 start-0 w-72 bg-surface border-e border-edge flex flex-col shadow-lifted">
            <div className="flex items-center justify-between pe-3">
              <Brand />
              <button
                onClick={() => setMobileOpen(false)}
                className="p-2 rounded-lg text-muted hover:text-ink hover:bg-subtle"
                aria-label="Close navigation"
              >
                <X size={20} />
              </button>
            </div>
            <NavLinks
              page={page}
              links={links}
              onNavigate={onNavigate}
              onNavigateMobile={() => setMobileOpen(false)}
            />
            <UserChip user={user} onLogout={onLogout} />
          </aside>
        </div>
      )}

      <div className="lg:ps-72 flex flex-col min-h-screen">
        {/* Topbar */}
        <header className="sticky top-0 z-30 bg-canvas/90 backdrop-blur border-b border-edge">
          <div className="flex items-center gap-3 px-4 sm:px-6 lg:px-8 h-16">
            <button
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-2 -ms-2 rounded-lg text-ink hover:bg-subtle"
              aria-label="Open navigation"
            >
              <Menu size={22} />
            </button>
            <div className="min-w-0">
              <h1 className="font-display font-bold text-ink text-base sm:text-lg truncate">
                {t(activeKey)}
              </h1>
              <p className="hidden sm:block text-[11px] text-muted truncate">
                {user.facility_name || t('brandTag')}
              </p>
            </div>
            <div className="ms-auto flex items-center gap-2">
              <span className="hidden xl:inline-flex items-center gap-1.5 rounded-full bg-teal-500/10 text-teal-700 dark:text-teal-300 ring-1 ring-inset ring-teal-500/25 px-3 py-1.5 text-xs font-semibold">
                <Lock size={12} />
                {t('privacyBanner')}
              </span>
              <ThemeLangControls />
              <button
                onClick={onLogout}
                className="hidden sm:inline-flex items-center gap-1.5 rounded-xl bg-surface text-muted border border-edge px-3 py-1.5 text-xs font-semibold hover:bg-red-500/10 hover:text-red-500 hover:border-red-500/30 transition-colors"
              >
                <LogOut size={13} />
                {t('signOut')}
              </button>
              <span className="w-9 h-9 rounded-full bg-surface border border-edge text-teal-600 dark:text-teal-300 flex items-center justify-center">
                <UserRound size={17} />
              </span>
            </div>
          </div>
        </header>

        <main className="flex-1 px-4 sm:px-6 lg:px-8 py-6 sm:py-8 max-w-6xl w-full mx-auto">
          {children}
        </main>
      </div>
    </div>
  );
}
