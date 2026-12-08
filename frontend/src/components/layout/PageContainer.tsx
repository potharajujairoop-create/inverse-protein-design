import React from 'react';
import { cn } from '@/lib/utils';

interface PageContainerProps {
  title: string;
  description?: string;
  badge?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  surface?: 'light' | 'dark';
}

export const PageContainer: React.FC<PageContainerProps> = ({
  title,
  description,
  badge,
  actions,
  children,
  className,
  surface = 'light',
}) => {
  const isDark = surface === 'dark';

  return (
    <div
      className={cn(
        'w-full',
        isDark ? 'bg-transparent text-slate-100' : 'min-h-full bg-slate-50 text-slate-900'
      )}
    >
      <div
        className={cn(
          'mx-auto flex w-full max-w-7xl flex-col space-y-6 p-4 sm:p-6 lg:p-8',
          className
        )}
      >
        {/* Page Header */}
        <div
          className={cn(
            'flex flex-col gap-3 border-b pb-5 md:flex-row md:items-center md:justify-between',
            isDark ? 'border-slate-800/80' : 'border-slate-200'
          )}
        >
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2.5 sm:gap-3">
              <h1
                className={cn(
                  'text-xl font-bold tracking-tight sm:text-2xl',
                  isDark ? 'text-white' : 'text-slate-900'
                )}
              >
                {title}
              </h1>
              {badge && <div>{badge}</div>}
            </div>
            {description && (
              <p
                className={cn(
                  'max-w-3xl text-xs leading-relaxed sm:text-sm',
                  isDark ? 'text-slate-300' : 'text-slate-500'
                )}
              >
                {description}
              </p>
            )}
          </div>
          {actions && <div className="flex shrink-0 flex-wrap items-center gap-2 pt-1 md:pt-0">{actions}</div>}
        </div>

        {/* Main Content Area */}
        <div className="space-y-6">{children}</div>
      </div>
    </div>
  );
};

export default PageContainer;
