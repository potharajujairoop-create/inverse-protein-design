import React from 'react';

// Orthogonal 2D projection of PDB 1CSP Chain A (67 C-alpha residues) with normalized depth [0..1]
const BACKBONE_CA_POINTS: ReadonlyArray<readonly [number, number, number]> = [
  [141.6, 172.0, 0.71], [148.4, 216.4, 0.72], [181.0, 233.8, 0.79], [207.8, 268.4, 0.75],
  [248.5, 288.4, 0.75], [283.6, 287.7, 0.67], [283.9, 331.3, 0.63], [323.8, 325.4, 0.57],
  [347.4, 291.6, 0.52], [382.2, 293.2, 0.44], [408.3, 258.5, 0.49], [435.0, 256.6, 0.38],
  [401.4, 256.9, 0.29], [373.2, 229.4, 0.36], [332.6, 253.0, 0.36], [309.9, 287.4, 0.42],
  [267.9, 300.9, 0.47], [242.2, 288.4, 0.57], [215.8, 318.0, 0.63], [174.6, 304.6, 0.67],
  [141.4, 332.9, 0.72], [105.8, 340.9, 0.64], [125.6, 324.9, 0.54], [160.6, 341.2, 0.47],
  [204.1, 327.2, 0.48], [207.9, 283.5, 0.44], [243.7, 272.8, 0.36], [268.8, 237.4, 0.41],
  [299.7, 211.6, 0.35], [329.7, 183.4, 0.41], [310.7, 145.9, 0.36], [274.3, 154.7, 0.43],
  [300.2, 151.1, 0.54], [291.8, 114.3, 0.61], [324.1, 94.8, 0.69], [365.1, 75.0, 0.67],
  [403.7, 99.5, 0.64], [412.7, 137.1, 0.57], [372.6, 157.8, 0.54], [373.4, 202.4, 0.57],
  [349.1, 231.6, 0.65], [359.2, 269.3, 0.72], [339.0, 310.8, 0.72], [311.3, 312.7, 0.82],
  [306.0, 267.7, 0.83], [264.0, 249.9, 0.85], [248.2, 216.0, 0.77], [209.8, 191.5, 0.75],
  [197.7, 186.0, 0.63], [165.0, 182.0, 0.55], [158.1, 207.8, 0.44], [153.3, 180.9, 0.34],
  [138.5, 201.7, 0.23], [141.3, 184.7, 0.11], [145.2, 206.5, 0.0], [184.7, 226.3, 0.03],
  [163.7, 250.3, 0.13], [165.5, 243.4, 0.26], [204.2, 227.8, 0.32], [213.8, 209.1, 0.43],
  [214.8, 164.1, 0.45], [227.0, 137.0, 0.55], [251.4, 168.7, 0.61], [262.1, 153.4, 0.73],
  [289.0, 176.8, 0.8], [260.4, 187.3, 0.9], [272.6, 216.6, 1.0],
];

const POLYLINE_PATH = BACKBONE_CA_POINTS.map(([x, y]) => `${x},${y}`).join(' ');

const FLOATING_PARTICLES = [
  { x: 64, y: 88, r: 2.6, dur: '6.5s', delay: '0s', color: '#22d3ee' },
  { x: 452, y: 96, r: 2.2, dur: '8.2s', delay: '1.1s', color: '#14b8a6' },
  { x: 468, y: 348, r: 3.0, dur: '7.4s', delay: '0.5s', color: '#38bdf8' },
  { x: 76, y: 368, r: 2.2, dur: '9.0s', delay: '2.0s', color: '#2dd4bf' },
  { x: 260, y: 42, r: 2.0, dur: '6.8s', delay: '1.7s', color: '#22d3ee' },
  { x: 438, y: 214, r: 1.8, dur: '7.9s', delay: '0.8s', color: '#5eead4' },
];

