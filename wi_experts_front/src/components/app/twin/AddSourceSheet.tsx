"use client";
// Add a source to the twin: a public link (the backend turns YouTube into a
// video source) or a PDF/DOCX, marked as the expert's own words or a reference.
import { useRef, useState } from "react";
import { Button, Callout, ChoiceChips, Sheet, TextAction, TextField, UploadIcon } from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import * as api from "@/lib/api/twin";

const MAX_FILE_BYTES = 5 * 1024 * 1024;

function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "That didn't work. Try again.";
}

export function AddSourceSheet({
  onClose,
  onAdded,
}: {
  onClose: () => void;
  onAdded: (source: api.KnowledgeSource) => void;
}) {
  const [role, setRole] = useState<api.SourceRole>("own");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const chooseFile = (selected: File | null) => {
    setError("");
    if (selected && selected.size > MAX_FILE_BYTES) {
      setFile(null);
      setError("That file is too large (max 5 MB).");
      return;
    }
    setFile(selected);
  };

  const add = async () => {
    if (busy) return;
    if (!file && !url.trim()) {
      setError("Paste a link or upload a file first.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const source = file ? await api.addSourceFile(file, role) : await api.addSource(url.trim(), role);
      onAdded(source);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet open onClose={onClose} title="Add a source">
      <div className="flex flex-col gap-4">
        <ChoiceChips<api.SourceRole>
          label="Whose words are these?"
          options={[
            { value: "own", label: "I made this" },
            { value: "reference", label: "Someone I follow" },
          ]}
          value={role}
          onChange={setRole}
        />
        <TextField
          label="Link"
          type="url"
          inputMode="url"
          placeholder="https://your-site.com/page"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          disabled={busy || Boolean(file)}
          helper="A page, a site or a YouTube video."
        />
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf,.pdf,.docx"
          hidden
          onChange={(event) => chooseFile(event.target.files?.[0] ?? null)}
        />
        {file ? (
          <div className="flex items-center justify-between gap-3 rounded-md border border-border-subtle bg-surface-card p-3">
            <span className="caption min-w-0 truncate text-ink">{file.name}</span>
            <TextAction onClick={() => chooseFile(null)} disabled={busy}>Remove</TextAction>
          </div>
        ) : (
          <Button variant="secondary" icon={<UploadIcon />} onClick={() => inputRef.current?.click()} disabled={busy}>
            Upload a PDF or Word file
          </Button>
        )}
        {error && <Callout variant="consent">{error}</Callout>}
        <Button onClick={() => void add()} busy={busy} disabled={!file && !url.trim()}>
          Add source
        </Button>
      </div>
    </Sheet>
  );
}
