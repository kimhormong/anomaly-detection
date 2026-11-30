import { forwardRef } from "react";

// First, last and two pages either side of the current one, ascending.
export function pageWindow(pageNumber: number, totalPages: number): number[] {
  const last = Math.max(1, totalPages);
  return Array.from(
    new Set(
      [
        1,
        ...Array.from({ length: 5 }, (_, i) => pageNumber + i - 2),
        totalPages,
      ].filter((page) => page >= 1 && page <= last),
    ),
  ).sort((a, b) => a - b);
}

const Pagination = forwardRef<
  HTMLDivElement,
  {
    pageNumber: number;
    totalPages: number;
    loading: boolean;
    summary: string;
    label: string;
    onPage: (page: number) => void;
  }
>(function Pagination(
  { pageNumber, totalPages, loading, summary, label, onPage },
  ref,
) {
  return (
    <div className="archive-pagination" ref={ref}>
      <span aria-live="polite">{summary}</span>
      <nav className="archive-page-controls" aria-label={label}>
        <button
          type="button"
          className="button button-secondary"
          disabled={loading || pageNumber <= 1}
          onClick={() => onPage(pageNumber - 1)}
        >
          Previous
        </button>
        {pageWindow(pageNumber, totalPages).map((page, index, pages) => (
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
              onClick={() => onPage(page)}
            >
              {page}
            </button>
          </span>
        ))}
        <button
          type="button"
          className="button button-secondary"
          disabled={loading || pageNumber >= totalPages}
          onClick={() => onPage(pageNumber + 1)}
        >
          Next
        </button>
      </nav>
    </div>
  );
});
export default Pagination;
