import { useState } from "react";
import {
  evaluateImageStatus,
  eventKey,
  type AnomalyStatus,
  type InspectionImage,
} from "../types/anomaly";
import type { TrendConfig } from "../types/config";
import { imageUrl } from "../config/api";
import ImagePreview from "./ImagePreview";
import StatusBadge from "./StatusBadge";
import { Icon } from "./Icon";
// Badge wording for a single image's own score, so it can't be mistaken for the
// device status, which follows the moving average.
const scoreBadge: Partial<
  Record<AnomalyStatus, { tone: string; label: string }>
> = {
  CRITICAL: { tone: "critical", label: "Score above NG" },
  WARNING: { tone: "warning", label: "Score above Warning" },
};
function Thumbnail({
  event,
  config,
  open,
  scoreBadges,
}: {
  event: InspectionImage;
  config?: TrendConfig | null;
  open: () => void;
  scoreBadges: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const badgeStatus = evaluateImageStatus(event.score, config, event.status);
  const badge =
    scoreBadges && badgeStatus ? scoreBadge[badgeStatus] : undefined;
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
          {scoreBadges
            ? badge && (
                <span className={`status-badge ${badge.tone}`}>
                  <span className="status-dot" />
                  {badge.label}
                </span>
              )
            : badgeStatus && <StatusBadge status={badgeStatus} />}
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
  config,
  loading,
  error,
  limit = 8,
  emptyTitle = "No anomaly images in this range",
  emptyDescription = "Images will appear here when a device submits an inspection image.",
  scoreBadges = false,
}: {
  events: InspectionImage[];
  config?: TrendConfig | null;
  loading: boolean;
  error: string;
  limit?: number | null;
  emptyTitle?: string;
  emptyDescription?: string;
  /** Label badges as the image's own score rather than a status. */
  scoreBadges?: boolean;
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
              config={config}
              key={eventKey(event)}
              open={() => setPreview(event)}
              scoreBadges={scoreBadges}
            />
          ))
        )}
      </div>
      {preview && (
        <ImagePreview
          event={preview}
          config={config}
          close={() => setPreview(null)}
        />
      )}
    </>
  );
}
