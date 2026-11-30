import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import PageContainer from '@/components/layout/PageContainer';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import { StructureUploadResponse, ProcessedStructureResponse } from '@/types/api';
import {
  StructureUploadCard,
  ChainDiscoveryCard,
  ProcessedStructureCard,
} from '@/features/structure';
import { Info, ArrowRight, RotateCcw } from 'lucide-react';

export const StructureIntakePage: React.FC = () => {
  const [uploadedStructure, setUploadedStructure] = useState<StructureUploadResponse | null>(null);
  const [processedStructure, setProcessedStructure] = useState<ProcessedStructureResponse | null>(null);

  const handleUploadSuccess = (response: StructureUploadResponse) => {
    setUploadedStructure(response);
    setProcessedStructure(null); // Reset downstream preprocessing when new file is uploaded
  };

  const handleProcessedSuccess = (response: ProcessedStructureResponse) => {
    setProcessedStructure(response);
  };

  const handleReset = () => {
    setUploadedStructure(null);
    setProcessedStructure(null);
  };

  return (
    <PageContainer
      title="Structure Intake & Preprocessing"
      description="Upload target protein structure in PDB format, discover chains, check backbone continuity, and evaluate inverse-folding model compatibility."
      badge={<Badge variant="outline">Stage 01</Badge>}
      actions={
        uploadedStructure && (
          <Button
            variant="outline"
            size="sm"
            onClick={handleReset}
            className="gap-1.5 text-xs text-slate-600 hover:text-slate-900"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Upload New Structure
          </Button>
        )
      }
    >
      {/* Session Memory Information Callout */}
      <Alert variant="info">
        <Info className="h-4 w-4" />
        <AlertTitle>Scientific Pipeline Preprocessing Specifications</AlertTitle>
        <AlertDescription className="text-xs space-y-1">
          <p>
            Accepts standard PDB coordinate files (.pdb format, maximum 10 MB). The parser validates atomic
            continuity, resolves insertion codes, extracts Cartesian backbone coordinates (N, CA, C, O), and verifies
            compatibility with ProteinSolver, ProteinMPNN, and ESM-IF1.
          </p>
          <p className="text-[11px] text-slate-500 pt-0.5">
            <strong>Session Notice:</strong> Uploaded structures and extracted coordinate caches are managed in
            backend memory for the duration of the server session. Preprocessing prepares the target backbone for downstream sequence generation.
          </p>
        </AlertDescription>
      </Alert>

      {/* 1. Upload Card */}
      <StructureUploadCard
        onUploadSuccess={handleUploadSuccess}
        currentStructure={uploadedStructure}
      />

      {/* 2. Chain Discovery and Preprocessing Setup */}
      {uploadedStructure && (
        <ChainDiscoveryCard
          structureId={uploadedStructure.structure_id}
          modelCount={uploadedStructure.model_count}
          onProcessed={handleProcessedSuccess}
        />
      )}

      {/* 3. Processed Structure Results */}
      {processedStructure && (
        <>
          <ProcessedStructureCard data={processedStructure} />

          {/* Workflow Next Step Link */}
          <div className="flex items-center justify-between p-4 rounded-lg border border-blue-200 bg-blue-50/60 mt-4">
            <div>
              <h4 className="text-sm font-semibold text-blue-900">
                Structure Preprocessed Successfully
              </h4>
              <p className="text-xs text-blue-700 mt-0.5">
                Target backbone Chain {processedStructure.selected_chain} ({processedStructure.sequence_length} AA) is ready for multi-model baseline sequence generation.
              </p>
            </div>
            <Link to="/generation" state={{ structure: processedStructure }}>
              <Button className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4">
                Proceed to Sequence Generation
                <ArrowRight className="h-4 w-4" />
              </Button>
            </Link>
          </div>
        </>
      )}
    </PageContainer>
  );
};

export default StructureIntakePage;
