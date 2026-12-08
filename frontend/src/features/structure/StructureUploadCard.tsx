import React, { useState, useRef, useId, DragEvent, ChangeEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { uploadStructure } from '@/services/apiServices';
import { StructureUploadResponse } from '@/types/api';
import { Upload, FileCode2, CheckCircle2, AlertCircle, Loader2 } from 'lucide-react';

interface StructureUploadCardProps {
  onUploadSuccess: (response: StructureUploadResponse) => void;
  currentStructure: StructureUploadResponse | null;
  disabled?: boolean;
}

const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024; // 10 MB strict limit

export const StructureUploadCard: React.FC<StructureUploadCardProps> = ({
  onUploadSuccess,
  currentStructure,
  disabled = false,
}) => {
  const [dragActive, setDragActive] = useState<boolean>(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const inputId = useId();

  const uploadMutation = useMutation({
    mutationFn: (file: File) => uploadStructure(file),
    onSuccess: (data) => {
      setValidationError(null);
      onUploadSuccess(data);
    },
    onError: (error: Error) => {
      setValidationError(error.message || 'Structure upload failed. Please verify the PDB file format.');
    },
  });

  const validateAndSetFile = (file: File) => {
    setValidationError(null);

    if (!file.name.toLowerCase().endsWith('.pdb')) {
      setValidationError(
        `Invalid file extension: "${file.name}". Only standard coordinate files (.pdb) are supported.`
      );
      setSelectedFile(null);
      return false;
    }

    if (file.size > MAX_FILE_SIZE_BYTES) {
      const sizeMB = (file.size / (1024 * 1024)).toFixed(2);
      setValidationError(
        `File size (${sizeMB} MB) exceeds the maximum allowed upload limit of 10 MB.`
      );
      setSelectedFile(null);
      return false;
    }

    if (file.size === 0) {
      setValidationError('Uploaded file is empty (0 bytes).');
      setSelectedFile(null);
      return false;
    }

    setSelectedFile(file);
    return true;
  };

  const isBusy = disabled || uploadMutation.isPending;

  const handleDrag = (e: DragEvent<HTMLButtonElement>) => {
    e.preventDefault();
    e.stopPropagation();
    if (isBusy) return;

    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true);
    } else if (e.type === 'dragleave') {
      setDragActive(false);
    }
  };

  const handleDrop = (e: DragEvent<HTMLButtonElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    if (isBusy) return;

    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      const file = e.dataTransfer.files[0];
      if (validateAndSetFile(file)) {
        uploadMutation.mutate(file);
      }
    }
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      const file = e.target.files[0];
      if (validateAndSetFile(file)) {
        uploadMutation.mutate(file);
      }
    }
  };

  const handleManualUploadClick = () => {
    if (fileInputRef.current && !isBusy) {
      fileInputRef.current.value = '';
      fileInputRef.current.click();
    }
  };

  const formatFileSize = (bytes: number): string => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  };

  return (
    <section
      aria-labelledby="upload-card-title"
      className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-5 sm:p-6 shadow-lg shadow-slate-950/35 space-y-4"
    >
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-300">
              <FileCode2 className="h-4 w-4" aria-hidden="true" />
            </div>
            <h2 id="upload-card-title" className="text-base font-semibold text-white">
              1. Upload Target PDB Structure
            </h2>
          </div>
          <p className="text-xs text-slate-400">
            Select or drag a coordinate PDB file (.pdb format, max 10 MB) representing the target protein backbone.
          </p>
        </div>

        {currentStructure && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-200">
            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            Uploaded
          </span>
        )}
      </div>

      {/* Visually Hidden File Input Associated via Ref & Aria */}
      <input
        id={inputId}
        ref={fileInputRef}
        type="file"
        accept=".pdb"
        tabIndex={-1}
        aria-label="PDB file input (.pdb, maximum 10 MB)"
        onChange={handleFileChange}
        disabled={isBusy}
        className="sr-only"
      />

      {/* Keyboard-Accessible Semantic Button Dropzone */}
      <button
        type="button"
        onClick={handleManualUploadClick}
        onDragEnter={handleDrag}
        onDragLeave={handleDrag}
        onDragOver={handleDrag}
        onDrop={handleDrop}
        disabled={isBusy}
        aria-describedby={`${inputId}-hint`}
        aria-label={
          selectedFile
            ? `Selected PDB file ${selectedFile.name}. Activate to choose a different .pdb file.`
            : 'Upload target PDB structure file (.pdb, max 10 MB). Press Enter or Space, or drag and drop a file.'
        }
        className={`flex w-full flex-col items-center justify-center rounded-xl border-2 border-dashed p-7 sm:p-9 text-center transition-colors motion-reduce:transition-none focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426] ${
          dragActive
            ? 'border-cyan-400 bg-cyan-500/15 shadow-lg shadow-cyan-950/40'
            : isBusy
            ? 'cursor-not-allowed border-slate-800 bg-[#070e1d]/70 opacity-65'
            : 'cursor-pointer border-cyan-500/35 bg-[#070e1d]/90 hover:border-cyan-400/70 hover:bg-[#081529]'
        }`}
      >
        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full border border-cyan-500/30 bg-cyan-500/10 text-cyan-300">
          {uploadMutation.isPending ? (
            <Loader2 className="h-6 w-6 animate-spin text-cyan-300 motion-reduce:animate-none" aria-hidden="true" />
          ) : (
            <Upload className="h-6 w-6" aria-hidden="true" />
          )}
        </div>

        <span className="text-sm font-medium text-white">
          {uploadMutation.isPending
            ? 'Uploading and parsing structure...'
            : selectedFile
            ? selectedFile.name
            : 'Click, press Enter, or drag and drop a .pdb file here'}
        </span>

        <span id={`${inputId}-hint`} className="mt-1.5 text-xs text-slate-400">
          {selectedFile
            ? `${formatFileSize(selectedFile.size)} • Activate again to replace file`
            : 'Accepted format: standard .pdb coordinate file (maximum 10 MB)'}
        </span>
      </button>

      {/* Validation / Upload Error Alert */}
      {validationError && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-lg border border-red-500/40 bg-red-950/40 p-3.5 text-xs text-red-100"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
          <div>
            <div className="font-semibold text-red-200">Upload Error</div>
            <div className="mt-0.5 leading-relaxed text-red-200/90">{validationError}</div>
          </div>
        </div>
      )}

      {/* Uploaded Structure Summary Metadata */}
      {currentStructure && !uploadMutation.isPending && (
        <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-2.5">
            <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Uploaded Structure Metadata
            </span>
            <code className="rounded border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-xs font-semibold text-cyan-200">
              ID: {currentStructure.structure_id}
            </code>
          </div>

          <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <span className="block text-[11px] text-slate-400">Filename</span>
              <span
                className="mt-0.5 block truncate font-medium text-white"
                title={currentStructure.filename}
              >
                {currentStructure.filename}
              </span>
            </div>
            <div>
              <span className="block text-[11px] text-slate-400">Models in PDB</span>
              <span className="mt-0.5 block font-mono font-semibold text-white">
                {currentStructure.model_count}
              </span>
            </div>
            <div>
              <span className="block text-[11px] text-slate-400">Total Residues</span>
              <span className="mt-0.5 block font-mono font-semibold text-white">
                {currentStructure.total_residues}
              </span>
            </div>
            <div>
              <span className="block text-[11px] text-slate-400">Available Chains</span>
              <div className="mt-1 flex flex-wrap gap-1.5">
                {currentStructure.available_chains.map((chain) => (
                  <span
                    key={chain}
                    className="rounded border border-teal-500/35 bg-teal-500/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-teal-200"
                  >
                    {chain}
                  </span>
                ))}
              </div>
            </div>
          </div>

          {currentStructure.message && (
            <p className="inline-flex items-center gap-1.5 pt-1 text-xs font-medium text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{currentStructure.message}</span>
            </p>
          )}
        </div>
      )}
    </section>
  );
};

export default StructureUploadCard;
