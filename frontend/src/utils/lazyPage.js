import { lazy } from 'react'

// A lazy page that can also be fetched ahead of the first visit.
export function lazyPage(load) {
  const Page = lazy(load)
  Page.preload = load
  return Page
}
