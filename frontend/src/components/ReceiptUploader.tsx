import { useState } from "react";
import { ApiError, api } from "../lib/api";
import type { ReceiptUploadResponse } from "../types";
import { Button, ErrorMessage } from "./Common";
import { Icon } from "./Icon";

const MAX_FILE_BYTES = 10 * 1024 * 1024;
const ACCEPTED_TYPES = new Set(["image/jpeg", "image/png", "application/pdf"]);

interface ReceiptUploaderProps {
  claimId: string;
  expenseId: string;
  onUploaded?: (response: ReceiptUploadResponse) => void;
}

export function ReceiptUploader({
  claimId,
  expenseId,
  onUploaded,
}: ReceiptUploaderProps) {
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<ReceiptUploadResponse | null>(null);
  const [error, setError] = useState("");

  function chooseFile(nextFile: File | null) {
    setError("");
    setResult(null);
    setProgress(0);
    if (!nextFile) {
      setFile(null);
      return;
    }

    const extensionAllowed = /\.(jpe?g|png|pdf)$/i.test(nextFile.name);
    if (!extensionAllowed || (nextFile.type && !ACCEPTED_TYPES.has(nextFile.type))) {
      setFile(null);
      setError("Choose a JPEG, PNG, or PDF file.");
      return;
    }
    if (nextFile.size > MAX_FILE_BYTES) {
      setFile(null);
      setError("The file exceeds the 10 MiB default upload limit.");
      return;
    }
    setFile(nextFile);
  }

  async function upload() {
    if (!file || uploading) {
      return;
    }
    setUploading(true);
    setError("");
    setProgress(0);
    try {
      const response = await api.uploadReceipt(
        claimId,
        expenseId,
        file,
        setProgress,
      );
      setResult(response);
      onUploaded?.(response);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Receipt upload failed. Try again.",
      );
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="receipt-uploader">
      {!result ? (
        <>
          <label className="file-drop">
            <input
              type="file"
              accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf"
              onChange={(event) => chooseFile(event.target.files?.[0] ?? null)}
              disabled={uploading}
            />
            <span className="file-drop-icon">
              <Icon name="upload" size={18} />
            </span>
            <span className="file-drop-copy">
              <strong>{file ? file.name : "Choose a receipt file"}</strong>
              <small>JPEG, PNG, or PDF · 10 MiB default maximum</small>
            </span>
            <span className="file-drop-action">{file ? "Change" : "Browse"}</span>
          </label>
          {uploading && (
            <div className="upload-progress" role="status">
              <div className="progress-track">
                <span style={{ width: `${progress}%` }} />
              </div>
              <span>{progress}% uploaded</span>
            </div>
          )}
          {error && <ErrorMessage message={error} />}
          <Button
            type="button"
            variant="secondary"
            onClick={upload}
            disabled={!file || uploading}
          >
            <Icon name="upload" size={16} />
            {uploading ? "Uploading receipt…" : "Upload receipt"}
          </Button>
        </>
      ) : (
        <div className="receipt-result">
          <div className="receipt-result-icon">
            <Icon name="check" size={18} />
          </div>
          <div className="receipt-result-copy">
            <strong>
              {result.extraction.manual_review_required
                ? "Receipt uploaded — manual review required."
                : "Receipt uploaded."}
            </strong>
            <span>
              {result.receipt.file_name} · {result.receipt.ocr_status.replaceAll("_", " ")}
            </span>
            {result.extraction.note && <small>{result.extraction.note}</small>}
          </div>
        </div>
      )}
    </div>
  );
}

