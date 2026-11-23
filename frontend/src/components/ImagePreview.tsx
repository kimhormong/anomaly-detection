import { useEffect, useRef } from "react";
import {
  evaluateImageStatus,
  type AnomalyStatus,
  type InspectionImage,
} from "../types/anomaly";
import type { TrendConfig } from "../types/config";
import { imageUrl } from "../config/api";
import StatusBadge from "./StatusBadge";
export default function ImagePreview({
  event,
  config,
  close,
}: {
  event: InspectionImage;
  config?: TrendConfig | null;
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const badgeStatus: AnomalyStatus | undefined = evaluateImageStatus(
    event.score,
    config,
    event.status,
  );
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
        {badgeStatus && <StatusBadge status={badgeStatus} />}
      </footer>
    </dialog>
  );
}
