import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Dna, Menu, X, ArrowRight } from 'lucide-react';

interface NavLinkItem {
  label: string;
  targetId: string;
}

const SECTION_LINKS: NavLinkItem[] = [
  { label: 'Home', targetId: 'hero' },
  { label: 'About', targetId: 'about' },
  { label: 'Capabilities', targetId: 'capabilities' },
  { label: 'Workflow', targetId: 'workflow' },
];

export const LandingNavbar: React.FC = () => {
  const [mobileOpen, setMobileOpen] = useState(false);

  const handleScrollTo = (id: string) => {
    setMobileOpen(false);
    const el = document.getElementById(id);
    if (!el) return;
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    el.scrollIntoView({ behavior: prefersReduced ? 'auto' : 'smooth', block: 'start' });
  };

  return (
    <header className="sticky top-0 z-40 border-b border-slate-800/80 bg-[#050b16]/85 backdrop-blur-lg">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between px-4 sm:px-6 lg:px-8">
        {/* Brand */}
        <button
          type="button"
          onClick={() => handleScrollTo('hero')}
          className="flex items-center gap-3 rounded-lg text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16] group"
        >
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-gradient-to-br from-cyan-500 to-teal-500 text-slate-950 shadow-md transition-transform duration-300 group-hover:scale-105">
            <Dna className="h-5 w-5" />
          </div>
          <div className="flex flex-col">
            <span className="text-base font-bold tracking-tight text-white">ProteoNova</span>
            <span className="text-[10px] font-mono uppercase tracking-wider text-cyan-400">
              Inverse Protein Design
            </span>
          </div>
        </button>

        {/* Desktop Nav Links */}
        <nav className="hidden md:flex items-center gap-5" aria-label="Primary landing navigation">
          {SECTION_LINKS.map((item) => (
            <button
              key={item.targetId}
              type="button"
              onClick={() => handleScrollTo(item.targetId)}
              className="rounded-md px-1.5 py-1 text-sm font-medium text-slate-300 transition-colors hover:text-cyan-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16]"
            >
              {item.label}
            </button>
          ))}
        </nav>

        {/* Application Entry CTA */}
        <div className="hidden md:flex items-center gap-3">
          <Link
            to="/dashboard"
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-4 py-2 text-xs font-semibold text-cyan-200 transition-all hover:border-cyan-400 hover:bg-cyan-500/25 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16]"
          >
            <span>Open Application</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>

        {/* Mobile Hamburger */}
        <button
          type="button"
          onClick={() => setMobileOpen((prev) => !prev)}
          className="inline-flex md:hidden items-center justify-center rounded-lg border border-slate-800 p-2 text-slate-300 hover:bg-slate-800/70 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#050b16]"
          aria-label="Toggle navigation menu"
          aria-expanded={mobileOpen}
        >
          {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
        </button>
      </div>

      {/* Mobile Dropdown Drawer */}
      {mobileOpen && (
        <div className="md:hidden border-t border-slate-800/80 bg-[#060d1b] px-4 py-4 space-y-2">
          {SECTION_LINKS.map((item) => (
            <button
              key={item.targetId}
              type="button"
              onClick={() => handleScrollTo(item.targetId)}
              className="block w-full rounded-md px-3 py-2 text-left text-sm font-medium text-slate-200 hover:bg-slate-800/70 hover:text-cyan-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#060d1b]"
            >
              {item.label}
            </button>
          ))}
          <Link
            to="/dashboard"
            onClick={() => setMobileOpen(false)}
            className="mt-2 flex w-full items-center justify-center gap-2 rounded-lg bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 hover:bg-cyan-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 focus-visible:ring-offset-2 focus-visible:ring-offset-[#060d1b]"
          >
            <span>Open Application</span>
            <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
      )}
    </header>
  );
};

export default LandingNavbar;
