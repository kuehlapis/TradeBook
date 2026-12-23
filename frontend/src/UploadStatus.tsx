// At the bottom right while an upload is collapsed. Pressing it opens the upload again.
export function UploadStatus({ reading, onOpen }: { reading: boolean; onOpen: () => void }) {
  return (
    <button type="button" className="secondary upload-status" onClick={onOpen}>
      {reading && <span className="spinner" aria-hidden="true" />}
      <span role="status">{reading ? "Processing trades…" : "Upload finished. Check it"}</span>
    </button>
  );
}
