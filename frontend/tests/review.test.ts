import { createElement, useState } from "react";
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Verdict } from "../src/types/anomaly";

const mocks = vi.hoisted(() => ({ save: vi.fn() }));
vi.mock("../src/services/anomalyApi", () => ({ saveReview: mocks.save }));
vi.mock("../src/config/api", () => ({
  endpoints: { anomalies: "http://localhost:8000/api/v1/anomalies" },
}));

import ReviewButtons from "../src/components/ReviewButtons";

function Harness({ onSaved }: { onSaved: (v: Verdict | null) => void }) {
  const [value, setValue] = useState<Verdict | null>(null);
  return createElement(ReviewButtons, {
    deviceId: "mac_bottle",
    anomalyId: "a".repeat(32),
    value,
    onChange: setValue,
    onSaved,
  });
}

afterEach(() => {
  cleanup();
  mocks.save.mockReset();
});

describe("ReviewButtons", () => {
  it("saves a verdict, and clears it when pressed again", async () => {
    mocks.save.mockResolvedValue({});
    const onSaved = vi.fn();
    const view = render(createElement(Harness, { onSaved }));
    const defect = view.getByRole("button", { name: "Defect" });
    fireEvent.click(defect);
    expect(defect.getAttribute("aria-pressed")).toBe("true");
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith("defective"));
    expect(mocks.save).toHaveBeenCalledWith(
      "mac_bottle",
      "a".repeat(32),
      "defective",
    );
    fireEvent.click(defect);
    await waitFor(() => expect(onSaved).toHaveBeenLastCalledWith(null));
    expect(defect.getAttribute("aria-pressed")).toBe("false");
  });

  it("puts the previous choice back if saving fails", async () => {
    mocks.save.mockRejectedValue(new Error("Backend unavailable"));
    const onSaved = vi.fn();
    const view = render(createElement(Harness, { onSaved }));
    const good = view.getByRole("button", { name: "Good" });
    fireEvent.click(good);
    await waitFor(() =>
      expect(view.getByRole("alert").textContent).toBe("Backend unavailable"),
    );
    expect(good.getAttribute("aria-pressed")).toBe("false");
    expect(onSaved).not.toHaveBeenCalled();
  });
});