export const HeroProteinVisual: React.FC = () => {
  return (
    <div
      className="relative mx-auto w-full max-w-[520px] select-none rounded-2xl border border-slate-800/80 bg-slate-900/55 p-4 sm:p-5 backdrop-blur-md shadow-2xl transition-transform duration-500 hover:-translate-y-1"
      aria-label="Vector C-alpha trace visualization of a 67-residue target protein backbone"
    >
      {/* Subtle radial glow backdrop */}
      <div
        className="pointer-events-none absolute -inset-2 rounded-3xl opacity-35 blur-2xl"
        style={{
          background: 'radial-gradient(circle at 50% 45%, rgba(34,211,238,0.22), rgba(20,184,166,0.08) 55%, transparent 75%)',
        }}
      />

      {/* Top Specimen Metadata Header */}
      <div className="relative z-10 flex items-center justify-between border-b border-slate-800/80 pb-3 text-[11px] font-mono text-slate-400">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-cyan-400" />
          <span className="text-slate-200 font-medium">Backbone Coordinate Trace</span>
        </div>
        <span className="rounded border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 text-[10px] text-cyan-300">
          N · Cα · C · O
        </span>
      </div>

      {/* Main Animated SVG Structure */}
      <div className="relative z-10 my-2 aspect-[520/405] w-full overflow-hidden">
        <svg viewBox="0 0 520 405" className="h-full w-full" role="img" aria-label="Protein C-alpha backbone trace">
          <defs>
            <linearGradient id="pnBackboneGrad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#38bdf8" />
              <stop offset="50%" stopColor="#22d3ee" />
              <stop offset="100%" stopColor="#14b8a6" />
            </linearGradient>
            <radialGradient id="pnCenterGlow" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#22d3ee" stopOpacity="0.16" />
              <stop offset="100%" stopColor="#0f172a" stopOpacity="0" />
            </radialGradient>
          </defs>

          <circle cx="260" cy="212" r="175" fill="url(#pnCenterGlow)" />

          {/* Subtle orbital coordinate guides */}
          <g className="pn-orbit-ring" style={{ transformOrigin: '260px 212px' }}>
            <circle
              cx="260"
              cy="212"
              r="164"
              fill="none"
              stroke="rgba(56, 189, 248, 0.16)"
              strokeWidth="1"
              strokeDasharray="4 8"
            />
          </g>
          <g className="pn-orbit-ring-reverse" style={{ transformOrigin: '260px 212px' }}>
            <circle
              cx="260"
              cy="212"
              r="128"
              fill="none"
              stroke="rgba(20, 184, 166, 0.14)"
              strokeWidth="1"
              strokeDasharray="2 10"
            />
          </g>

          {/* Floating Molecular Particles */}
          {FLOATING_PARTICLES.map((p, idx) => (
            <circle
              key={idx}
              cx={p.x}
              cy={p.y}
              r={p.r}
              fill={p.color}
              opacity={0.55}
              className="pn-float-particle"
              style={
                {
                  '--pn-dur': p.dur,
                  '--pn-delay': p.delay,
                } as React.CSSProperties
              }
            />
          ))}

          {/* Protein C-alpha Ribbon & Residue Nodes */}
          <g className="pn-protein-drift" style={{ transformOrigin: '260px 212px' }}>
            <polyline
              points={POLYLINE_PATH}
              fill="none"
              stroke="rgba(34, 211, 238, 0.16)"
              strokeWidth="9"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <polyline
              points={POLYLINE_PATH}
              fill="none"
              stroke="url(#pnBackboneGrad)"
              strokeWidth="3.2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            {BACKBONE_CA_POINTS.map(([cx, cy, depth], idx) => (
              <circle
                key={idx}
                cx={cx}
                cy={cy}
                r={2.2 + depth * 2.1}
                fill={depth > 0.6 ? '#22d3ee' : depth > 0.35 ? '#2dd4bf' : '#38bdf8'}
                opacity={0.35 + depth * 0.65}
              />
            ))}
          </g>
        </svg>
      </div>

      {/* Bottom Telemetry Strip (Real Pipeline Scopes) */}
      <div className="relative z-10 grid grid-cols-3 gap-2 border-t border-slate-800/80 pt-3 text-center">
        <div className="rounded-lg bg-slate-950/60 px-2 py-2 border border-slate-800/60">
          <div className="text-[10px] font-mono uppercase tracking-wider text-slate-400">Generators</div>
          <div className="mt-0.5 text-xs font-semibold text-cyan-300">3 Architectures</div>
        </div>
        <div className="rounded-lg bg-slate-950/60 px-2 py-2 border border-slate-800/60">
          <div className="text-[10px] font-mono uppercase tracking-wider text-slate-400">Deduplication</div>
          <div className="mt-0.5 text-xs font-semibold text-teal-300">SHA-256</div>
        </div>
        <div className="rounded-lg bg-slate-950/60 px-2 py-2 border border-slate-800/60">
          <div className="text-[10px] font-mono uppercase tracking-wider text-slate-400">Optimization</div>
          <div className="mt-0.5 text-xs font-semibold text-emerald-300">Pareto Fronts</div>
        </div>
      </div>
    </div>
  );
};

export default HeroProteinVisual;
