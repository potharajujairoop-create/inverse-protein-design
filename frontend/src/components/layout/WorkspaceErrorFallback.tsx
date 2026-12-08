import React from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, LayoutDashboard, RotateCw } from 'lucide-react';

/**
 * Workspace-level route error recovery component rendered inside AppShell
 * so persistent sidebar and header navigation remain usable after an uncaught render error.
 */
export const WorkspaceErrorFallback: React.FC = () => {
  return (
    <div className="mx-auto flex w-full max-w-2xl flex-col items-center justify-center px-4 py-16 sm:px-6">
      <section
        role="alert"
        aria-labelledby="workspace-error-title"
        className="w-full rounded-xl border border-rose-500/35 bg-[#0b1426] p-6 text-center shadow-lg sm:p-8"
      >
        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-xl border border-rose-500/40 bg-rose-500/15 text-rose-300">
          <AlertTriangle className="h-6 w-6" aria-hidden="true" />
        </div>

        <h1 id="workspace-error-title" className="text-lg font-bold text-white sm:text-xl">
          Workspace View Unavailable
        </h1>

        <p className="mt-2 text-xs leading-relaxed text-slate-300 sm:text-sm">
          An unexpected display error prevented this view from rendering. Your workspace navigation bar remains active so you can return safely or reload this view.
        </p>

        <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
          <Link
            to="/dashboard"
            onClick={(e) => {
              if (window.location.pathname === '/dashboard') {
                e.preventDefault();
                window.location.reload();
              }
            }}
            className="inline-flex min-h-[38px] items-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-4 py-2 text-xs font-semibold text-slate-950 shadow-sm transition-all hover:from-cyan-400 hover:to-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
          >
            <LayoutDashboard className="h-4 w-4" aria-hidden="true" />
            <span>Return to Dashboard</span>
          </Link>

          <button
            type="button"
            onClick={() => window.location.reload()}
            className="inline-flex min-h-[38px] items-center gap-2 rounded-lg border border-slate-700 bg-[#070e1d] px-4 py-2 text-xs font-semibold text-slate-100 transition-colors hover:border-cyan-500/45 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
          >
            <RotateCw className="h-3.5 w-3.5 text-cyan-300" aria-hidden="true" />
            <span>Reload View</span>
          </button>
        </div>
      </section>
    </div>
  );
};

export default WorkspaceErrorFallback;
