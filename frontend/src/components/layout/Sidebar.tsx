import React from 'react';
import { Link, useLocation } from 'react-router-dom';
import {
  LayoutDashboard,
  FileCode2,
  Cpu,
  ListFilter,
  Flame,
  TrendingUp,
  Boxes,
  Settings,
  Dna,
  ChevronLeft,
  ChevronRight,
  X,
} from 'lucide-react';
import { NavItem } from '@/types/navigation';
import { cn } from '@/lib/utils';

export const NAVIGATION_ITEMS: NavItem[] = [
  {
    id: 'dashboard',
    label: 'Dashboard',
    path: '/dashboard',
    icon: LayoutDashboard,
    description: 'System telemetry and pipeline overview',
  },
  {
    id: 'structure',
    label: 'Structure Intake',
    path: '/structure',
    icon: FileCode2,
    badge: 'PDB',
    description: 'PDB upload and chain preprocessing',
  },
  {
    id: 'generation',
    label: 'Sequence Generation',
    path: '/generation',
    icon: Cpu,
    badge: '3 Models',
    description: 'Multi-model inverse folding',
  },
  {
    id: 'candidates',
    label: 'Candidate Explorer',
    path: '/candidates',
    icon: ListFilter,
    description: 'Candidate collection and biophysics',
  },
  {
    id: 'properties',
    label: 'Property Analysis',
    path: '/properties',
    icon: Flame,
    description: 'Solubility & thermostability',
  },
  {
    id: 'ranking',
    label: 'Pareto Ranking',
    path: '/ranking',
    icon: TrendingUp,
    badge: 'Pareto',
    description: 'Multi-objective optimization',
  },
  {
    id: 'structural',
    label: 'Structural Evaluation',
    path: '/structural',
    icon: Boxes,
    badge: '3D',
    description: 'Fold validation, RMSD and TM-score',
  },
  {
    id: 'settings',
    label: 'Settings',
    path: '/settings',
    icon: Settings,
    description: 'Hardware and runtime configuration',
  },
];

interface SidebarProps {
  collapsed: boolean;
  onToggleCollapse: () => void;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
}

interface SidebarContentProps {
  isCollapsed: boolean;
  isMobile?: boolean;
  onToggleCollapse: () => void;
  onCloseMobile?: () => void;
}

/**
 * Matches sidebar active state accurately including route aliases (/structural-evaluation -> /structural).
 */
export function isSidebarItemActive(itemPath: string, currentPathname: string): boolean {
  if (itemPath === '/dashboard') {
    return currentPathname === '/dashboard';
  }
  if (itemPath === '/structural') {
    return (
      currentPathname.startsWith('/structural') ||
      currentPathname.startsWith('/structural-evaluation')
    );
  }
  return currentPathname.startsWith(itemPath);
}

