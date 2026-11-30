import React from 'react';
import { NavLink, Link } from 'react-router-dom';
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
} from 'lucide-react';
import { NavItem } from '@/types/navigation';
import { cn } from '@/lib/utils';
import { Badge } from '@/components/ui/Badge';

export const NAVIGATION_ITEMS: NavItem[] = [
  {
    id: 'dashboard',
    label: 'Dashboard',
    path: '/',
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
    badge: 'Stage 4',
    description: 'Biophysical multi-objective optimization',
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
}

export const Sidebar: React.FC<SidebarProps> = ({ collapsed, onToggleCollapse }) => {
  return (
    <aside
      className={cn(
        'relative flex flex-col bg-slate-900 text-slate-200 border-r border-slate-800 transition-all duration-300 z-30 select-none',
        collapsed ? 'w-16' : 'w-64'
      )}
    >
      {/* Brand Header */}
      <div className="flex h-16 items-center px-4 border-b border-slate-800">
        <Link
          to="/"
          className="flex items-center gap-3 overflow-hidden group cursor-pointer"
          title="ProteoNova Dashboard"
        >
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-blue-500 to-cyan-500 text-white shadow-md group-hover:opacity-90 transition-opacity">
            <Dna className="h-5 w-5" />
          </div>
          {!collapsed && (
            <div className="flex flex-col truncate">
              <span className="text-base font-bold tracking-tight text-white group-hover:text-blue-200 transition-colors">
                ProteoNova
              </span>
              <span className="text-[10px] font-medium tracking-wider uppercase text-cyan-400">
                Inverse Protein Design
              </span>
            </div>
          )}
        </Link>
      </div>

      {/* Navigation Links */}
      <nav className="flex-1 space-y-1.5 p-3 overflow-y-auto">
        <div className={cn('px-2 py-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400', collapsed && 'text-center')}>
          {!collapsed ? 'Platform Navigation' : '•'}
        </div>
        {NAVIGATION_ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.id}
              to={item.path}
              title={collapsed ? `${item.label} — ${item.description}` : undefined}
              className={({ isActive }) =>
                cn(
                  'group flex items-center gap-3 rounded-md px-3 py-2.5 text-xs font-medium transition-all',
                  isActive
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'text-slate-300 hover:bg-slate-800 hover:text-white',
                  collapsed && 'justify-center px-2'
                )
              }
            >
              <Icon className="h-4 w-4 shrink-0 transition-transform group-hover:scale-110" />
              {!collapsed && (
                <div className="flex flex-1 items-center justify-between truncate">
                  <span className="truncate">{item.label}</span>
                  {item.badge && (
                    <Badge variant="navy" className="ml-2 text-[10px] px-1.5 py-0 bg-slate-800 text-slate-300 border-slate-700">
                      {item.badge}
                    </Badge>
                  )}
                </div>
              )}
            </NavLink>
          );
        })}
      </nav>

      {/* Scientific Version & Collapse Footer */}
      <div className="border-t border-slate-800 p-3">
        <button
          onClick={onToggleCollapse}
          className="flex w-full items-center justify-center gap-2 rounded-md bg-slate-800/80 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800 hover:text-white transition-colors"
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          {!collapsed && <span className="text-xs">Collapse navigation</span>}
        </button>
      </div>
    </aside>
  );
};

export default Sidebar;
