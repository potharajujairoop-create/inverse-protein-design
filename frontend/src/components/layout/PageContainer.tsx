import React from 'react';
import { cn } from '@/lib/utils';

interface PageContainerProps {
  title: string;
  description?: string;
  badge?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}

export const PageContainer: React.FC<PageContainerProps> = ({
  title,
  description,
  badge,
  actions,
  children,
  className,
}) => {
  return (
    <div className={cn('flex flex-col space-y-6 p-8 max-w-7xl mx-auto w-full', className)}>
      {/* Page Header */}
      <div className="flex flex-col gap-2 md:flex-row md:items-center md:justify-between border-b border-slate-200 pb-5">
        <div className="space-y-1">
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-bold tracking-tight text-slate-900">{title}</h1>
            {badge && <div>{badge}</div>}
          </div>
          {description && <p className="text-sm text-slate-500 max-w-3xl leading-relaxed">{description}</p>}
        </div>
        {actions && <div className="flex items-center gap-2 pt-2 md:pt-0 shrink-0">{actions}</div>}
      </div>

      {/* Main Content Area */}
      <div className="space-y-6">{children}</div>
    </div>
  );
};

export default PageContainer;
