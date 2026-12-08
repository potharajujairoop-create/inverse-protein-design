import React from 'react';
import { useLocation, Link } from 'react-router-dom';
import { Menu, RefreshCw, Server, Home } from 'lucide-react';
import { useHealth } from '@/hooks/useHealth';
import { NAVIGATION_ITEMS } from '@/components/layout/Sidebar';
import type { SystemHealthResponse } from '@/types/health';

export interface HeaderHealthPresentation {
  state: 'loading' | 'online' | 'offline';
  label: string;
  title: string;
}

/**
 * Resolves header health label and tooltip without ever exposing
 * "undefined", "null", or empty version strings when /health omits version.
 */
export function resolveHeaderHealthPresentation(params: {
  health?: Partial<Omit<SystemHealthResponse, 'version' | 'service'>> & {
    version?: string | null;
    service?: string | null;
  } | null;
  isLoading: boolean;
  isError: boolean;
}): HeaderHealthPresentation {
  const { health, isLoading, isError } = params;

  if (isLoading) {
    return {
      state: 'loading',
      label: 'Checking API...',
      title: 'Checking API status...',
    };
  }

  if (health && !isError) {
    const cleanVersion =
      typeof health.version === 'string' && health.version.trim().length > 0
        ? health.version.trim()
        : null;
    const cleanService =
      typeof health.service === 'string' && health.service.trim().length > 0
        ? health.service.trim()
        : 'ProteoNova API';

    return {
      state: 'online',
      label: cleanVersion ? `API Online (v${cleanVersion})` : 'API Online',
      title: cleanVersion
        ? `Connected to ${cleanService} v${cleanVersion}`
        : `Connected to ${cleanService}`,
    };
  }

  return {
    state: 'offline',
    label: 'Backend Offline',
    title: 'Cannot reach FastAPI backend service',
  };
}

interface HeaderProps {
  mobileOpen?: boolean;
  onOpenMobileMenu?: () => void;
}

export const Header: React.FC<HeaderProps> = ({ mobileOpen = false, onOpenMobileMenu }) => {
  const location = useLocation();
  const { data: health, isLoading, isError, refetch } = useHealth();
  const healthPresentation = resolveHeaderHealthPresentation({ health, isLoading, isError });

  // Determine current active section for breadcrumb (including /structural-evaluation alias)
  const currentItem =
    NAVIGATION_ITEMS.find((item) =>
      item.path === '/dashboard'
        ? location.pathname === '/dashboard'
        : location.pathname.startsWith(item.path)
    ) ||
    (location.pathname.startsWith('/structural-evaluation')
      ? NAVIGATION_ITEMS.find((item) => item.id === 'structural')
      : undefined) || { label: 'Platform', path: '/dashboard' };

  return (
    <header className="sticky top-0 z-30 flex h-16 w-full shrink-0 items-center justify-between border-b border-slate-800/80 bg-[#050b16]/85 px-4 backdrop-blur-lg sm:px-6 select-none">
      {/* Left: Mobile Drawer Toggle & Breadcrumb */}
      <div className="flex min-w-0 items-center gap-3">
        {onOpenMobileMenu && (
          <button
            type="button"
            onClick={onOpenMobileMenu}
            aria-label="Toggle workspace navigation menu"
            aria-expanded={mobileOpen}
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-800 bg-slate-900/70 text-slate-300 transition-colors hover:border-cyan-500/40 hover:bg-slate-800 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16] lg:hidden"
          >
            <Menu className="h-4 w-4" />
          </button>
        )}

        <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-2 text-xs sm:text-sm">
          <Link
            to="/"
            className="hidden sm:inline-flex items-center gap-1.5 rounded px-1 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-cyan-400 transition-colors hover:text-cyan-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16]"
            title="Return to ProteoNova Landing Page"
          >
            <Home className="h-3 w-3" />
            <span>ProteoNova</span>
          </Link>
          <span className="hidden sm:inline text-slate-600" aria-hidden="true">
            /
          </span>
          <span className="truncate font-semibold text-slate-100">{currentItem.label}</span>
        </nav>
      </div>

      {/* Right: Backend Health Status & Manual Refresh */}
      <div className="flex shrink-0 items-center gap-2 sm:gap-3">
        <div
          className={`flex items-center gap-2 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors sm:px-3 ${
            healthPresentation.state === 'loading'
              ? 'border-amber-500/35 bg-amber-500/10 text-amber-200'
              : healthPresentation.state === 'online'
              ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
              : 'border-red-500/40 bg-red-500/15 text-red-200'
          }`}
          title={healthPresentation.title}
        >
          <span className="relative flex h-2 w-2 shrink-0" aria-hidden="true">
            {healthPresentation.state === 'loading' ? (
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-amber-400 opacity-75 motion-reduce:animate-none" />
            ) : healthPresentation.state === 'online' ? (
              <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-400" />
            ) : (
              <span className="relative inline-flex h-2 w-2 rounded-full bg-red-400" />
            )}
          </span>
          <Server className="hidden h-3.5 w-3.5 opacity-75 sm:inline" aria-hidden="true" />
          <span className="whitespace-nowrap font-mono text-[11px]">
            {healthPresentation.label}
          </span>
        </div>

        <button
          type="button"
          onClick={() => refetch()}
          aria-label="Refresh backend connectivity status"
          title="Refresh backend connectivity status"
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-800/90 bg-slate-900/70 text-slate-300 transition-colors hover:border-cyan-500/40 hover:bg-slate-800 hover:text-cyan-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16]"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 motion-reduce:animate-none ${isLoading ? 'animate-spin text-cyan-300' : ''}`}
          />
        </button>
      </div>
    </header>
  );
};

export default Header;
