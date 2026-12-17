import { Languages, Moon, Sun } from 'lucide-react';
import { usePreferences } from '@/lib/preferences';

export function ThemeLangControls() {
  const { lang, toggleLang, theme, toggleTheme, t } = usePreferences();

  return (
    <div className="inline-flex items-center gap-1.5">
      <button
        type="button"
        onClick={toggleLang}
        className="inline-flex items-center gap-1.5 rounded-xl bg-surface text-ink border border-edge px-2.5 py-1.5 text-xs font-semibold hover:bg-subtle transition-colors"
        aria-label="Toggle language"
        title="Switch between English and Arabic"
      >
        <Languages size={14} className="text-teal-500" />
        <span>{lang === 'en' ? t('switchToAr') : t('switchToEn')}</span>
      </button>

      <button
        type="button"
        onClick={toggleTheme}
        className="inline-flex items-center gap-1.5 rounded-xl bg-surface text-ink border border-edge px-2.5 py-1.5 text-xs font-semibold hover:bg-subtle transition-colors"
        aria-label="Toggle light or dark theme"
        title="Switch between Light and Dark theme"
      >
        {theme === 'dark' ? (
          <>
            <Sun size={14} className="text-amber-400" />
            <span className="hidden sm:inline">{t('lightMode')}</span>
          </>
        ) : (
          <>
            <Moon size={14} className="text-teal-600" />
            <span className="hidden sm:inline">{t('darkMode')}</span>
          </>
        )}
      </button>
    </div>
  );
}
