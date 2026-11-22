import { useEffect, useState, type FormEvent } from "react";
import { useDevices } from "../hooks/useDevices";
import {
  getTrendConfig,
  updateTrendConfig,
  applyTrendConfigToAll,
} from "../services/configApi";
import { errorMessage } from "../services/apiClient";
import type { TrendConfig, TrendConfigInput } from "../types/config";
import DeviceSelector from "../components/DeviceSelector";
import { Icon } from "../components/Icon";
type NumericField = Exclude<keyof TrendConfigInput, "enabled">;
const fields: {
  key: NumericField;
  label: string;
  help: string;
  step: string;
  max?: number;
}[] = [
  {
    key: "ma_window",
    label: "Moving-average window",
    help: "Number of recent scores used to smooth the trend.",
    step: "1",
    max: 1000,
  },
  {
    key: "roc_window",
    label: "Rate-of-change window",
    help: "Sample lag used to measure the moving-average slope.",
    step: "1",
    max: 1000,
  },
  {
    key: "warning_threshold",
    label: "Warning threshold",
    help: "Moving average at or above this score triggers a warning.",
    step: "any",
  },
  {
    key: "critical_threshold",
    label: "Critical threshold",
    help: "Must be strictly higher than the warning threshold.",
    step: "any",
  },
  {
    key: "degrading_roc_threshold",
    label: "Degrading ROC threshold",
    help: "ROC above this value signals degradation below warning level.",
    step: "any",
  },
];
type Draft = Record<NumericField, string> & { enabled: boolean };
const toDraft = (config: TrendConfig): Draft => ({
  ma_window: String(config.ma_window),
  roc_window: String(config.roc_window),
  warning_threshold: String(config.warning_threshold),
  critical_threshold: String(config.critical_threshold),
  degrading_roc_threshold: String(config.degrading_roc_threshold),
  enabled: config.enabled,
});
export default function TrendSettingsPage() {
  const {
    devices,
    selected,
    loading: devicesLoading,
    error: devicesError,
    reload,
  } = useDevices();
  const [scope, setScope] = useState(selected || "");
  const [applyTo, setApplyTo] = useState<"device" | "all">("device");
  const targetScope = applyTo === "all" ? "default" : scope;
  useEffect(() => {
    if (!scope && devices.length) setScope(selected || devices[0].device_id);
  }, [devices, selected, scope]);
  const [config, setConfig] = useState<TrendConfig | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    setSuccess("");
    setConfig(null);
    setDraft(null);
    if (!targetScope) {
      setLoading(false);
      return () => controller.abort();
    }
    getTrendConfig(targetScope, controller.signal)
      .then((value) => {
        setConfig(value);
        setDraft(toDraft(value));
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorMessage(e));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [targetScope, applyTo, revision]);
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft) return;
    setError("");
    setSuccess("");
    const value: TrendConfigInput = {
      ma_window: Number(draft.ma_window),
      roc_window: Number(draft.roc_window),
      warning_threshold: Number(draft.warning_threshold),
      critical_threshold: Number(draft.critical_threshold),
      degrading_roc_threshold: Number(draft.degrading_roc_threshold),
      enabled: draft.enabled,
    };
    if (
      fields.some(
        (f) =>
          !draft[f.key].trim() ||
          !Number.isFinite(value[f.key]) ||
          value[f.key] < 0,
      )
    ) {
      setError("Enter a finite, nonnegative number in every field.");
      return;
    }
    if (
      ![value.ma_window, value.roc_window].every(
        (v) => Number.isInteger(v) && v >= 1 && v <= 1000,
      )
    ) {
      setError("Windows must be whole numbers between 1 and 1000.");
      return;
    }
    if (value.critical_threshold <= value.warning_threshold) {
      setError(
        "Critical threshold must be strictly greater than warning threshold.",
      );
      return;
    }
    setSaving(true);
    try {
      if (applyTo === "all") {
        const result = await applyTrendConfigToAll(value);
        setConfig(result.default_config);
        setDraft(toDraft(result.default_config));
        setSuccess(
          `Configuration applied to all ${result.applied_devices} registered devices and saved as the default for future devices.`,
        );
      } else {
        const saved = await updateTrendConfig(scope, value);
        setConfig(saved);
        setDraft(toDraft(saved));
        setSuccess(
          `Configuration saved for ${scope}. Other devices were not changed.`,
        );
      }
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  }
  const dirty =
    draft &&
    config &&
    JSON.stringify(draft) !== JSON.stringify(toDraft(config));
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>
            Trend settings<span className="heading-dot">.</span>
          </h1>
        </div>
      </div>
      <div className="filter-bar">
        <label className="control-label">
          Apply configuration to
          <select
            aria-label="Apply configuration to"
            value={applyTo}
            disabled={saving}
            onChange={(e) => setApplyTo(e.target.value as "device" | "all")}
          >
            <option value="device">Specific device</option>
            <option value="all">All devices</option>
          </select>
        </label>
        {applyTo === "device" && (
          <DeviceSelector
            devices={devices}
            value={scope}
            onChange={setScope}
            loading={devicesLoading || saving}
          />
        )}
        <p className="scope-explanation">
          {applyTo === "all"
            ? "Updates all registered devices, replaces their overrides, and sets defaults for future devices."
            : "Only the selected device will be updated."}
        </p>
      </div>
      {devicesError && (
        <div className="notice error-notice">
          {devicesError} <button onClick={reload}>Retry devices</button>
        </div>
      )}
      <div className="settings-layout">
        <section className="panel settings-panel">
          <div className="section-heading">
            <div>
              <div className="section-title">
                <Icon name="sliders" />
                <h2>Analysis parameters</h2>
              </div>
              <p>Windows are measured in samples, not seconds.</p>
            </div>
            {config && (
              <span className="version-tag">VERSION {config.version}</span>
            )}
          </div>
          {loading ? (
            <div className="settings-loading" role="status">
              Loading configuration…
            </div>
          ) : !draft ? (
            <div className="settings-loading">
              <p className="error-text" role="alert">
                {error ||
                  "No devices registered. Choose All devices to configure the default for future devices."}
              </p>
              {targetScope && (
                <button
                  className="button button-secondary"
                  onClick={() => setRevision((v) => v + 1)}
                >
                  Try again
                </button>
              )}
            </div>
          ) : (
            <form onSubmit={save}>
              {config?.device_id === "default" && applyTo === "device" && (
                <div className="inheritance-note">
                  Currently inheriting global defaults. Saving creates a
                  device-specific override.
                </div>
              )}
              <fieldset disabled={saving}>
                <div className="settings-fields">
                  {fields.map((field) => (
                    <label className="setting-field" key={field.key}>
                      <span>{field.label}</span>
                      <input
                        aria-label={field.label}
                        type="number"
                        required
                        min={field.step === "1" ? 1 : 0}
                        max={field.max}
                        step={field.step}
                        value={draft[field.key]}
                        onChange={(e) =>
                          setDraft({ ...draft, [field.key]: e.target.value })
                        }
                      />
                      <small>{field.help}</small>
                    </label>
                  ))}
                </div>
                <label className="toggle-setting">
                  <div>
                    <strong>Enable trend analysis</strong>
                    <p>
                      When disabled, metrics are still calculated and status
                      stays Normal.
                    </p>
                  </div>
                  <input
                    type="checkbox"
                    role="switch"
                    checked={draft.enabled}
                    onChange={(e) =>
                      setDraft({ ...draft, enabled: e.target.checked })
                    }
                  />
                </label>
              </fieldset>
              <div aria-live="polite">
                {error && (
                  <div className="notice error-notice" role="alert">
                    {error}
                  </div>
                )}
                {success && (
                  <div className="notice success-notice" role="status">
                    {success}
                  </div>
                )}
              </div>
              <div className="form-footer">
                <span>
                  {dirty
                    ? "Unsaved changes"
                    : config
                      ? `Last updated ${config.version === 0 ? "Built-in defaults" : new Date(config.updated_at).toLocaleString()}`
                      : ""}
                </span>
                <div>
                  <button
                    type="button"
                    className="button button-secondary"
                    disabled={saving || !dirty}
                    onClick={() => {
                      if (config) setDraft(toDraft(config));
                      setError("");
                      setSuccess("");
                    }}
                  >
                    Reset
                  </button>
                  <button
                    type="submit"
                    className="button button-primary"
                    disabled={saving}
                  >
                    {saving
                      ? "Saving…"
                      : applyTo === "all"
                        ? "Apply to all devices"
                        : "Save configuration"}
                  </button>
                </div>
              </div>
            </form>
          )}
        </section>
        <aside className="settings-guide">
          <p className="eyebrow">HOW IT WORKS</p>
          <h3>From score to status.</h3>
          <p>
            The moving average smooths individual scores. Rate of change
            describes how quickly that average is rising.
          </p>
          <div className="guide-step">
            <span className="guide-dot critical" />
            <div>
              <strong>Critical</strong>
              <p>Average reaches the critical threshold.</p>
            </div>
          </div>
          <div className="guide-step">
            <span className="guide-dot warning" />
            <div>
              <strong>Warning</strong>
              <p>Average reaches the warning threshold.</p>
            </div>
          </div>
          <div className="guide-step">
            <span className="guide-dot degrading" />
            <div>
              <strong>Degrading</strong>
              <p>ROC exceeds the degrading threshold.</p>
            </div>
          </div>
          <div className="guide-step">
            <span className="guide-dot normal" />
            <div>
              <strong>Normal</strong>
              <p>Measurements stay within configured limits.</p>
            </div>
          </div>
          <div className="guide-note">
            Historical charts recalculate using the current configuration. Raw
            measurements are always preserved.
          </div>
        </aside>
      </div>
    </>
  );
}
