import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import MetricCard from "./MetricCard";
import ScoreScatterChart from "./ScoreScatterChart";
import { Icon } from "./Icon";
import {
  percent,
  type DeviceAnalysis,
  type ProblemImage,
  type ScorePoint,
} from "../types/anomaly";

type Confusion = DeviceAnalysis["confusion"];

// The four counts at a trial threshold, from the labelled points.
export function confusionAt(
  points: ScorePoint[],
  threshold: number,
): Confusion {
  const result = { caught: 0, missed: 0, false_alarms: 0, correct_passes: 0 };
  for (const p of points) {
    if (p.label === "unlabelled") continue;
    const flagged = p.score >= threshold;
    if (p.label === "good") {
      if (flagged) result.false_alarms += 1;
      else result.correct_passes += 1;
    } else if (flagged) result.caught += 1;
    else result.missed += 1;
  }
  return result;
}

// A trial threshold kept inside [0, max] and to two decimals, so repeated
// +/- steps never drift (0.1 + 0.2 style float error).
export function clampThreshold(value: number, max: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.round(Math.min(Math.max(value, 0), max) * 100) / 100;
}

// Figures shown on the four accuracy tiles.
export function accuracy(c: Confusion) {
  const defective = c.caught + c.missed;
  const good = c.false_alarms + c.correct_passes;
  const flagged = c.caught + c.false_alarms;
  const correct = c.caught + c.correct_passes;
  return {
    defective,
    good,
    flagged,
    correct,
    total: defective + good,
    identified: percent(correct, defective + good),
    falseAlarms: percent(c.false_alarms, good),
    precision: percent(c.caught, flagged),
  };
}

// One decimal, rounded down, so a 99.96% result never reads as a perfect 100%.
export const pct = (value: number | null) => {
  if (value === null) return "—";
  if (value === 100 || value === 0) return `${value}%`;
  return `${(Math.floor(value * 10) / 10).toFixed(1)}%`;
};

const issueMeta: Record<
  ProblemImage["issue"],
  { tone: string; label: (p: ProblemImage) => string }
> = {
  false_alarm: {
    tone: "critical",
    label: (p) =>
      p.misjudged === p.inspections
        ? "False alarm every time"
        : `False alarm ${p.misjudged} of ${p.inspections}`,
  },
  missed: {
    tone: "critical",
    label: (p) =>
      p.misjudged === p.inspections
        ? "Missed every time"
        : `Missed ${p.misjudged} of ${p.inspections}`,
  },
  near_threshold: {
    tone: "warning",
    label: (p) => `Just ${p.good ? "below" : "above"} threshold`,
  },
};

