import type { ReactNode } from 'react';

type Tone = 'teal' | 'navy' | 'amber' | 'red' | 'green' | 'gray';

const tones: Record<Tone, string> = {
  teal: 'bg-teal-500/15 text-teal-700 dark:text-teal-300 ring-teal-500/30',
  navy: 'bg-slate-500/15 text-slate-700 dark:text-slate-200 ring-slate-500/30',
  amber: 'bg-amber-500/15 text-amber-700 dark:text-amber-300 ring-amber-500/30',
  red: 'bg-red-500/15 text-red-700 dark:text-red-300 ring-red-500/35',
  green: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 ring-emerald-500/30',
  gray: 'bg-subtle text-muted ring-edge',
};

interface BadgeProps {
  children: ReactNode;
  tone?: Tone;
  dot?: boolean;
  className?: string;
}

export function Badge({ children, tone = 'gray', dot, className = '' }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold ring-1 ring-inset ${tones[tone]} ${className}`}
    >
      {dot && <span className="w-1.5 h-1.5 rounded-full bg-current" />}
      {children}
    </span>
  );
}
