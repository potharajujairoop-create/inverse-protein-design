import React, { useState, useRef, DragEvent, ChangeEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { uploadStructure } from '@/services/apiServices';
import { StructureUploadResponse } from '@/types/api';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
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

    // Validate file extension strictly
    if (!file.name.toLowerCase().endsWith('.pdb')) {
      setValidationError(`Invalid file extension: "${file.name}". Only standard coordinate files (.pdb) are supported.`);
      setSelectedFile(null);
      return false;
    }

    // Validate file size limit
    if (file.size > MAX_FILE_SIZE_BYTES) {
      const sizeMB = (file.size / (1024 * 1024)).toFixed(2);
      setValidationError(`File size (${sizeMB} MB) exceeds the maximum allowed upload limit of 10 MB.`);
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

  const handleDrag = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    if (disabled || uploadMutation.isPending) return;

    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true);
    } else if (e.type === 'dragleave') {
      setDragActive(false);
    }
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    if (disabled || uploadMutation.isPending) return;

    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      const file = e.dataTransfer.files[0];
      const isValid = validateAndSetFile(file);
      if (isValid) {
        uploadMutation.mutate(file);
      }
    }
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      const file = e.target.files[0];
      const isValid = validateAndSetFile(file);
      if (isValid) {
        uploadMutation.mutate(file);
      }
    }
  };

  const handleManualUploadClick = () => {
    if (fileInputRef.current && !uploadMutation.isPending && !disabled) {
      fileInputRef.current.click();
    }
  };

  const formatFileSize = (bytes: number): string => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  };

  return (
    <Card className="border-slate-200 shadow-sm">
      <CardHeader>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FileCode2 className="h-5 w-5 text-blue-600" />
            <CardTitle className="text-base font-semibold">1. Upload Target PDB Structure</CardTitle>
          </div>
          {currentStructure && (
            <Badge variant="success" className="gap-1">
              <CheckCircle2 className="h-3 w-3" />
              Uploaded
            </Badge>
          )}
        </div>
        <CardDescription>
          Select or drag a coordinate PDB file (.pdb format, max 10 MB) representing the target protein backbone.
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-4">
        {/* Drag and Drop Zone */}
        <div
          onDragEnter={handleDrag}
          onDragLeave={handleDrag}
          onDragOver={handleDrag}
          onDrop={handleDrop}
          onClick={handleManualUploadClick}
          className={`flex flex-col items-center justify-center p-8 border-2 border-dashed rounded-lg transition-colors cursor-pointer select-none ${
            dragActive
              ? 'border-blue-500 bg-blue-50/60'
              : disabled || uploadMutation.isPending
              ? 'border-slate-200 bg-slate-50 cursor-not-allowed opacity-60'
              : 'border-slate-300 hover:border-slate-400 bg-white hover:bg-slate-50/50'
          }`}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdb"
            onChange={handleFileChange}
            disabled={disabled || uploadMutation.isPending}
            className="hidden"
          />

          <div className="flex h-12 w-12 items-center justify-center rounded-full bg-blue-50 text-blue-600 mb-3">
            {uploadMutation.isPending ? (
              <Loader2 className="h-6 w-6 animate-spin text-blue-600" />
            ) : (
              <Upload className="h-6 w-6" />
            )}
          </div>

          <p className="text-sm font-medium text-slate-800">
            {uploadMutation.isPending
              ? 'Uploading and parsing structure...'
              : selectedFile
              ? selectedFile.name
              : 'Click to select PDB file or drag and drop here'}
          </p>

          <p className="text-xs text-slate-500 mt-1">
            {selectedFile ? formatFileSize(selectedFile.size) : 'Supported format: .pdb (up to 10 MB)'}
          </p>

          {selectedFile && !uploadMutation.isPending && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={(e) => {
                e.stopPropagation();
                handleManualUploadClick();
              }}
              className="mt-3 text-xs"
            >
              Choose different file
            </Button>
          )}
        </div>

        {/* Validation Error Alert */}
        {validationError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Upload Error</AlertTitle>
            <AlertDescription>{validationError}</AlertDescription>
          </Alert>
        )}

        {/* Uploaded Structure Summary Metadata */}
        {currentStructure && !uploadMutation.isPending && (
          <div className="rounded-md border border-slate-200 bg-slate-50 p-4 space-y-2">
            <div className="flex items-center justify-between border-b border-slate-200 pb-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Uploaded Structure Metadata
              </span>
              <span className="font-mono text-xs font-semibold text-slate-700">
                ID: {currentStructure.structure_id}
              </span>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-1 text-xs">
              <div>
                <span className="text-slate-500 block">Filename:</span>
                <span className="font-medium text-slate-800 truncate block" title={currentStructure.filename}>
                  {currentStructure.filename}
                </span>
              </div>
              <div>
                <span className="text-slate-500 block">Models in PDB:</span>
                <span className="font-semibold text-slate-800">{currentStructure.model_count}</span>
              </div>
              <div>
                <span className="text-slate-500 block">Total Residues:</span>
                <span className="font-semibold text-slate-800">{currentStructure.total_residues}</span>
              </div>
              <div>
                <span className="text-slate-500 block">Available Chains:</span>
                <div className="flex gap-1 flex-wrap mt-0.5">
                  {currentStructure.available_chains.map((chain) => (
                    <Badge key={chain} variant="secondary" className="px-1.5 py-0 font-mono text-[11px]">
                      {chain}
                    </Badge>
                  ))}
                </div>
              </div>
            </div>

            {currentStructure.message && (
              <p className="text-[11px] text-emerald-700 font-medium pt-1">
                ✓ {currentStructure.message}
              </p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
};
