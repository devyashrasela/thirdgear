import { Component } from 'react'
import { Feedback } from './Feedback.jsx'

// Without this, one error while drawing a page unmounts the whole app and leaves a blank screen.
export class ErrorBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <Feedback title="This screen could not be shown" action="Reload" onAction={() => window.location.reload()}>
        Reload the page, or choose another screen from the menu.
      </Feedback>
    )
  }
}