const SidebarContent: React.FC<SidebarContentProps> = ({
  isCollapsed,
  isMobile = false,
  onToggleCollapse,
  onCloseMobile,
}) => {
  const location = useLocation();
  return (
    <>
      {/* Brand Header */}
      <div className="flex h-16 shrink-0 items-center justify-between border-b border-slate-800/80 px-4">
        <Link
          to="/"
          onClick={isMobile ? onCloseMobile : undefined}
          className="flex items-center gap-3 overflow-hidden rounded-lg text-left group focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16]"
          title="ProteoNova Home"
        >
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-cyan-500 to-teal-500 text-slate-950 shadow-md shadow-cyan-950/40 transition-transform duration-300 group-hover:scale-105 motion-reduce:transition-none">
            <Dna className="h-5 w-5" />
          </div>
          {!isCollapsed && (
            <div className="flex flex-col truncate">
              <span className="text-[17px] font-bold tracking-tight text-white transition-colors group-hover:text-cyan-300">
                ProteoNova
              </span>
              <span className="font-mono text-[10px] font-medium uppercase tracking-wider text-cyan-400">
                Inverse Protein Design
              </span>
            </div>
          )}
        </Link>

        {isMobile && onCloseMobile && (
          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Close navigation menu"
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-800 bg-slate-900/80 text-slate-300 transition-colors hover:border-slate-700 hover:bg-slate-800 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16]"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      {/* Navigation Links */}
      <nav className="flex-1 space-y-1.5 overflow-y-auto px-2.5 py-3" aria-label="Platform workspace navigation">
        <div
          className={cn(
            'px-2.5 py-1.5 font-mono text-[11px] font-semibold uppercase tracking-widest text-slate-400',
            isCollapsed && 'text-center px-0'
          )}
        >
          {!isCollapsed ? 'Workspace Navigation' : '•'}
        </div>
        {NAVIGATION_ITEMS.map((item) => {
          const Icon = item.icon;
          const activeMatch = isSidebarItemActive(item.path, location.pathname);
          return (
            <Link
              key={item.id}
              to={item.path}
              aria-current={activeMatch ? 'page' : undefined}
              onClick={isMobile ? onCloseMobile : undefined}
              title={isCollapsed ? `${item.label} — ${item.description}` : item.description}
              className={cn(
                'group flex items-center gap-2.5 rounded-lg border px-2.5 py-2.5 text-[13px] font-medium transition-all focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16]',
                activeMatch
                  ? 'border-cyan-500/40 bg-cyan-500/15 text-cyan-200 shadow-sm shadow-cyan-950/30'
                  : 'border-transparent text-slate-300 hover:border-slate-800/80 hover:bg-slate-900/80 hover:text-white',
                isCollapsed && 'justify-center px-2'
              )}
            >
              <Icon
                className={cn(
                  'h-[18px] w-[18px] shrink-0 transition-transform group-hover:scale-105 motion-reduce:transition-none',
                  activeMatch ? 'text-cyan-300' : 'text-slate-400 group-hover:text-cyan-300'
                )}
                aria-hidden="true"
              />
              {!isCollapsed && (
                <div className="flex min-w-0 flex-1 items-center justify-between gap-2">
                  <span className="whitespace-nowrap">{item.label}</span>
                  {item.badge && (
                    <span
                      className={cn(
                        'shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] leading-none',
                        activeMatch
                          ? 'border-cyan-500/40 bg-cyan-500/20 text-cyan-200'
                          : 'border-slate-800 bg-slate-900/90 text-slate-300'
                      )}
                    >
                      {item.badge}
                    </span>
                  )}
                </div>
              )}
            </Link>
          );
        })}
      </nav>

      {/* Desktop Collapse Toggle */}
      {!isMobile && (
        <div className="shrink-0 border-t border-slate-800/80 p-3">
          <button
            type="button"
            onClick={onToggleCollapse}
            aria-label={isCollapsed ? 'Expand sidebar navigation' : 'Collapse sidebar navigation'}
            aria-expanded={!isCollapsed}
            className="flex w-full items-center justify-center gap-2 rounded-lg border border-slate-800/90 bg-slate-900/70 px-2.5 py-2 text-xs text-slate-300 transition-colors hover:border-cyan-500/40 hover:bg-slate-900 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16]"
            title={isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {isCollapsed ? <ChevronRight className="h-4 w-4 text-cyan-400" /> : <ChevronLeft className="h-4 w-4 text-cyan-400" />}
            {!isCollapsed && <span className="text-xs">Collapse navigation</span>}
          </button>
        </div>
      )}
    </>
  );
};

export const Sidebar: React.FC<SidebarProps> = ({
  collapsed,
  onToggleCollapse,
  mobileOpen = false,
  onCloseMobile,
}) => {
  return (
    <>
      {/* Desktop Persistent Sidebar */}
      <aside
        className={cn(
          'relative z-30 hidden lg:flex flex-col shrink-0 border-r border-slate-800/80 bg-[#050b16] text-slate-200 transition-all duration-300 motion-reduce:transition-none select-none',
          collapsed ? 'w-16' : 'w-[268px]'
        )}
      >
        <SidebarContent
          isCollapsed={collapsed}
          onToggleCollapse={onToggleCollapse}
        />
      </aside>

      {/* Mobile & Tablet Slide-Over Drawer (< lg) */}
      {mobileOpen && (
        <aside
          role="dialog"
          aria-modal="true"
          aria-label="Mobile workspace navigation"
          className="fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] flex-col border-r border-slate-800/90 bg-[#050b16] text-slate-200 shadow-2xl shadow-black/60 lg:hidden select-none"
        >
          <SidebarContent
            isCollapsed={false}
            isMobile
            onToggleCollapse={onToggleCollapse}
            onCloseMobile={onCloseMobile}
          />
        </aside>
      )}
    </>
  );
};

export default Sidebar;
