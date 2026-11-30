import { useState } from "react";
import { saveReview } from "../services/anomalyApi";
import { errorMessage } from "../services/apiClient";
import type { Verdict } from "../types/anomaly";

const choices: { verdict: Verdict; label: string }[] = [
  { verdict: "defective", label: "Defect" },
  { verdict: "good", label: "Good" },
];

// Lets an operator say what an inspected item really was. Pressing the active
// choice again withdraws the review.
export default function ReviewButtons({
  deviceId,
  anomalyId,
  value,
  onChange,
  onSaved,
  compact = false,
}: {
  deviceId: string;
  anomalyId: string;
  value: Verdict | null;
  onChange: (verdict: Verdict | null) => void;
  /** Called once the review is stored, e.g. to refresh figures that use it. */
  onSaved?: (verdict: Verdict | null) => void;
  compact?: boolean;
}) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function choose(verdict: Verdict) {
    const next = value === verdict ? null : verdict;
    const previous = value;
    setSaving(true);
    setError("");
    onChange(next); // show the choice straight away; undo if saving fails
    try {
      await saveReview(deviceId, anomalyId, next);
      onSaved?.(next);
    } catch (e) {
      onChange(previous);
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <span className={`review-buttons ${compact ? "review-compact" : ""}`}>
      <span
        className="segmented"
        role="group"
        aria-label="Operator review: what the item really was"
      >
        {choices.map(({ verdict, label }) => (
          <button
            key={verdict}
            type="button"
            className={`review-${verdict}`}
            aria-pressed={value === verdict}
            disabled={saving}
            title={
              value === verdict
                ? "Select again to clear the review"
                : `Mark this item as ${verdict === "good" ? "good" : "a real defect"}`
            }
            onClick={() => void choose(verdict)}
          >
            {label}
          </button>
        ))}
      </span>
      {error && (
        <span className="error-text review-error" role="alert">
          {error}
        </span>
      )}
    </span>
  );
}
