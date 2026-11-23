import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { useDevices } from "../hooks/useDevices";
import { getDeviceImages, IMAGE_PAGE_SIZE } from "../services/anomalyApi";
import { getTrendConfig } from "../services/configApi";
import { errorMessage } from "../services/apiClient";
import { type InspectionImage } from "../types/anomaly";
import type { TrendConfig } from "../types/config";
import DeviceSelector from "../components/DeviceSelector";
import RecentAnomalies from "../components/RecentAnomalies";
import { Icon } from "../components/Icon";

export default function DeviceImagesPage() {
  const { deviceId = "" } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const sortOrder = searchParams.get("sort") === "asc" ? "asc" : "desc";
  const requestedPage = Number(searchParams.get("page") ?? "1");
  const pageNumber =
    Number.isSafeInteger(requestedPage) &&
    requestedPage >= 1 &&
    requestedPage <= 1000000000
      ? requestedPage
      : 1;
  const [revision, setRevision] = useState(0);
  const {
    devices,
    setSelected,
    loading: devicesLoading,
    error: devicesError,
    reload,
  } = useDevices();
  const [items, setItems] = useState<InspectionImage[]>([]);
  const [config, setConfig] = useState<TrendConfig | null>(null);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const pagination = useRef<HTMLDivElement>(null);
  const paginationTop = useRef<number | null>(null);

  function goToPage(page: number) {
    if (page === pageNumber) return;
    paginationTop.current =
      pagination.current?.getBoundingClientRect().top ?? null;
    setSearchParams({ page: String(page), sort: sortOrder });
  }

  useLayoutEffect(() => {
    if (loading || paginationTop.current === null || !pagination.current)
      return;
    // Keep the controls under the pointer even when the last page has fewer rows.
    const delta =
      pagination.current.getBoundingClientRect().top - paginationTop.current;
    window.scrollBy(0, delta);
    paginationTop.current = null;
  }, [items, loading]);

  const load = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError("");
    try {
      const page = await getDeviceImages(
        deviceId,
        pageNumber,
        controller.signal,
        sortOrder,
      );
      if (controller.signal.aborted) return;
      setItems(page.items);
      setTotal(page.total);
      setTotalPages(page.total_pages);
    } catch (e) {
      if (!controller.signal.aborted) setError(errorMessage(e));
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [deviceId, pageNumber, sortOrder]);

  useEffect(() => {
    setItems([]);
    setConfig(null);
    paginationTop.current = null;
    if (!deviceId) return;
    const controller = new AbortController();
    getTrendConfig(deviceId, controller.signal)
      .then(setConfig)
      .catch(() => {});
    return () => controller.abort();
  }, [deviceId, revision]);

  useEffect(() => {
    void load();
    return () => request.current?.abort();
  }, [load, revision]);
  useEffect(() => {
    if (devices.some((device) => device.device_id === deviceId))
      setSelected(deviceId);
  }, [devices, deviceId, setSelected]);
  const name =
    devices.find((device) => device.device_id === deviceId)?.name ?? deviceId;

  return (
    <>
      <Link className="gallery-back-link" to="/">
        <Icon name="chevron" size={16} />
        Back to dashboard
      </Link>
      <div className="page-heading">
        <div>
          <h1>
            All device images<span className="heading-dot">.</span>
          </h1>
        </div>
      </div>
      <div className="filter-bar">
        <DeviceSelector
          devices={devices}
          value={deviceId}
          onChange={(id) =>
            navigate(
              `/devices/${encodeURIComponent(id)}/images?sort=${sortOrder}`,
            )
          }
          loading={devicesLoading}
        />
        <button
          type="button"
          className="button button-secondary"
          disabled={loading}
          onClick={() => {
            reload();
            setSearchParams({ page: "1", sort: sortOrder });
            setRevision((value) => value + 1);
          }}
        >
          <Icon name="refresh" size={16} />
          Refresh images
        </button>
      </div>
      {devicesError && (
        <div className="notice error-notice" role="alert">
          {devicesError} <button onClick={reload}>Retry devices</button>
        </div>
      )}
      {error && (
        <div className="notice error-notice" role="alert">
          {error} <button onClick={() => void load()}>Try again</button>
        </div>
      )}
      <section className="panel archive-panel" aria-busy={loading}>
        <div className="section-heading">
          <div>
            <div className="section-title">
              <Icon name="image" />
              <h2>{name}</h2>
              <span className="count-badge">
                {total.toLocaleString()} images
              </span>
            </div>
            <p>
              Recorded scores and capture times. Select an image to open its
              full preview.
            </p>
          </div>
          <label className="control-label">
            <select
              aria-label="Sort by capture time"
              value={sortOrder}
              onChange={(event) =>
                setSearchParams({ page: "1", sort: event.target.value })
              }
            >
              <option value="desc">Newest first</option>
              <option value="asc">Oldest first</option>
            </select>
          </label>
        </div>
        <RecentAnomalies
          key={deviceId}
          events={items}
          config={config}
          loading={loading}
          error=""
          limit={null}
          emptyTitle={
            error
              ? "Images could not be loaded"
              : "No images saved for this device"
          }
          emptyDescription={
            error
              ? "Retry the request to load the image archive."
              : "Uploaded inspection images will appear here. Use Refresh images to check for new uploads."
          }
        />
        <div className="archive-pagination" ref={pagination}>
          <span aria-live="polite">
            {loading
              ? `Loading page ${pageNumber}…`
              : items.length
                ? `Images ${((pageNumber - 1) * IMAGE_PAGE_SIZE + 1).toLocaleString()}–${((pageNumber - 1) * IMAGE_PAGE_SIZE + items.length).toLocaleString()} of ${total.toLocaleString()}`
                : `${total.toLocaleString()} images`}
          </span>
          <nav className="archive-page-controls" aria-label="Image pages">
            <button
              type="button"
              className="button button-secondary"
              disabled={loading || pageNumber <= 1}
              onClick={() => goToPage(pageNumber - 1)}
            >
              Previous
            </button>
            {Array.from(
              new Set(
                [
                  1,
                  ...Array.from({ length: 5 }, (_, i) => pageNumber + i - 2),
                  totalPages,
                ].filter(
                  (page) => page >= 1 && page <= Math.max(1, totalPages),
                ),
              ),
            )
              .sort((a, b) => a - b)
              .map((page, index, pages) => (
                <span className="page-number-group" key={page}>
                  {index > 0 && page - pages[index - 1] > 1 && (
                    <span className="page-ellipsis">…</span>
                  )}
                  <button
                    type="button"
                    className={`button ${page === pageNumber ? "button-primary" : "button-secondary"} page-number`}
                    aria-label={`Page ${page}`}
                    aria-current={page === pageNumber ? "page" : undefined}
                    disabled={loading}
                    onClick={() => goToPage(page)}
                  >
                    {page}
                  </button>
                </span>
              ))}
            <button
              type="button"
              className="button button-secondary"
              disabled={loading || pageNumber >= totalPages}
              onClick={() => goToPage(pageNumber + 1)}
            >
              Next
            </button>
          </nav>
        </div>
      </section>
    </>
  );
}
