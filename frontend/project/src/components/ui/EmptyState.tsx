import type { LucideIcon } from 'lucide-react';

interface EmptyStateProps {
  icon: LucideIcon;
  title: string;
  description: string;
  action?: React.ReactNode;
}

export function EmptyState({ icon: Icon, title, description, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-12 px-6">
      <span className="w-14 h-14 rounded-2xl bg-subtle text-muted ring-1 ring-edge flex items-center justify-center mb-4">
        <Icon size={28} />
      </span>
      <h3 className="font-display font-bold text-ink">{title}</h3>
      <p className="text-sm text-muted mt-1 max-w-sm">{description}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}
