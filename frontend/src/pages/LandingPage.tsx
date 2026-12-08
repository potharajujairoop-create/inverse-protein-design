import React from 'react';
import { Link } from 'react-router-dom';
import {
  Dna,
  FileCode2,
  Cpu,
  Droplets,
  Flame,
  Boxes,
  TrendingUp,
  ArrowRight,
  ChevronDown,
  Layers,
  ShieldCheck,
  Sparkles,
  Scale,
} from 'lucide-react';
import { LandingNavbar, HeroProteinVisual, useScrollReveal } from '@/features/landing';

interface CapabilityCardItem {
  title: string;
  tag: string;
  description: string;
  detail: string;
  icon: React.ComponentType<{ className?: string }>;
}

const CAPABILITIES: CapabilityCardItem[] = [
  {
    title: 'Structure-Conditioned Sequence Generation',
    tag: 'ProteinSolver · ProteinMPNN · ESM-IF1',
    description:
      'Samples candidate amino acid sequences conditioned directly on standardized N, Cα, C, O target backbone coordinates across three inverse-folding architectures.',
    detail: 'Deterministic SHA-256 hashing merges cross-model duplicates while retaining full occurrence provenance.',
    icon: Cpu,
  },
  {
    title: 'Protein Solubility Prediction (NetSolP)',
    tag: 'Computational [0.0, 1.0]',
    description:
      'Estimates relative aqueous soluble expression propensity in E. coli from primary amino acid sequences without wet-lab overexpression.',
    detail: 'Reported as a continuous computational score; complements rather than replaces experimental expression assays.',
    icon: Droplets,
  },
  {
    title: 'Thermostability Prediction (TmProt)',
    tag: 'Computational Tm (°C)',
    description:
      'Predicts putative protein melting temperatures in degrees Celsius via out-of-process ESM2-650M Colab batch inference workflows.',
    detail: 'Evaluated offline via structured FASTA/ZIP bundle exchange to avoid overloading local workstation GPUs.',
    icon: Flame,
  },
  {
    title: 'Structural Evaluation & Superposition',
    tag: 'ESMFold pLDDT · Kabsch RMSD · TM-like',
    description:
      'Ingests ESMFold 3D bundles, checks per-residue Cα B-factor pLDDT precision, and performs rigid-body Kabsch superposition against the target.',
    detail: 'Computes canonical pLDDT [0–100], Cα RMSD (Å), and fixed-alignment TM-like fidelity (distinct from TM-align).',
    icon: Boxes,
  },
  {
    title: 'Multi-Objective Pareto Ranking',
    tag: 'deb_fast_non_dominated_sort_v1',
    description:
      'Ranks complete-case candidates across competing biophysical and structural objectives simultaneously rather than collapsing metrics into one score.',
    detail: 'Surfaces Front 1 non-dominated trade-offs across dedicated optimization profiles without heuristic scalar weights.',
    icon: TrendingUp,
  },
];

const WORKFLOW_STEPS = [
  {
    step: '01',
    title: 'Target Protein Structure Input',
    subtitle: 'PDB Upload & Standardization',
    description:
      'Upload a coordinate PDB file, select a target chain, validate atomic continuity across N, Cα, C, O backbones, and verify generator readiness.',
    icon: FileCode2,
  },
  {
    step: '02',
    title: 'Candidate Sequence Generation',
    subtitle: 'Multi-Model Sampling',
    description:
      'Execute ProteinSolver, ProteinMPNN, and ESM-IF1 conditioned on the target backbone, followed by deterministic SHA-256 deduplication.',
    icon: Dna,
  },
  {
    step: '03',
    title: 'Physicochemical Property Prediction',
    subtitle: 'Biophysics · NetSolP · TmProt',
    description:
      'Compute ProtParam descriptors, BLOSUM62 similarity, and S4PRED secondary structure locally alongside NetSolP solubility and TmProt Tm.',
    icon: Flame,
  },
  {
    step: '04',
    title: 'Structural Evaluation',
    subtitle: 'ESMFold Ingestion & Kabsch',
    description:
      'Verify imported ESMFold PDB archives against manifests and compute canonical mean pLDDT, Cα RMSD, and fixed-alignment TM-like scores.',
    icon: Boxes,
  },
  {
    step: '05',
    title: 'Pareto-Based Candidate Ranking',
    subtitle: 'Non-Dominated Frontiers',
    description:
      'Partition eligible sequences into Front 1, Front 2, and subsequent dominance tiers under Profile A, Profile B, or Profile C.',
    icon: TrendingUp,
  },
];

