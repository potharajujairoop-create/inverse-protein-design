import React from 'react';
import { useLocation } from 'react-router-dom';
import { RefreshCw, Server } from 'lucide-react';
import { useHealth } from '@/hooks/useHealth';
import { NAVIGATION_ITEMS } from '@/components/layout/Sidebar';
import { Button } from '@/components/ui/Button';

export const Header: React.FC = () => {
  const location = useLocation();
  const { data: health, isLoading, isError, refetch } = useHealth();

  // Determine current active section for breadcrumb
  const currentItem = NAVIGATION_ITEMS.find((item) =>
    item.path === '/' ? location.pathname === '/' : location.pathname.startsWith(item.path)
  ) || { label: 'Platform', path: '/' };

  return (
    <header className="flex h-16 w-full items-center justify-between border-b border-slate-200 bg-white px-6 shadow-xs select-none">
      {/* Breadcrumb / Title */}
      <div className="flex items-center gap-2">
        <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">ProteoNova</span>
        <span className="text-slate-300">/</span>
        <span className="text-sm font-semibold text-slate-900">{currentItem.label}</span>
      </div>

      {/* Backend Health Status & Quick Actions */}
      <div className="flex items-center gap-3">
        {/* Backend Connectivity Status Pill */}
        <div
          className={`flex items-center gap-2 rounded-full px-3 py-1 text-xs font-medium border transition-colors ${
            isLoading
              ? 'border-amber-200 bg-amber-50 text-amber-800'
              : health && !isError
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
              : 'border-red-200 bg-red-50 text-red-800'
          }`}
          title={
            health && !isError
              ? `Connected to ${health.service} v${health.version}`
              : isError
              ? 'Cannot connect to backend service at http://127.0.0.1:8000'
              : 'Checking API status...'
          }
        >
          <span className="relative flex h-2 w-2">
            {isLoading ? (
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-400 opacity-75"></span>
            ) : health && !isError ? (
              <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
            ) : (
              <span className="relative inline-flex rounded-full h-2 w-2 bg-red-500"></span>
            )}
          </span>
          <Server className="h-3.5 w-3.5 opacity-70" />
          <span>
            {isLoading
              ? 'Checking API...'
              : health && !isError
              ? `API Online (v${health.version})`
              : 'Backend Offline'}
          </span>
        </div>

        {/* Manual Status Refetch */}
        <Button
          variant="ghost"
          size="sm"
          onClick={() => refetch()}
          title="Refresh backend connectivity status"
          className="h-8 w-8 p-0 text-slate-500 hover:text-slate-900"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${isLoading ? 'animate-spin' : ''}`} />
        </Button>
      </div>
    </header>
  );
};

export default Header;
