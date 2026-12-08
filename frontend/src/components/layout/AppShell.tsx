import React, { useEffect, useState } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import Sidebar from '@/components/layout/Sidebar';
import Header from '@/components/layout/Header';

export const AppShell: React.FC = () => {
  const [collapsed, setCollapsed] = useState<boolean>(false);
  const [mobileOpen, setMobileOpen] = useState<boolean>(false);
  const location = useLocation();

  // Close mobile drawer automatically on route changes
  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname, location.search]);

  // Close mobile drawer when Escape is pressed
  useEffect(() => {
    if (!mobileOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMobileOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [mobileOpen]);

  return (
    <div className="relative flex h-screen w-full overflow-hidden bg-[#040914] font-sans text-slate-100 antialiased">
      {/* Subtle architectural background grid consistent with landing page */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 z-0 opacity-[0.1]"
        style={{
          backgroundImage:
            'linear-gradient(to right, rgba(51, 65, 85, 0.35) 1px, transparent 1px), linear-gradient(to bottom, rgba(51, 65, 85, 0.35) 1px, transparent 1px)',
          backgroundSize: '64px 64px',
        }}
      />

      {/* Mobile Drawer Backdrop */}
      {mobileOpen && (
        <div
          aria-hidden="true"
          onClick={() => setMobileOpen(false)}
          className="fixed inset-0 z-40 bg-slate-950/75 backdrop-blur-sm lg:hidden"
        />
      )}

      {/* Persistent Desktop Sidebar & Responsive Mobile Drawer */}
      <Sidebar
        collapsed={collapsed}
        onToggleCollapse={() => setCollapsed((prev) => !prev)}
        mobileOpen={mobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
      />

      {/* Main Workspace Column */}
      <div className="relative z-10 flex min-w-0 flex-1 flex-col overflow-hidden">
        <Header
          mobileOpen={mobileOpen}
          onOpenMobileMenu={() => setMobileOpen((prev) => !prev)}
        />
        <main className="flex-1 overflow-y-auto overflow-x-hidden bg-[#040914]">
          <Outlet />
        </main>
      </div>
    </div>
  );
};

export default AppShell;
