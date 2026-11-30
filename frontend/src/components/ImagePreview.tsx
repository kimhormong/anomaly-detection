import { useEffect, useRef, useState } from "react";
import {
  evaluateImageStatus,
  type AnomalyStatus,
  type InspectionImage,
  type Verdict,
} from "../types/anomaly";
import { getReview } from "../services/anomalyApi";
import ReviewButtons from "./ReviewButtons";
import type { TrendConfig } from "../types/config";
import { imageUrl } from "../config/api";
import StatusBadge from "./StatusBadge";
export default function ImagePreview({
  event,
  config,
  close,
  onReviewed,
}: {
  event: InspectionImage;
  config?: TrendConfig | null;
  close: () => void;
  /** Called after the operator's review of this image is saved. */
  onReviewed?: (anomalyId: string, verdict: Verdict | null) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [review, setReview] = useState<Verdict | null>(null);
  const [reviewLoaded, setReviewLoaded] = useState(false);
  useEffect(() => {
    if (!event.id) return;
    const controller = new AbortController();
    getReview(event.device_id, event.id, controller.signal)
      .then((value) => setReview(value.verdict))
      .catch(() => {})
      .finally(() => {
        if (!controller.signal.aborted) setReviewLoaded(true);
      });
    return () => controller.abort();
  }, [event.device_id, event.id]);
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
        {event.id && reviewLoaded && (
          <span className="image-dialog-review">
            Really was
            <ReviewButtons
              deviceId={event.device_id}
              anomalyId={event.id}
              value={review}
              onChange={setReview}
              onSaved={(verdict) => onReviewed?.(event.id!, verdict)}
            />
          </span>
        )}
      </footer>
    </dialog>
  );
}
