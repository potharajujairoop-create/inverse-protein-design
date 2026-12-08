import React, { useMemo } from 'react';
import { Compass, AlertCircle } from 'lucide-react';

interface BackboneTracePreviewProps {
  caCoordinates?: Array<number[] | null> | null;
  selectedChain?: string;
}

interface ProjectedPoint {
  residueIndex: number;
  x: number;
  y: number;
}

interface PlaneProjection {
  title: string;
  xAxisLabel: string;
  yAxisLabel: string;
  polylines: string[];
  points: ProjectedPoint[];
  spanU: number;
  spanV: number;
}

const SVG_WIDTH = 320;
const SVG_HEIGHT = 220;
const PAD = 24;

function isValidCoord3D(coord: unknown): coord is [number, number, number] {
  return (
    Array.isArray(coord) &&
    coord.length >= 3 &&
    typeof coord[0] === 'number' &&
    typeof coord[1] === 'number' &&
    typeof coord[2] === 'number' &&
    Number.isFinite(coord[0]) &&
    Number.isFinite(coord[1]) &&
    Number.isFinite(coord[2])
  );
}

function projectPlane(
  caCoordinates: Array<number[] | null>,
  axisU: 0 | 1 | 2,
  axisV: 0 | 1 | 2,
  title: string,
  xAxisLabel: string,
  yAxisLabel: string
): PlaneProjection | null {
  const validEntries: Array<{ idx: number; u: number; v: number }> = [];
  for (let i = 0; i < caCoordinates.length; i++) {
    const c = caCoordinates[i];
    if (isValidCoord3D(c)) {
      validEntries.push({ idx: i, u: c[axisU], v: c[axisV] });
    }
  }

  if (validEntries.length === 0) {
    return null;
  }

  let minU = Infinity;
  let maxU = -Infinity;
  let minV = Infinity;
  let maxV = -Infinity;

  for (const item of validEntries) {
    if (item.u < minU) minU = item.u;
    if (item.u > maxU) maxU = item.u;
    if (item.v < minV) minV = item.v;
    if (item.v > maxV) maxV = item.v;
  }

  const spanU = maxU - minU;
  const spanV = maxV - minV;
  const innerW = SVG_WIDTH - PAD * 2;
  const innerH = SVG_HEIGHT - PAD * 2;

  const isDegenerateBoth = spanU <= 1e-6 && spanV <= 1e-6;
  const scaleU = spanU > 1e-6 ? innerW / spanU : Infinity;
  const scaleV = spanV > 1e-6 ? innerH / spanV : Infinity;
  const scale = isDegenerateBoth ? 0 : Math.min(scaleU, scaleV);

  const offsetX = PAD + (innerW - spanU * scale) / 2;
  const offsetY = PAD + (innerH - spanV * scale) / 2;

  const mapPoint = (u: number, v: number): { x: number; y: number } => {
    if (isDegenerateBoth) {
      return { x: SVG_WIDTH / 2, y: SVG_HEIGHT / 2 };
    }
    return {
      x: Number((offsetX + (u - minU) * scale).toFixed(2)),
      y: Number((SVG_HEIGHT - (offsetY + (v - minV) * scale)).toFixed(2)),
    };
  };

  // Preserve sequential order and never bridge across missing/invalid residues
  const polylines: string[] = [];
  const points: ProjectedPoint[] = [];
  let currentSegment: string[] = [];

  for (let i = 0; i < caCoordinates.length; i++) {
    const c = caCoordinates[i];
    if (isValidCoord3D(c)) {
      const mapped = mapPoint(c[axisU], c[axisV]);
      points.push({ residueIndex: i, x: mapped.x, y: mapped.y });
      currentSegment.push(`${mapped.x},${mapped.y}`);
    } else {
      if (currentSegment.length >= 2) {
        polylines.push(currentSegment.join(' '));
      }
      currentSegment = [];
    }
  }
  if (currentSegment.length >= 2) {
    polylines.push(currentSegment.join(' '));
  }

  return {
    title,
    xAxisLabel,
    yAxisLabel,
    polylines,
    points,
    spanU,
    spanV,
  };
}