const RANKING_PROFILES = [
  {
    id: 'Profile A',
    name: 'Biophysical Dual-Objective',
    objectives: ['NetSolP Solubility Propensity (↑ Maximize)', 'TmProt Melting Temperature in °C (↑ Maximize)'],
    summary:
      'Evaluated strictly on primary sequence property predictions without structural coordinate dependencies, highlighting soluble and thermostable candidates.',
    badgeClass: 'border-cyan-500/30 bg-cyan-500/10 text-cyan-300',
  },
  {
    id: 'Profile B',
    name: 'Structural Quality Dual-Objective',
    objectives: ['ESMFold Mean pLDDT [0–100] (↑ Maximize)', 'Fixed-Alignment TM-like Score [0–1] (↑ Maximize)'],
    summary:
      'Prioritizes predicted 3D confidence and backbone congruence against the target coordinate space. Cα RMSD is tracked descriptively and excluded from Pareto dominance.',
    badgeClass: 'border-teal-500/30 bg-teal-500/10 text-teal-300',
  },
  {
    id: 'Profile C',
    name: 'Combined Evaluation Objectives',
    objectives: [
      'NetSolP Solubility [0–1] (↑ Maximize)',
      'TmProt Melting Temp (°C) (↑ Maximize)',
      'ESMFold Mean pLDDT [0–100] (↑ Maximize)',
      'Fixed-Alignment TM-like [0–1] (↑ Maximize)',
    ],
    summary:
      'Four-dimensional Pareto sorting balancing expressibility, thermal stability, local confidence, and target backbone fidelity concurrently.',
    badgeClass: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
  },
];

const RevealSection: React.FC<{
  id?: string;
  className?: string;
  children: React.ReactNode;
}> = ({ id, className = '', children }) => {
  const { ref, isVisible } = useScrollReveal<HTMLElement>(0.08);
  return (
    <section
      id={id}
      ref={ref}
      className={`pn-reveal ${isVisible ? 'pn-reveal-visible' : ''} ${className}`}
    >
      {children}
    </section>
  );
};

