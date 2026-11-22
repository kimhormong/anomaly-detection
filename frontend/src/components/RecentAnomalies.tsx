import { useState } from "react";
import type { InspectionImage } from "../types/anomaly";
import { eventKey } from "../types/anomaly";
import { imageUrl } from "../config/api";
import ImagePreview from "./ImagePreview";
import StatusBadge from "./StatusBadge";
import { Icon } from "./Icon";
function Thumbnail({
  event,
  open,
}: {
  event: InspectionImage;
  open: () => void;
}) {
  const [failed, setFailed] = useState(false);
  return (
    <article className="image-card">
      <button
        className="thumbnail"
        onClick={open}
        disabled={failed}
        aria-label={`Preview image from ${event.device_id} at ${new Date(event.timestamp).toLocaleString()}`}
      >
        {failed ? (
          <span>Image unavailable</span>
        ) : (
          <img
            src={imageUrl(event.image_url)}
            onError={() => setFailed(true)}
            loading="lazy"
            alt={`Inspection from ${event.device_id}`}
          />
        )}
        {!failed && (
          <span className="expand-image">
            <Icon name="arrow" size={16} />
          </span>
        )}
      </button>
      <div className="image-card-body">
        <div>
          <strong>{event.device_id}</strong>
          {event.status && <StatusBadge status={event.status} />}
        </div>
        <div className="image-meta">
          <span>
            Score <b>{event.score.toFixed(3)}</b>
          </span>
          <time dateTime={event.timestamp}>
            {new Date(event.timestamp).toLocaleString(undefined, {
              month: "short",
              day: "numeric",
              hour: "2-digit",
              minute: "2-digit",
              second: "2-digit",
            })}
          </time>
        </div>
      </div>
    </article>
  );
}
export default function RecentAnomalies({
  events,
  loading,
  error,
  limit = 8,
  emptyTitle = "No anomaly images in this range",
  emptyDescription = "Images will appear here when a device submits an inspection image.",
}: {
  events: InspectionImage[];
  loading: boolean;
  error: string;
  limit?: number | null;
  emptyTitle?: string;
  emptyDescription?: string;
}) {
  const [preview, setPreview] = useState<InspectionImage | null>(null);
  const available = events.filter((e) => imageUrl(e.image_url));
  const images = limit === null ? available : available.slice(0, limit);
  return (
    <>
      <div className="image-grid">
        {loading && !images.length ? (
          <p className="empty-text">Loading saved images…</p>
        ) : error ? (
          <p className="error-text">{error}</p>
        ) : !images.length ? (
          <div className="empty-images">
            <Icon name="image" size={28} />
            <div>
              <strong>{emptyTitle}</strong>
              <p>{emptyDescription}</p>
            </div>
          </div>
        ) : (
          images.map((event) => (
            <Thumbnail
              event={event}
              key={eventKey(event)}
              open={() => setPreview(event)}
            />
          ))
        )}
      </div>
      {preview && (
        <ImagePreview event={preview} close={() => setPreview(null)} />
      )}
    </>
  );
}
