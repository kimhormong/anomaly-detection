import { useEffect, useRef } from "react";
import type { InspectionImage } from "../types/anomaly";
import { imageUrl } from "../config/api";
import StatusBadge from "./StatusBadge";
export default function ImagePreview({
  event,
  close,
}: {
  event: InspectionImage;
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog
      className="image-dialog"
      ref={dialog}
      onCancel={close}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <header>
        <div>
          <strong>{event.device_id}</strong>
          <p>{new Date(event.timestamp).toLocaleString()}</p>
        </div>
        <button
          className="icon-button"
          onClick={close}
          aria-label="Close image preview"
        >
          ✕
        </button>
      </header>
      <img
        src={imageUrl(event.image_url)}
        alt={`Anomaly inspection for ${event.device_id}`}
      />
      <footer>
        <span>
          Score <strong>{event.score.toFixed(4)}</strong>
        </span>
        {event.status && <StatusBadge status={event.status} />}
      </footer>
    </dialog>
  );
}