export const BackboneTracePreview: React.FC<BackboneTracePreviewProps> = ({
  caCoordinates,
  selectedChain,
}) => {
  const analysis = useMemo(() => {
    if (!Array.isArray(caCoordinates) || caCoordinates.length === 0) {
      return { totalPositions: 0, validCount: 0, missingCount: 0, planes: [] as PlaneProjection[] };
    }

    let validCount = 0;
    for (const c of caCoordinates) {
      if (isValidCoord3D(c)) validCount++;
    }

    const xy = projectPlane(caCoordinates, 0, 1, 'XY Projection Plane', 'X (Å)', 'Y (Å)');
    const xz = projectPlane(caCoordinates, 0, 2, 'XZ Projection Plane', 'X (Å)', 'Z (Å)');
    const planes = [xy, xz].filter((p): p is PlaneProjection => p !== null);

    return {
      totalPositions: caCoordinates.length,
      validCount,
      missingCount: caCoordinates.length - validCount,
      planes,
    };
  }, [caCoordinates]);

  const chainLabel = selectedChain ? `Chain ${selectedChain}` : 'selected chain';

  return (
    <div className="rounded-xl border border-slate-800/90 bg-[#070e1d]/95 p-4 sm:p-5 space-y-3.5">
      <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2">
          <Compass className="h-4 w-4 text-cyan-400 shrink-0" aria-hidden="true" />
          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              2D Cα Coordinate Projection (from parsed PDB)
            </h4>
            <p className="text-[11px] text-slate-400 mt-0.5">
              Orthogonal Cartesian XY &amp; XZ backbone Cα trace in Ångströms for {chainLabel}. Not a 3D or predicted structure.
            </p>
          </div>
        </div>

        {analysis.totalPositions > 0 && (
          <div className="font-mono text-[11px] text-slate-300 shrink-0">
            Valid Cα: <span className="text-cyan-300 font-semibold">{analysis.validCount}</span> /{' '}
            {analysis.totalPositions}
            {analysis.missingCount > 0 && (
              <span className="ml-2 text-amber-300">({analysis.missingCount} omitted)</span>
            )}
          </div>
        )}
      </div>

      {analysis.validCount === 0 || analysis.planes.length === 0 ? (
        <div
          role="status"
          className="flex items-center gap-2.5 rounded-lg border border-dashed border-slate-800 bg-[#050b16] p-5 text-xs text-slate-400"
        >
          <AlertCircle className="h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
          <span>
            Cα coordinate projection unavailable: no valid finite Cartesian CA coordinates were found in the preprocessed response.
          </span>
        </div>
      ) : (
        <div
          role="img"
          aria-label={`2D Cα Coordinate Projection (from parsed PDB) showing XY and XZ orthogonal planes for ${chainLabel} across ${analysis.validCount} valid C-alpha positions.`}
          className="grid grid-cols-1 gap-4 md:grid-cols-2"
        >
          {analysis.planes.map((plane) => {
            const firstPt = plane.points[0];
            const lastPt = plane.points[plane.points.length - 1];
            return (
              <div
                key={plane.title}
                className="rounded-lg border border-slate-800/90 bg-[#050b16] p-3"
              >
                <div className="mb-2 flex items-center justify-between gap-2 text-[11px]">
                  <span className="font-mono font-semibold text-cyan-300">{plane.title}</span>
                  <span className="font-mono text-slate-400">
                    Span: {plane.spanU.toFixed(1)} × {plane.spanV.toFixed(1)} Å
                  </span>
                </div>

                <svg
                  viewBox={`0 0 ${SVG_WIDTH} ${SVG_HEIGHT}`}
                  className="h-48 w-full rounded border border-slate-800/70 bg-[#040914]"
                  aria-hidden="true"
                >
                  {/* Subtle reference grid */}
                  <line
                    x1={PAD}
                    y1={SVG_HEIGHT / 2}
                    x2={SVG_WIDTH - PAD}
                    y2={SVG_HEIGHT / 2}
                    stroke="#1e293b"
                    strokeDasharray="3 3"
                    strokeWidth="1"
                  />
                  <line
                    x1={SVG_WIDTH / 2}
                    y1={PAD}
                    x2={SVG_WIDTH / 2}
                    y2={SVG_HEIGHT - PAD}
                    stroke="#1e293b"
                    strokeDasharray="3 3"
                    strokeWidth="1"
                  />

                  {/* Connected consecutive C-alpha segments (never crossing missing residues) */}
                  {plane.polylines.map((pts, idx) => (
                    <polyline
                      key={idx}
                      fill="none"
                      stroke="#22d3ee"
                      strokeOpacity="0.85"
                      strokeWidth="2"
                      strokeLinejoin="round"
                      strokeLinecap="round"
                      points={pts}
                    />
                  ))}

                  {/* Individual C-alpha positions */}
                  {plane.points.map((pt) => (
                    <circle
                      key={pt.residueIndex}
                      cx={pt.x}
                      cy={pt.y}
                      r={plane.points.length > 150 ? 1.5 : 2.3}
                      fill="#14b8a6"
                    />
                  ))}

                  {/* N-terminus & C-terminus highlight markers */}
                  {firstPt && (
                    <circle
                      cx={firstPt.x}
                      cy={firstPt.y}
                      r="4"
                      fill="#22d3ee"
                      stroke="#040914"
                      strokeWidth="1.5"
                    />
                  )}
                  {lastPt && plane.points.length > 1 && (
                    <circle
                      cx={lastPt.x}
                      cy={lastPt.y}
                      r="4"
                      fill="#34d399"
                      stroke="#040914"
                      strokeWidth="1.5"
                    />
                  )}

                  {/* Plane axis captions */}
                  <text
                    x={SVG_WIDTH - PAD}
                    y={SVG_HEIGHT - 6}
                    textAnchor="end"
                    fill="#94a3b8"
                    fontSize="10"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {plane.xAxisLabel}
                  </text>
                  <text
                    x={8}
                    y={PAD - 6}
                    textAnchor="start"
                    fill="#94a3b8"
                    fontSize="10"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {plane.yAxisLabel}
                  </text>
                </svg>

                <div className="mt-2 flex items-center justify-between text-[10px] font-mono text-slate-400">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="inline-block h-2 w-2 rounded-full bg-cyan-400" />
                    N-term (idx {firstPt?.residueIndex})
                  </span>
                  {plane.points.length > 1 && lastPt && (
                    <span className="inline-flex items-center gap-1.5">
                      <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" />
                      C-term (idx {lastPt.residueIndex})
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

export default BackboneTracePreview;
