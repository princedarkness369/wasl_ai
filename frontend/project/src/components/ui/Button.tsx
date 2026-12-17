import type { ButtonHTMLAttributes, ReactNode } from 'react';

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'navy';
type Size = 'sm' | 'md' | 'lg';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  icon?: ReactNode;
  children?: ReactNode;
  fullWidth?: boolean;
}

const variants: Record<Variant, string> = {
  primary:
    'bg-teal-600 text-slate-50 hover:bg-teal-500 focus-visible:ring-teal-400 shadow-sm active:scale-[0.98]',
  secondary:
    'bg-teal-500/15 text-teal-700 dark:text-teal-200 border border-teal-500/30 hover:bg-teal-500/25 focus-visible:ring-teal-400 active:scale-[0.98]',
  ghost:
    'bg-subtle text-ink border border-edge hover:bg-edge/50 focus-visible:ring-teal-400 active:scale-[0.98]',
  navy:
    'bg-navy-900 text-slate-100 border border-navy-700 hover:bg-navy-800 focus-visible:ring-teal-400 active:scale-[0.98]',
  danger:
    'bg-red-500/15 text-red-700 dark:text-red-200 border border-red-500/35 hover:bg-red-500/25 focus-visible:ring-red-400 active:scale-[0.98]',
};

const sizes: Record<Size, string> = {
  sm: 'h-9 px-3.5 text-xs gap-1.5',
  md: 'h-11 px-5 text-sm gap-2',
  lg: 'h-12 px-6 text-sm gap-2',
};

export function Button({
  variant = 'primary',
  size = 'md',
  icon,
  children,
  fullWidth,
  className = '',
  ...rest
}: ButtonProps) {
  return (
    <button
      className={`inline-flex items-center justify-center rounded-xl font-semibold transition-all duration-200
        focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-canvas
        disabled:opacity-50 disabled:pointer-events-none
        ${variants[variant]} ${sizes[size]} ${fullWidth ? 'w-full' : ''} ${className}`}
      {...rest}
    >
      {icon}
      {children}
    </button>
  );
}