export const LandingPage: React.FC = () => {
  const scrollToWorkflow = () => {
    const el = document.getElementById('workflow');
    if (!el) return;
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    el.scrollIntoView({ behavior: prefersReduced ? 'auto' : 'smooth', block: 'start' });
  };

  return (
    <div className="min-h-screen overflow-x-clip bg-[#040914] text-slate-100 font-sans selection:bg-cyan-500 selection:text-slate-950">
      {/* Subtle architectural background grid */}
      <div
        className="pointer-events-none fixed inset-0 z-0 opacity-[0.14]"
        style={{
          backgroundImage:
            'linear-gradient(to right, rgba(51, 65, 85, 0.35) 1px, transparent 1px), linear-gradient(to bottom, rgba(51, 65, 85, 0.35) 1px, transparent 1px)',
          backgroundSize: '64px 64px',
        }}
      />

      {/* A. Top Navigation Bar */}
      <LandingNavbar />

      <main className="relative z-10">
        {/* B. Hero Section */}
        <section
          id="hero"
          className="relative mx-auto max-w-7xl px-4 pt-12 pb-16 sm:px-6 sm:pt-16 sm:pb-24 lg:px-8 lg:pt-20 lg:pb-28"
        >
          <div className="grid grid-cols-1 items-center gap-12 lg:grid-cols-12 lg:gap-10">
            {/* Hero Left Copy */}
            <div className="lg:col-span-6 space-y-6">
              <div className="pn-hero-enter inline-flex items-center gap-2 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-3.5 py-1 text-xs font-mono text-cyan-300">
                <Sparkles className="h-3.5 w-3.5" />
                <span>Computational Inverse Protein Design Platform</span>
              </div>

              <h1 className="pn-hero-enter pn-delay-100 text-4xl font-bold tracking-tight text-white sm:text-5xl lg:text-6xl lg:leading-[1.08]">
                Design the Future of{' '}
                <span className="bg-gradient-to-r from-cyan-300 via-teal-300 to-cyan-400 bg-clip-text text-transparent">
                  Proteins.
                </span>
              </h1>

              <p className="pn-hero-enter pn-delay-200 max-w-2xl text-base leading-relaxed text-slate-300 sm:text-lg">
                An AI-powered inverse protein design platform that transforms target protein structures into candidate sequences and evaluates their properties through computational intelligence.
              </p>

              {/* Hero CTAs */}
              <div className="pn-hero-enter pn-delay-300 flex flex-col sm:flex-row items-stretch sm:items-center gap-3.5 pt-2">
                <Link
                  to="/dashboard"
                  className="inline-flex items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-6 py-3 text-sm font-semibold text-slate-950 shadow-lg shadow-cyan-950/50 transition-all hover:from-cyan-400 hover:to-teal-400 hover:-translate-y-0.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#040914]"
                >
                  <span>Explore ProteoNova</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>

                <button
                  type="button"
                  onClick={scrollToWorkflow}
                  className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-700 bg-slate-900/70 px-6 py-3 text-sm font-medium text-slate-200 transition-all hover:border-cyan-500/50 hover:bg-slate-800/80 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#040914]"
                >
                  <span>Discover How It Works</span>
                  <ChevronDown className="h-4 w-4 text-cyan-400" />
                </button>
              </div>

              {/* Grounded Platform Indicators */}
              <div className="pn-hero-enter pn-delay-400 grid grid-cols-3 gap-4 border-t border-slate-800/80 pt-6 text-xs">
                <div>
                  <div className="font-mono text-slate-400">Inverse Folding</div>
                  <div className="mt-1 font-semibold text-slate-200">3 Pretrained Models</div>
                </div>
                <div>
                  <div className="font-mono text-slate-400">Verification</div>
                  <div className="mt-1 font-semibold text-slate-200">SHA-256 &amp; Provenance</div>
                </div>
                <div>
                  <div className="font-mono text-slate-400">Selection</div>
                  <div className="mt-1 font-semibold text-slate-200">3 Pareto Profiles</div>
                </div>
              </div>
            </div>

            {/* Hero Right Visualization */}
            <div className="pn-hero-enter pn-delay-200 lg:col-span-6">
              <HeroProteinVisual />
            </div>
          </div>
        </section>

        {/* C. About ProteoNova */}
        <RevealSection
          id="about"
          className="scroll-mt-20 border-t border-slate-800/70 bg-[#070e1d]/80 py-16 sm:py-20"
        >
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="max-w-3xl space-y-3">
              <div className="text-xs font-mono uppercase tracking-widest text-cyan-400">
                About ProteoNova
              </div>
              <h2 className="text-2xl font-bold tracking-tight text-white sm:text-3xl">
                Closing the Loop from 3D Backbone to Prioritized Candidate Sequences
              </h2>
              <p className="text-sm leading-relaxed text-slate-300 sm:text-base">
                ProteoNova integrates structure-conditioned neural sequence design with deterministic biophysical characterization, predicted structural validation, and transparent multi-objective ranking.
              </p>
            </div>

            <div className="mt-10 grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-5 transition-colors hover:border-cyan-500/40">
                <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg bg-cyan-500/15 text-cyan-300 border border-cyan-500/20">
                  <Dna className="h-4 w-4" />
                </div>
                <h3 className="text-sm font-semibold text-white">What Inverse Protein Design Is</h3>
                <p className="mt-2 text-xs leading-relaxed text-slate-400">
                  Given a desired three-dimensional protein backbone geometry, inverse folding predicts amino acid sequences capable of adopting that target fold.
                </p>
              </div>

              <div className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-5 transition-colors hover:border-cyan-500/40">
                <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg bg-teal-500/15 text-teal-300 border border-teal-500/20">
                  <Cpu className="h-4 w-4" />
                </div>
                <h3 className="text-sm font-semibold text-white">Why Structure Conditioning Matters</h3>
                <p className="mt-2 text-xs leading-relaxed text-slate-400">
                  Multiple distinct sequence families can stabilize an identical fold while exhibiting widely different solubility, thermal resilience, and structural confidence.
                </p>
              </div>

              <div className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-5 transition-colors hover:border-cyan-500/40">
                <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg bg-cyan-500/15 text-cyan-300 border border-cyan-500/20">
                  <ShieldCheck className="h-4 w-4" />
                </div>
                <h3 className="text-sm font-semibold text-white">Why Candidate Evaluation Is Essential</h3>
                <p className="mt-2 text-xs leading-relaxed text-slate-400">
                  Raw sequence log-likelihoods alone do not confirm foldability or soluble expression. Independent predictors isolate viable designs prior to wet-lab testing.
                </p>
              </div>

              <div className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-5 transition-colors hover:border-cyan-500/40">
                <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-300 border border-emerald-500/20">
                  <Scale className="h-4 w-4" />
                </div>
                <h3 className="text-sm font-semibold text-white">Unified End-to-End Traceability</h3>
                <p className="mt-2 text-xs leading-relaxed text-slate-400">
                  ProteoNova connects generation, local ProtParam &amp; S4PRED profiling, NetSolP/TmProt properties, ESMFold comparison, and Pareto ranking under SQLite persistence.
                </p>
              </div>
            </div>
          </div>
        </RevealSection>

        {/* D. Core Capabilities */}
        <RevealSection id="capabilities" className="scroll-mt-20 py-16 sm:py-20">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
              <div className="max-w-2xl space-y-3">
                <div className="text-xs font-mono uppercase tracking-widest text-cyan-400">
                  Core Capabilities
                </div>
                <h2 className="text-2xl font-bold tracking-tight text-white sm:text-3xl">
                  Five Integrated Pillars of Computational Protein Engineering
                </h2>
              </div>
              <p className="max-w-md text-xs leading-relaxed text-slate-400">
                All predictive and structural outputs are in silico computational estimates with explicit provenance metadata—never overstated as wet-lab proof.
              </p>
            </div>

            <div className="mt-10 grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
              {CAPABILITIES.map((cap) => {
                const Icon = cap.icon;
                return (
                  <div
                    key={cap.title}
                    className="group relative flex flex-col justify-between rounded-xl border border-slate-800/90 bg-[#0b1426]/85 p-6 transition-all duration-300 hover:-translate-y-1 hover:border-cyan-500/50 hover:bg-[#0e1930] hover:shadow-xl hover:shadow-cyan-950/30"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-3">
                        <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-cyan-500/25 bg-cyan-500/10 text-cyan-300 transition-colors group-hover:bg-cyan-500/20">
                          <Icon className="h-5 w-5" />
                        </div>
                        <span className="rounded border border-slate-700/80 bg-slate-900/90 px-2 py-0.5 text-[10px] font-mono text-teal-300">
                          {cap.tag}
                        </span>
                      </div>

                      <h3 className="mt-4 text-base font-semibold text-white group-hover:text-cyan-200 transition-colors">
                        {cap.title}
                      </h3>
                      <p className="mt-2 text-xs leading-relaxed text-slate-300">
                        {cap.description}
                      </p>
                    </div>

                    <div className="mt-4 border-t border-slate-800/80 pt-3 text-[11px] leading-relaxed text-slate-400">
                      {cap.detail}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </RevealSection>

        {/* E. How ProteoNova Works */}
        <RevealSection
          id="workflow"
          className="scroll-mt-20 border-t border-slate-800/70 bg-[#070e1d]/80 py-16 sm:py-20"
        >
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="max-w-3xl space-y-3">
              <div className="text-xs font-mono uppercase tracking-widest text-teal-400">
                Pipeline Architecture
              </div>
              <h2 className="text-2xl font-bold tracking-tight text-white sm:text-3xl">
                How ProteoNova Works
              </h2>
              <p className="text-sm leading-relaxed text-slate-300">
                Five traceable computational stages transform an uploaded PDB target structure into validated, Pareto-ranked sequence candidates.
              </p>
            </div>

            {/* Desktop Progressive Flow with Animated Connectors */}
            <div className="relative mt-12">
              <div className="pointer-events-none hidden lg:block absolute top-11 left-[8%] right-[8%] h-6" aria-hidden="true">
                <svg className="h-full w-full" preserveAspectRatio="none" viewBox="0 0 1000 24">
                  <line
                    x1="0"
                    y1="12"
                    x2="1000"
                    y2="12"
                    stroke="rgba(34, 211, 238, 0.35)"
                    strokeWidth="2"
                    className="pn-workflow-dash"
                  />
                </svg>
              </div>

              <div className="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-5">
                {WORKFLOW_STEPS.map((item) => {
                  const Icon = item.icon;
                  return (
                    <div
                      key={item.step}
                      className="relative flex flex-col rounded-xl border border-slate-800/90 bg-slate-900/75 p-5 transition-all duration-300 hover:border-teal-500/50 hover:-translate-y-0.5"
                    >
                      <div className="flex items-center justify-between mb-4">
                        <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-cyan-500/30 bg-[#061022] text-cyan-300 shadow-inner">
                          <Icon className="h-5 w-5" />
                        </div>
                        <span className="font-mono text-xs font-bold text-teal-400">
                          STAGE {item.step}
                        </span>
                      </div>

                      <h3 className="text-sm font-semibold text-white">{item.title}</h3>
                      <div className="mt-0.5 text-[11px] font-mono text-cyan-300/90">
                        {item.subtitle}
                      </div>
                      <p className="mt-2.5 text-xs leading-relaxed text-slate-400">
                        {item.description}
                      </p>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </RevealSection>

        {/* F. Multi-Objective Ranking Introduction */}
        <RevealSection id="ranking-profiles" className="scroll-mt-20 py-16 sm:py-20">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="max-w-3xl space-y-3">
              <div className="text-xs font-mono uppercase tracking-widest text-cyan-400">
                Multi-Objective Decision Support
              </div>
              <h2 className="text-2xl font-bold tracking-tight text-white sm:text-3xl">
                Transparent Pareto Optimization Across Three Dedicated Profiles
              </h2>
              <p className="text-sm leading-relaxed text-slate-300">
                Protein engineering inherently involves trade-offs between soluble expression, thermal stability, and backbone fidelity. ProteoNova applies Deb&apos;s fast non-dominated sorting (<code className="font-mono text-cyan-300 text-xs">deb_fast_non_dominated_sort_v1</code>) rather than evolutionary NSGA-II sampling loops, partitioning complete-case candidates cleanly into Front 1 (non-dominated) and subsequent fronts.
              </p>
            </div>

            <div className="mt-10 grid grid-cols-1 gap-5 lg:grid-cols-3">
              {RANKING_PROFILES.map((prof) => (
                <div
                  key={prof.id}
                  className="flex flex-col justify-between rounded-xl border border-slate-800/90 bg-[#0b1426]/85 p-6 transition-colors hover:border-cyan-500/40"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className={`rounded-md border px-2.5 py-0.5 text-xs font-mono font-semibold ${prof.badgeClass}`}>
                        {prof.id}
                      </span>
                      <Layers className="h-4 w-4 text-slate-500" />
                    </div>

                    <h3 className="mt-3 text-base font-semibold text-white">{prof.name}</h3>
                    <p className="mt-2 text-xs leading-relaxed text-slate-400">{prof.summary}</p>
                  </div>

                  <div className="mt-5 border-t border-slate-800/80 pt-4 space-y-1.5">
                    <div className="text-[10px] font-mono uppercase tracking-wider text-slate-400">
                      Configured Objectives
                    </div>
                    <ul className="space-y-1">
                      {prof.objectives.map((obj) => (
                        <li key={obj} className="text-xs font-mono text-slate-200 flex items-start gap-1.5">
                          <span className="text-emerald-400">•</span>
                          <span>{obj}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </RevealSection>

        {/* G. Final Call-to-Action Section */}
        <RevealSection className="border-t border-slate-800/80 bg-gradient-to-b from-[#071021] to-[#040914] py-16 sm:py-24">
          <div className="mx-auto max-w-4xl px-4 text-center sm:px-6 lg:px-8">
            <h2 className="text-3xl font-bold tracking-tight text-white sm:text-4xl">
              Start Your Protein Design Journey.
            </h2>
            <p className="mx-auto mt-4 max-w-2xl text-sm leading-relaxed text-slate-300 sm:text-base">
              Enter the ProteoNova workspace to inspect persisted evaluation cohorts or upload a PDB backbone structure to begin multi-model inverse protein design.
            </p>
            <div className="mt-8 flex flex-col sm:flex-row items-center justify-center gap-3.5">
              <Link
                to="/dashboard"
                className="inline-flex items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-7 py-3.5 text-sm font-semibold text-slate-950 shadow-lg shadow-cyan-950/50 transition-all hover:from-cyan-400 hover:to-teal-400 hover:-translate-y-0.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#040914]"
              >
                <span>Open ProteoNova Dashboard</span>
                <ArrowRight className="h-4 w-4" />
              </Link>
              <Link
                to="/structure"
                className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-700 bg-slate-900/70 px-6 py-3.5 text-sm font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#040914]"
              >
                <span>Upload Target PDB</span>
              </Link>
            </div>
          </div>
        </RevealSection>
      </main>

      {/* H. Footer */}
      <footer className="relative z-10 border-t border-slate-800/90 bg-[#030711] py-10 text-xs text-slate-400">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="grid grid-cols-1 gap-8 md:grid-cols-3">
            <div className="space-y-2.5">
              <div className="flex items-center gap-2.5 text-white font-semibold text-sm">
                <Dna className="h-4 w-4 text-cyan-400" />
                <span>ProteoNova — IPDP-2</span>
              </div>
              <p className="leading-relaxed text-slate-400 max-w-xs">
                Computational inverse protein design pipeline integrating fixed-backbone sequence generation, biophysical profiling, ESMFold structural comparison, and Pareto ranking.
              </p>
            </div>

            <div>
              <div className="font-mono text-[11px] uppercase tracking-wider text-slate-300 mb-2.5">
                Platform Navigation
              </div>
              <ul className="space-y-1.5">
                <li>
                  <Link
                    to="/dashboard"
                    className="rounded-sm hover:text-cyan-300 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#030711]"
                  >
                    Application Dashboard
                  </Link>
                </li>
                <li>
                  <Link
                    to="/structure"
                    className="rounded-sm hover:text-cyan-300 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#030711]"
                  >
                    Structure Intake &amp; Preprocessing
                  </Link>
                </li>
                <li>
                  <Link
                    to="/candidates"
                    className="rounded-sm hover:text-cyan-300 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#030711]"
                  >
                    Candidate Explorer
                  </Link>
                </li>
                <li>
                  <Link
                    to="/ranking"
                    className="rounded-sm hover:text-cyan-300 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#030711]"
                  >
                    Pareto Candidate Ranking
                  </Link>
                </li>
              </ul>
            </div>

            <div>
              <div className="font-mono text-[11px] uppercase tracking-wider text-slate-300 mb-2.5">
                System Architecture
              </div>
              <p className="leading-relaxed text-slate-400">
                React + TypeScript SPA backed by FastAPI REST orchestration and SQLite persistence. Computational predictions require independent experimental validation prior to wet-lab synthesis.
              </p>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
};

export default LandingPage;