export default function DeviceAnalysisPanel({
  analysis,
  loading,
  error,
  selectedImage,
  onSelectImage,
  onSelectPointImage,
}: {
  analysis: DeviceAnalysis | null;
  loading: boolean;
  error: string;
  selectedImage: string;
  onSelectImage: (image: ProblemImage) => void;
  onSelectPointImage: (image: string) => void;
}) {
  const labelled = Boolean(analysis && analysis.labelled > 0);
  const threshold = analysis?.threshold ?? 0.75;
  // A threshold to try out; it is never saved from here.
  const [trial, setTrial] = useState(threshold);
  useEffect(() => setTrial(threshold), [threshold, analysis?.device_id]);
  const trying = Math.abs(trial - threshold) > 1e-9;
  const now = analysis ? accuracy(analysis.confusion) : null;
  const shown = analysis
    ? trying
      ? accuracy(confusionAt(analysis.points, trial))
      : now
    : null;
  const view =
    analysis && trying
      ? confusionAt(analysis.points, trial)
      : analysis?.confusion;
  const maxScore = analysis
    ? analysis.points.reduce((max, p) => Math.max(max, p.score), 1)
    : 1;
  const was = (text: string) => (trying ? ` · now ${text}` : "");
  const maxThreshold = Math.ceil(maxScore * 100) / 100;
  // What's typed in the number box; applied once it's a valid number.
  const [typed, setTyped] = useState(trial.toFixed(2));
  useEffect(() => setTyped(trial.toFixed(2)), [trial]);
  const step = (delta: number) =>
    setTrial((t) => clampThreshold(t + delta, maxThreshold));

  return (
    <section className="panel analysis-panel" aria-busy={loading}>
      <div className="section-heading">
        <div>
          <div className="section-title">
            <Icon name="pulse" />
            <h2>Model analysis</h2>
          </div>
          <p>
            {analysis
              ? `${analysis.total.toLocaleString()} results judged at the NG threshold of ${analysis.threshold.toFixed(2)}${analysis.reviewed ? ` · ${analysis.reviewed.toLocaleString()} reviewed by an operator` : ""}`
              : loading
                ? "Analysing results…"
                : "Analysis unavailable"}
            {analysis?.truncated && " (newest results only)"}
          </p>
        </div>
      </div>
      {error && <p className="error-text analysis-error">{error}</p>}
      {analysis && analysis.total === 0 && (
        <p className="analysis-empty">No results to analyse in this range.</p>
      )}
      {analysis && analysis.total > 0 && (
        <div className="analysis-body">
          {labelled && view && shown && now ? (
            <>
              <div className="threshold-preview">
                <label htmlFor="trial-threshold">Try a threshold</label>
                <div className="threshold-control">
                  <button
                    type="button"
                    className="threshold-step"
                    aria-label="Lower the trial threshold by 0.01"
                    disabled={trial <= 0}
                    onClick={() => step(-0.01)}
                  >
                    −
                  </button>
                  <input
                    id="trial-threshold"
                    type="range"
                    min={0}
                    max={maxThreshold}
                    step={0.01}
                    value={trial}
                    onChange={(event) =>
                      setTrial(
                        clampThreshold(
                          Number(event.target.value),
                          maxThreshold,
                        ),
                      )
                    }
                  />
                  <button
                    type="button"
                    className="threshold-step"
                    aria-label="Raise the trial threshold by 0.01"
                    disabled={trial >= maxThreshold}
                    onClick={() => step(0.01)}
                  >
                    +
                  </button>
                  <input
                    className="threshold-number"
                    type="number"
                    inputMode="decimal"
                    min={0}
                    max={maxThreshold}
                    step={0.01}
                    aria-label="Trial threshold value"
                    value={typed}
                    onChange={(event) => {
                      setTyped(event.target.value);
                      const value = Number(event.target.value);
                      if (
                        event.target.value !== "" &&
                        Number.isFinite(value) &&
                        value >= 0 &&
                        value <= maxThreshold
                      )
                        setTrial(clampThreshold(value, maxThreshold));
                    }}
                    onBlur={() => setTyped(trial.toFixed(2))}
                  />
                </div>
                {trying ? (
                  <>
                    <span className="threshold-current">
                      Preview only · current {threshold.toFixed(2)}
                    </span>
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => setTrial(threshold)}
                    >
                      Reset
                    </button>
                    <Link className="text-button" to="/settings/trend">
                      Change in Trend settings
                    </Link>
                  </>
                ) : (
                  <span className="threshold-current">
                    Current NG threshold. Drag to preview another.
                  </span>
                )}
                {trying && analysis.points_truncated && (
                  <span className="threshold-current">
                    Preview uses the newest{" "}
                    {analysis.points.length.toLocaleString()} results.
                  </span>
                )}
              </div>
              <div
                className={`metrics analysis-metrics ${trying ? "analysis-trying" : ""}`}
              >
                <MetricCard
                  label="Identified correctly"
                  value={pct(shown.identified)}
                  note={`${shown.correct.toLocaleString()} of ${shown.total.toLocaleString()} items judged right${was(pct(now.identified))}`}
                />
                <MetricCard
                  label="False alarms"
                  value={
                    <span className={view.false_alarms ? "analysis-warn" : ""}>
                      {pct(shown.falseAlarms)}
                    </span>
                  }
                  note={`${view.false_alarms.toLocaleString()} of ${shown.good.toLocaleString()} good items flagged NG${was(pct(now.falseAlarms))}`}
                />
                <MetricCard
                  label="Missed defects"
                  value={
                    <span className={view.missed ? "analysis-bad" : ""}>
                      {view.missed.toLocaleString()}
                    </span>
                  }
                  note={`of ${shown.defective.toLocaleString()} defective items scored under ${trial.toFixed(2)}${was(analysis.confusion.missed.toLocaleString())}`}
                />
                <MetricCard
                  label="NG flags that were right"
                  value={pct(shown.precision)}
                  note={`${view.caught.toLocaleString()} of ${shown.flagged.toLocaleString()} items flagged NG were defective${was(pct(now.precision))}`}
                />
              </div>
            </>
          ) : (
            <p className="analysis-note">
              Accuracy needs to know which items were really good or defective.
              These product IDs don't carry that label, so only the score spread
              is shown.
            </p>
          )}
          {labelled && analysis.labelled < analysis.total && (
            <p className="analysis-note">
              Accuracy covers the {analysis.labelled.toLocaleString()} results
              with a known answer, from an operator review or the product ID.
            </p>
          )}
          <div className="analysis-grid">
            <div className="analysis-card">
              <h3>Score of every inspection</h3>
              <ScoreScatterChart
                points={analysis.points}
                threshold={analysis.threshold}
                trialThreshold={trying ? trial : undefined}
                selectedImage={selectedImage}
                onSelectImage={onSelectPointImage}
              />
              {analysis.points_truncated && (
                <p className="problem-hint">
                  Showing the newest {analysis.points.length.toLocaleString()}{" "}
                  results.
                </p>
              )}
            </div>
            {labelled && (
              <div className="analysis-card">
                <h3>Problem images</h3>
                {analysis.problem_images.length ? (
                  <ul className="problem-list">
                    {analysis.problem_images.map((p) => {
                      const meta = issueMeta[p.issue];
                      return (
                        <li key={p.image}>
                          <button
                            type="button"
                            aria-pressed={selectedImage === p.image}
                            onClick={() => onSelectImage(p)}
                          >
                            <span className="problem-name">{p.name}</span>
                            <span className="problem-meta">
                              {p.good ? "Good item" : "Defective item"} · median{" "}
                              {p.median_score.toFixed(3)} ·{" "}
                              {p.inspections.toLocaleString()} inspections
                            </span>
                            <span className={`status-badge ${meta.tone}`}>
                              {meta.label(p)}
                            </span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p className="analysis-empty">
                    Every image was judged correctly, and none are close to the
                    threshold.
                  </p>
                )}
                <p className="problem-hint">
                  Select an image to show only its results in the table.
                </p>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
