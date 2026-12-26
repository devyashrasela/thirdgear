import { useState } from 'react'

const PAGE_SIZE = 3

export function DashboardList({ items = [], renderItem, emptyMessage, emptyState, footer }) {
  const [page, setPage] = useState(0)
  const pageCount = Math.ceil(items.length / PAGE_SIZE)
  const currentPage = Math.min(page, Math.max(pageCount - 1, 0))
  const pageItems = items.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE)

  return (
    <div className="dashboard-list">
      <div className="dashboard-list__items">
        {items.length > 0 ? (
          pageItems.map(renderItem)
        ) : emptyState === undefined ? (
          <p className="dashboard-list__empty">{emptyMessage}</p>
        ) : (
          <div className="dashboard-list__empty-state">{emptyState}</div>
        )}
      </div>
      {(footer || pageCount > 1) && (
        <div className="dashboard-list__footer">
          {footer}
          {pageCount > 1 && (
            <nav className="dashboard-list__pagination" aria-label="List pagination">
              <button
                type="button"
                className="dashboard-list__page-button"
                disabled={currentPage === 0}
                onClick={() => setPage(currentPage - 1)}
              >
                Previous
              </button>
              <span aria-live="polite">Page {currentPage + 1} of {pageCount}</span>
              <button
                type="button"
                className="dashboard-list__page-button"
                disabled={currentPage === pageCount - 1}
                onClick={() => setPage(currentPage + 1)}
              >
                Next
              </button>
            </nav>
          )}
        </div>
      )}
    </div>
  )
}
