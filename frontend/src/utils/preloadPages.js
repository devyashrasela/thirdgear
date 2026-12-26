// Downloads the code for the pages this person can open, once the browser is idle,
// so moving between them does not wait on the network.
export function preloadPages(routes, role) {
  if (navigator.connection?.saveData) return () => {}

  const run = () => {
    for (const { element, handle } of routes) {
      if (handle?.roles && !handle.roles.includes(role)) continue
      // Owner-only pages sit inside a wrapper element.
      const page = element?.type?.preload ? element : element?.props?.children
      // A failed download is not an error here: opening the page tries again.
      page?.type?.preload?.().catch(() => {})
    }
  }

  if (window.requestIdleCallback) {
    const id = window.requestIdleCallback(run, { timeout: 4000 })
    return () => window.cancelIdleCallback(id)
  }
  const id = window.setTimeout(run, 2000)
  return () => window.clearTimeout(id)
}
