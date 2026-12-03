import React from 'react';

function getPageNumbers(current: number, total: number): (number | 'ellipsis')[] {
  if (total <= 7) {
    return Array.from({ length: total }, (_, i) => i + 1);
  }
  if (current <= 4) {
    return [1, 2, 3, 4, 5, 'ellipsis', total];
  }
  if (current >= total - 3) {
    return [1, 'ellipsis', total - 4, total - 3, total - 2, total - 1, total];
  }
  return [1, 'ellipsis', current - 1, current, current + 1, 'ellipsis', total];
}

export interface SellerPaginationProps {
  currentPage: number;
  totalPages?: number;
  totalRecords?: number;
  totalCount?: number;
  pageSize?: number;
  onPageChange: (page: number) => void;
  recordLabel?: string;
  itemLabel?: string;
  isLoading?: boolean;
  displayedCount?: number;
}

export const SellerPagination: React.FC<SellerPaginationProps> = ({
  currentPage,
  totalPages: propTotalPages,
  totalRecords: propTotalRecords,
  totalCount,
  pageSize = 10,
  onPageChange,
  recordLabel = 'records',
  itemLabel,
  isLoading = false,
  displayedCount,
}) => {
  const totalRecords = propTotalRecords ?? totalCount ?? 0;
  const totalPages = propTotalPages ?? (pageSize > 0 ? Math.max(1, Math.ceil(totalRecords / pageSize)) : 1);
  const activeRecordLabel = itemLabel ?? recordLabel;

  if (totalRecords <= 0 && totalPages <= 1) {
    return null;
  }

  const startRecord =
    totalRecords === 0 || (displayedCount !== undefined && displayedCount === 0)
      ? 0
      : Math.min((currentPage - 1) * pageSize + 1, totalRecords);
  const endRecord =
    displayedCount !== undefined
      ? totalRecords === 0
        ? 0
        : Math.min((currentPage - 1) * pageSize + displayedCount, totalRecords)
      : Math.min(currentPage * pageSize, totalRecords);
  const pageNumbers = getPageNumbers(currentPage, Math.max(1, totalPages));

  return (
    <div className="seller-pagination" aria-label="Pagination Navigation">
      <div className="seller-pagination-info">
        <span>
          Showing <strong>{totalRecords === 0 ? 0 : `${startRecord}–${endRecord}`}</strong> of <strong>{totalRecords}</strong> {activeRecordLabel}
        </span>
      </div>

      <div className="seller-pagination-controls">
        <button
          type="button"
          className="seller-pagination-btn"
          onClick={() => onPageChange(Math.max(1, currentPage - 1))}
          disabled={currentPage <= 1 || isLoading}
          aria-label="Previous Page"
          title="Previous Page"
        >
          &larr; Prev
        </button>

        {pageNumbers.map((num, idx) => {
          if (num === 'ellipsis') {
            return (
              <span key={`ell-${idx}`} className="seller-pagination-ellipsis" aria-hidden="true">
                &hellip;
              </span>
            );
          }
          return (
            <button
              key={num}
              type="button"
              className={`seller-pagination-btn ${currentPage === num ? 'is-active' : ''}`}
              onClick={() => onPageChange(num)}
              disabled={isLoading}
              aria-label={`Page ${num}`}
              aria-current={currentPage === num ? 'page' : undefined}
            >
              {num}
            </button>
          );
        })}

        <button
          type="button"
          className="seller-pagination-btn"
          onClick={() => onPageChange(Math.min(totalPages, currentPage + 1))}
          disabled={currentPage >= totalPages || isLoading}
          aria-label="Next Page"
          title="Next Page"
        >
          Next &rarr;
        </button>
      </div>
    </div>
  );
};
