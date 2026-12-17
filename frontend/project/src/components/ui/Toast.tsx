import { useEffect } from 'react';
import { CheckCircle2, XCircle } from 'lucide-react';

export interface ToastState {
  message: string;
  tone: 'success' | 'error';
}

interface ToastProps {
  toast: ToastState | null;
  onDone?: () => void;
}

export function Toast({ toast, onDone }: ToastProps) {
  useEffect(() => {
    if (!toast || !onDone) return;
    const t = setTimeout(onDone, 3600);
    return () => clearTimeout(t);
  }, [toast, onDone]);

  if (!toast) return null;
  const Icon = toast.tone === 'success' ? CheckCircle2 : XCircle;
  return (
    <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-50 animate-fade-up">
      <div
        className={`flex items-center gap-2.5 rounded-xl px-5 py-3 shadow-lifted text-sm font-semibold border ${
          toast.tone === 'success'
            ? 'bg-surface text-teal-600 dark:text-teal-200 border-teal-500/40'
            : 'bg-red-950 text-red-100 border-red-500/50'
        }`}
      >
        <Icon size={18} className="shrink-0" />
        {toast.message}
      </div>
    </div>
  );
}
