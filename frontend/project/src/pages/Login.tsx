import { useState } from 'react';
import {
  Activity,
  AlertCircle,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  Mail,
  Phone,
  ScanLine,
  Stethoscope,
  UserPlus,
  UserRound,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { TranslationKey } from '@/lib/i18n';
import { usePreferences } from '@/lib/preferences';
import { cn } from '@/lib/utils';
import type { AuthSession, Role } from '@/types';
import { Button } from '@/components/ui/Button';
import { ThemeLangControls } from '@/components/ui/ThemeLangControls';

interface LoginProps {
  onAuthenticated: (session: AuthSession) => void;
}

type AuthMode = 'signin' | 'signup';
type LoginMethod = 'phone' | 'email_username';

const roles: { key: Role; labelKey: TranslationKey; icon: typeof Stethoscope }[] = [
  { key: 'doctor', labelKey: 'roleDoctor', icon: Stethoscope },
  { key: 'pharmacist', labelKey: 'rolePharmacist', icon: ScanLine },
  { key: 'patient', labelKey: 'rolePatient', icon: UserRound },
];

const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const joPhoneRegex = /^(?:07\d{8}|\+9627\d{8}|009627\d{8})$/;

export function Login({ onAuthenticated }: LoginProps) {
  const { t, lang } = usePreferences();
  const [mode, setMode] = useState<AuthMode>('signin');
  const [role, setRole] = useState<Role>('doctor');
  const [loginMethod, setLoginMethod] = useState<LoginMethod>('email_username');

  const [fullName, setFullName] = useState('');
  const [identifier, setIdentifier] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [nationalId, setNationalId] = useState('');
  const [facilityName, setFacilityName] = useState('');
  const [specialty, setSpecialty] = useState('Family Medicine');
  const [licenseNumber, setLicenseNumber] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');

  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [loading, setLoading] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const resetFeedback = () => {
    setFormError(null);
    setFieldErrors({});
  };

  const switchMode = (next: AuthMode) => {
    setMode(next);
    resetFeedback();
  };

  const switchRole = (next: Role) => {
    setRole(next);
    setLoginMethod(next === 'patient' ? 'phone' : 'email_username');
    setIdentifier('');
    resetFeedback();
  };

  const switchLoginMethod = (next: LoginMethod) => {
    setLoginMethod(next);
    setIdentifier('');
    resetFeedback();
  };

  const validate = (): boolean => {
    const errs: Record<string, string> = {};
    const ar = lang === 'ar';

    if (mode === 'signup') {
      if (fullName.trim().length < 2) {
        errs.fullName = ar
          ? 'الاسم الكامل / اسم المستخدم يجب أن يكون حرفين على الأقل.'
          : 'Full name / username must be at least 2 characters.';
      }
      if (role !== 'patient' && !emailRegex.test(email.trim())) {
        errs.email = ar ? 'أدخل بريداً إلكترونياً صحيحاً.' : 'Enter a valid email address.';
      }
      if (role === 'patient') {
        const cleanedPhone = phone.trim().replace(/\s+/g, '');
        if (!joPhoneRegex.test(cleanedPhone)) {
          errs.phone = ar
            ? 'أدخل رقم هاتف أردني صحيح (07xxxxxxxx).'
            : 'Enter a valid Jordanian phone (07xxxxxxxx or +9627xxxxxxxx).';
        }
        if (nationalId.trim() && !/^\d{10}$/.test(nationalId.trim())) {
          errs.nationalId = ar ? 'الرقم الوطني يجب أن يتكون من 10 أرقام.' : 'National ID must be 10 digits.';
        }
      } else if (phone.trim()) {
        const cleanedPhone = phone.trim().replace(/\s+/g, '');
        if (!joPhoneRegex.test(cleanedPhone)) {
          errs.phone = ar
            ? 'أدخل رقم هاتف أردني صحيح (07xxxxxxxx).'
            : 'Enter a valid Jordanian phone (07xxxxxxxx or +9627xxxxxxxx).';
        }
      }

      const minLen = role === 'patient' ? 4 : 6;
      if (password.length < minLen) {
        errs.password = ar
          ? `كلمة المرور أو رمز PIN يجب أن يكون ${minLen} أحرف على الأقل.`
          : `Password / PIN must be at least ${minLen} characters.`;
      }
      if (confirmPassword !== password) {
        errs.confirmPassword = ar ? 'كلمتا المرور غير متطابقتين.' : 'Passwords do not match.';
      }
    } else {
      if (loginMethod === 'phone') {
        const cleaned = identifier.trim().replace(/\s+/g, '');
        if (!joPhoneRegex.test(cleaned)) {
          errs.identifier = ar
            ? 'أدخل رقم هاتف أردني صحيح (07xxxxxxxx).'
            : 'Enter a valid Jordanian phone (07xxxxxxxx or +9627xxxxxxxx).';
        }
      } else if (identifier.trim().length < 2) {
        errs.identifier = ar
          ? 'أدخل اسم المستخدم أو البريد الإلكتروني.'
          : 'Enter your username or email address.';
      }
      if (password.length < 4) {
        errs.password = ar ? 'أدخل كلمة المرور أو رمز PIN.' : 'Enter your password or 4-digit PIN.';
      }
    }

    setFieldErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    resetFeedback();
    if (!validate()) return;

    setLoading(true);
    try {
      if (mode === 'signin') {
        const session = await api.login({
          role,
          identifier: identifier.trim(),
          password,
          login_method: loginMethod,
        });
        onAuthenticated(session);
      } else {
        const session = await api.register({
          role,
          full_name: fullName.trim(),
          email: role !== 'patient' ? email.trim() : undefined,
          password,
          phone: phone.trim() ? phone.trim() : undefined,
          facility_name: role !== 'patient' && facilityName.trim() ? facilityName.trim() : undefined,
          license_number: role !== 'patient' && licenseNumber.trim() ? licenseNumber.trim() : undefined,
          specialty: role === 'doctor' ? specialty.trim() : undefined,
          national_id: role === 'patient' && nationalId.trim() ? nationalId.trim() : undefined,
        });
        onAuthenticated(session);
      }
    } catch (err) {
      setFormError(
        err instanceof ApiError
          ? err.message
          : lang === 'ar'
            ? 'حدث خطأ غير متوقع في المصادقة.'
            : 'Unexpected authentication error. Please try again.'
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-canvas text-ink flex items-center justify-center p-4 sm:p-6">
      <div className="w-full max-w-lg rounded-2xl bg-surface border border-edge p-6 sm:p-8 shadow-card">
        {/* Card Header: Logo + Language / Theme Switcher */}
        <div className="flex items-center justify-between gap-3 pb-5 border-b border-edge">
          <div className="flex items-center gap-3 min-w-0">
            <span className="w-10 h-10 rounded-xl bg-teal-600/20 text-teal-600 dark:text-teal-300 ring-1 ring-inset ring-teal-500/30 flex items-center justify-center shrink-0">
              <Activity size={22} />
            </span>
            <div className="min-w-0">
              <h1 className="font-display font-extrabold text-lg text-ink leading-tight truncate">
                {t('brandName')}
              </h1>
              <p className="text-[11px] text-muted truncate">{t('brandShort')}</p>
            </div>
          </div>
          <ThemeLangControls />
        </div>

        {/* Sign In / Create Account Tabs */}
        <div className="flex items-center justify-between gap-3 mt-5 mb-5">
          <div className="inline-flex rounded-xl bg-subtle p-1 border border-edge">
            <button
              type="button"
              onClick={() => switchMode('signin')}
              className={cn(
                'px-4 py-2 rounded-lg text-xs font-semibold transition-colors',
                mode === 'signin' ? 'bg-teal-600 text-slate-50' : 'text-muted hover:text-ink'
              )}
            >
              {t('signIn')}
            </button>
            <button
              type="button"
              onClick={() => switchMode('signup')}
              className={cn(
                'px-4 py-2 rounded-lg text-xs font-semibold transition-colors inline-flex items-center gap-1.5',
                mode === 'signup' ? 'bg-teal-600 text-slate-50' : 'text-muted hover:text-ink'
              )}
            >
              <UserPlus size={14} />
              {t('createAccount')}
            </button>
          </div>
          <span className="text-xs text-muted hidden sm:inline">
            {mode === 'signin' ? t('signInSub') : t('signUpSub')}
          </span>
        </div>

        {/* Role Selector */}
        <div className="mb-5">
          <label className="block text-xs font-semibold text-ink mb-2">{t('portalRole')}</label>
          <div className="grid grid-cols-3 gap-2">
            {roles.map((r) => {
              const Icon = r.icon;
              const active = role === r.key;
              return (
                <button
                  key={r.key}
                  type="button"
                  onClick={() => switchRole(r.key)}
                  className={cn(
                    'flex items-center justify-center gap-2 rounded-xl border py-2.5 px-2 transition-all text-xs font-bold',
                    active
                      ? 'border-teal-500 bg-teal-500/10 text-ink'
                      : 'border-edge bg-subtle/70 text-muted hover:text-ink'
                  )}
                >
                  <Icon size={15} className={active ? 'text-teal-500 shrink-0' : 'text-muted shrink-0'} />
                  <span className="truncate">{t(r.labelKey)}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Multiple Login Methods Selector (Sign In mode) */}
        {mode === 'signin' && (
          <div className="mb-5">
            <label className="block text-xs font-semibold text-ink mb-2">{t('loginMethod')}</label>
            <div className="grid grid-cols-2 gap-2 rounded-xl bg-subtle p-1 border border-edge">
              <button
                type="button"
                onClick={() => switchLoginMethod('phone')}
                className={cn(
                  'flex items-center justify-center gap-1.5 rounded-lg py-2 px-2 text-xs font-semibold transition-colors',
                  loginMethod === 'phone'
                    ? 'bg-surface text-teal-600 dark:text-teal-300 shadow-sm border border-edge'
                    : 'text-muted hover:text-ink'
                )}
              >
                <Phone size={13} className="shrink-0" />
                <span className="truncate">{t('loginMethodPhone')}</span>
              </button>
              <button
                type="button"
                onClick={() => switchLoginMethod('email_username')}
                className={cn(
                  'flex items-center justify-center gap-1.5 rounded-lg py-2 px-2 text-xs font-semibold transition-colors',
                  loginMethod === 'email_username'
                    ? 'bg-surface text-teal-600 dark:text-teal-300 shadow-sm border border-edge'
                    : 'text-muted hover:text-ink'
                )}
              >
                <Mail size={13} className="shrink-0" />
                <span className="truncate">{t('loginMethodEmailUser')}</span>
              </button>
            </div>
          </div>
        )}

        {formError && (
          <div
            role="alert"
            className="mb-5 rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-3 flex items-start gap-2.5 text-xs text-red-600 dark:text-red-200"
          >
            <AlertCircle size={16} className="shrink-0 mt-0.5 text-red-500" />
            <span>{formError}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4" noValidate>
          {mode === 'signin' ? (
            <div>
              <label className="block text-xs font-semibold text-ink mb-1.5">
                {loginMethod === 'phone' ? t('mobileNumber') : t('identifierEmailUser')}
              </label>
              <div className="relative">
                {loginMethod === 'phone' ? (
                  <Phone size={16} className="absolute start-3.5 top-1/2 -translate-y-1/2 text-muted" />
                ) : (
                  <Mail size={16} className="absolute start-3.5 top-1/2 -translate-y-1/2 text-muted" />
                )}
                <input
                  type={loginMethod === 'phone' ? 'tel' : 'text'}
                  value={identifier}
                  onChange={(e) => setIdentifier(e.target.value)}
                  placeholder={
                    loginMethod === 'phone'
                      ? '0791234567'
                      : role === 'patient'
                        ? t('fullName')
                        : 'clinician@wasl.jo'
                  }
                  className="w-full rounded-xl bg-subtle border border-edge ps-10 pe-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
                />
              </div>
              {fieldErrors.identifier && (
                <p className="text-xs text-red-500 mt-1">{fieldErrors.identifier}</p>
              )}
            </div>
          ) : (
            <>
              <div>
                <label className="block text-xs font-semibold text-ink mb-1.5">{t('fullName')}</label>
                <div className="relative">
                  <UserRound size={16} className="absolute start-3.5 top-1/2 -translate-y-1/2 text-muted" />
                  <input
                    type="text"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder={t('fullName')}
                    className="w-full rounded-xl bg-subtle border border-edge ps-10 pe-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
                  />
                </div>
                {fieldErrors.fullName && (
                  <p className="text-xs text-red-500 mt-1">{fieldErrors.fullName}</p>
                )}
              </div>

              {role !== 'patient' && (
                <div>
                  <label className="block text-xs font-semibold text-ink mb-1.5">
                    {t('emailAddress')}
                  </label>
                  <div className="relative">
                    <Mail size={16} className="absolute start-3.5 top-1/2 -translate-y-1/2 text-muted" />
                    <input
                      type="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="clinician@wasl.jo"
                      className="w-full rounded-xl bg-subtle border border-edge ps-10 pe-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
                    />
                  </div>
                  {fieldErrors.email && <p className="text-xs text-red-500 mt-1">{fieldErrors.email}</p>}
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div>
                  <label className="block text-xs font-semibold text-ink mb-1.5">
                    {role === 'patient' ? t('mobileNumber') : t('phoneOptional')}
                  </label>
                  <input
                    type="tel"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    placeholder="0791234567"
                    className="w-full rounded-xl bg-subtle border border-edge px-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
                  />
                  {fieldErrors.phone && <p className="text-xs text-red-500 mt-1">{fieldErrors.phone}</p>}
                </div>

                {role === 'patient' ? (
                  <div>
                    <label className="block text-xs font-semibold text-ink mb-1.5">
                      {t('nationalIdOpt')}
                    </label>
                    <input
                      type="text"
                      value={nationalId}
                      onChange={(e) => setNationalId(e.target.value)}
                      placeholder="9861204571"
                      className="w-full rounded-xl bg-subtle border border-edge px-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
                    />
                    {fieldErrors.nationalId && (
                      <p className="text-xs text-red-500 mt-1">{fieldErrors.nationalId}</p>
                    )}
                  </div>
                ) : (
                  <div>
                    <label className="block text-xs font-semibold text-ink mb-1.5">
                      {role === 'doctor' ? t('clinicName') : t('pharmacyName')}
                    </label>
                    <input
                      type="text"
                      value={facilityName}
                      onChange={(e) => setFacilityName(e.target.value)}
                      placeholder={role === 'doctor' ? t('clinicName') : t('pharmacyName')}
                      className="w-full rounded-xl bg-subtle border border-edge px-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
                    />
                  </div>
                )}
              </div>

              {role !== 'patient' && (
                <div>
                  <label className="block text-xs font-semibold text-ink mb-1.5">
                    {role === 'doctor' ? t('specialty') : t('jpaLicense')}
                  </label>
                  {role === 'doctor' ? (
                    <input
                      type="text"
                      value={specialty}
                      onChange={(e) => setSpecialty(e.target.value)}
                      className="w-full rounded-xl bg-subtle border border-edge px-3.5 py-2.5 text-sm text-ink focus:outline-none focus:border-teal-500"
                    />
                  ) : (
                    <input
                      type="text"
                      value={licenseNumber}
                      onChange={(e) => setLicenseNumber(e.target.value)}
                      placeholder="JPA-11042"
                      className="w-full rounded-xl bg-subtle border border-edge px-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
                    />
                  )}
                </div>
              )}
            </>
          )}

          <div>
            <label className="block text-xs font-semibold text-ink mb-1.5">
              {loginMethod === 'phone' || role === 'patient' ? t('pinOrPassword') : t('password')}
            </label>
            <div className="relative">
              <Lock size={16} className="absolute start-3.5 top-1/2 -translate-y-1/2 text-muted" />
              <input
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={t('password')}
                className="w-full rounded-xl bg-subtle border border-edge ps-10 pe-10 py-2.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
              />
              <button
                type="button"
                onClick={() => setShowPassword((s) => !s)}
                className="absolute end-3 top-1/2 -translate-y-1/2 text-muted hover:text-ink"
                aria-label="Toggle password visibility"
              >
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
            {fieldErrors.password && <p className="text-xs text-red-500 mt-1">{fieldErrors.password}</p>}
          </div>

          {mode === 'signup' && (
            <div>
              <label className="block text-xs font-semibold text-ink mb-1.5">
                {t('confirmPassword')}
              </label>
              <div className="relative">
                <Lock size={16} className="absolute start-3.5 top-1/2 -translate-y-1/2 text-muted" />
                <input
                  type={showConfirm ? 'text' : 'password'}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder={t('confirmPassword')}
                  className="w-full rounded-xl bg-subtle border border-edge ps-10 pe-10 py-2.5 text-sm text-ink placeholder:text-muted focus:outline-none focus:border-teal-500"
                />
                <button
                  type="button"
                  onClick={() => setShowConfirm((s) => !s)}
                  className="absolute end-3 top-1/2 -translate-y-1/2 text-muted hover:text-ink"
                  aria-label="Toggle confirm password visibility"
                >
                  {showConfirm ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
              {fieldErrors.confirmPassword && (
                <p className="text-xs text-red-500 mt-1">{fieldErrors.confirmPassword}</p>
              )}
            </div>
          )}

          <Button type="submit" fullWidth size="lg" disabled={loading}>
            {loading ? (
              <>
                <Loader2 size={17} className="animate-spin" />
                {mode === 'signin' ? t('signingIn') : t('creatingAccount')}
              </>
            ) : mode === 'signin' ? (
              t('signIn')
            ) : (
              t('createAccount')
            )}
          </Button>

          <p className="text-center text-xs text-muted pt-1">
            {mode === 'signin' ? (
              <>
                {t('newToWasl')}{' '}
                <button
                  type="button"
                  onClick={() => switchMode('signup')}
                  className="text-teal-600 dark:text-teal-400 font-semibold hover:underline"
                >
                  {t('createAccount')}
                </button>
              </>
            ) : (
              <>
                {t('alreadyHaveAccount')}{' '}
                <button
                  type="button"
                  onClick={() => switchMode('signin')}
                  className="text-teal-600 dark:text-teal-400 font-semibold hover:underline"
                >
                  {t('signIn')}
                </button>
              </>
            )}
          </p>
        </form>
      </div>
    </div>
  );
}
