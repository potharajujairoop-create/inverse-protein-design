import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import PageContainer from '@/components/layout/PageContainer';
import { StructureUploadResponse, ProcessedStructureResponse } from '@/types/api';
import {
  StructureUploadCard,
  ChainDiscoveryCard,
  ProcessedStructureCard,
} from '@/features/structure';
import { Info, ArrowRight, RotateCcw, CheckCircle2 } from 'lucide-react';

export const StructureIntakePage: React.FC = () => {
  const [uploadedStructure, setUploadedStructure] = useState<StructureUploadResponse | null>(null);
  const [processedStructure, setProcessedStructure] = useState<ProcessedStructureResponse | null>(
    null
  );

  const handleUploadSuccess = (response: StructureUploadResponse) => {
    setUploadedStructure(response);
    setProcessedStructure(null); // Reset downstream preprocessing when a new file is uploaded
  };

  const handleProcessedSuccess = (response: ProcessedStructureResponse) => {
    setProcessedStructure(response);
  };

  const handleReset = () => {
    setUploadedStructure(null);
    setProcessedStructure(null);
  };

  const steps = [
    {
      num: '01',
      label: 'Upload PDB',
      completed: Boolean(uploadedStructure),
      active: !uploadedStructure,
    },
    {
      num: '02',
      label: 'Select Chain & Model',
      completed: Boolean(processedStructure),
      active: Boolean(uploadedStructure) && !processedStructure,
    },
    {
      num: '03',
      label: 'Validate & Proceed',
      completed: Boolean(processedStructure),
      active: Boolean(processedStructure),
    },
  ];

  return (
    <PageContainer
      surface="dark"
      className="max-w-[1600px] space-y-6"
      title="Structure Intake & Preprocessing"
      description="Upload a target protein structure in PDB format, discover chains, check backbone continuity, and evaluate inverse-folding model compatibility."
      badge={
        <span className="inline-flex items-center rounded-full border border-cyan-500/35 bg-cyan-500/10 px-3 py-1 font-mono text-xs font-medium text-cyan-300">
          Stage 01
        </span>
      }
      actions={
        uploadedStructure && (
          <button
            type="button"
            onClick={handleReset}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-[#0b1426] px-3.5 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#040914]"
          >
            <RotateCcw className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
            <span>Upload New Structure</span>
          </button>
        )
      }
    >
      {/* 3-Step Workflow Progress Indicator */}
      <nav aria-label="Structure intake workflow steps" className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {steps.map((step) => (
          <div
            key={step.num}
            className={`flex items-center justify-between rounded-xl border px-4 py-3 text-xs transition-colors ${
              step.completed
                ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
                : step.active
                ? 'border-cyan-500/40 bg-cyan-500/10 text-cyan-200'
                : 'border-slate-800/80 bg-[#070e1d]/80 text-slate-400'
            }`}
          >
            <div className="flex items-center gap-2.5">
              <span
                className={`font-mono text-[11px] font-bold ${
                  step.completed
                    ? 'text-emerald-300'
                    : step.active
                    ? 'text-cyan-300'
                    : 'text-slate-500'
                }`}
              >
                STEP {step.num}
              </span>
              <span className="font-semibold text-white">{step.label}</span>
            </div>
            {step.completed ? (
              <span className="inline-flex items-center gap-1 font-mono text-[10px] text-emerald-300">
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                Done
              </span>
            ) : step.active ? (
              <span className="font-mono text-[10px] text-cyan-300">Current</span>
            ) : (
              <span className="font-mono text-[10px] text-slate-500">Pending</span>
            )}
          </div>
        ))}
      </nav>

      {/* Compact Dark Intake Specification Notice */}
      <div className="flex items-start gap-3 rounded-xl border border-cyan-500/25 bg-[#070e1d]/95 p-4 text-xs text-slate-300">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" aria-hidden="true" />
        <div className="space-y-1 leading-relaxed">
          <div className="font-semibold text-white">
            Scientific Pipeline Preprocessing Specifications
          </div>
          <p className="text-slate-300">
            Accepts standard PDB coordinate files (<code className="font-mono text-cyan-300">.pdb</code>, max 10 MB). The parser validates atomic continuity, resolves insertion codes, extracts Cartesian backbone coordinates (N, CA, C, O), and evaluates compatibility with ProteinSolver, ProteinMPNN, and ESM-IF1.
          </p>
          <p className="text-[11px] text-slate-400">
            <strong className="text-slate-300">Storage Notice:</strong> Uploaded structures are persisted for session retrieval and preprocessing caches prepare target backbone coordinates for downstream sequence generation.
          </p>
        </div>
      </div>

      {/* Step 1: Upload Card */}
      <StructureUploadCard
        onUploadSuccess={handleUploadSuccess}
        currentStructure={uploadedStructure}
      />

      {/* Step 2: Chain Discovery and Preprocessing Setup */}
      {uploadedStructure && (
        <ChainDiscoveryCard
          structureId={uploadedStructure.structure_id}
          modelCount={uploadedStructure.model_count}
          onProcessed={handleProcessedSuccess}
        />
      )}

      {/* Step 3: Processed Structure Verification & Downstream Transition */}
      {processedStructure && (
        <>
          <ProcessedStructureCard data={processedStructure} />

          {/* Workflow Next Step Link Preserving Downstream location.state.structure Contract */}
          <div className="flex flex-col gap-4 rounded-xl border border-cyan-500/35 bg-gradient-to-r from-[#0b1426] via-[#09162d] to-[#081b2e] p-5 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h3 className="text-sm font-semibold text-white">
                Structure Preprocessed Successfully
              </h3>
              <p className="mt-1 text-xs text-slate-300">
                Target backbone{' '}
                <span className="font-mono font-semibold text-cyan-300">
                  Chain {processedStructure.selected_chain}
                </span>{' '}
                ({processedStructure.sequence_length} AA) is ready for multi-model baseline sequence generation.
              </p>
            </div>

            <Link
              to="/generation"
              state={{ structure: processedStructure }}
              className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-5 py-2.5 text-xs font-semibold text-slate-950 shadow-lg shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
            >
              <span>Proceed to Sequence Generation</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          </div>
        </>
      )}
    </PageContainer>
  );
};

export default StructureIntakePage;
