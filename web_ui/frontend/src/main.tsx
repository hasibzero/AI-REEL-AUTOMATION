import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import './index.css'

/**
 * Show a crash instead of a black page.
 *
 * A throw during render or in a lazy route unmounts the whole tree, and what
 * the browser shows for that is an empty dark rectangle with the reason only
 * in the console. These handlers put the message on the page, which is the
 * difference between "the UI is broken" and knowing what broke.
 */
function Crash({ error }: { error: unknown }) {
  const message = error instanceof Error ? error.message : String(error)
  const stack = error instanceof Error && error.stack ? error.stack : ''
  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 p-8 font-mono text-sm">
      <h1 className="text-lg text-red-400 mb-2">The interface hit an error</h1>
      <p className="text-zinc-300 mb-4">{message}</p>
      {import.meta.env.DEV && stack ? (
        <pre className="text-xs text-zinc-500 whitespace-pre-wrap">{stack}</pre>
      ) : (
        <p className="text-xs text-zinc-500">
          Open the browser console for the stack trace.
        </p>
      )}
    </div>
  )
}

class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { error: Error | null }
> {
  state = { error: null as Error | null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error('Unhandled UI error', error, info.componentStack)
  }

  render() {
    if (this.state.error) return <Crash error={this.state.error} />
    return this.props.children
  }
}

window.addEventListener('error', (event) => {
  console.error('Uncaught error', event.error ?? event.message)
})
window.addEventListener('unhandledrejection', (event) => {
  console.error('Unhandled rejection', event.reason)
})

const root = document.getElementById('root')
if (!root) {
  document.body.innerHTML =
    '<div style="padding:2rem;font-family:monospace;color:#f87171">' +
    'index.html has no #root element, so the app has nowhere to mount.</div>'
} else {
  ReactDOM.createRoot(root).render(
    <React.StrictMode>
      <ErrorBoundary>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </ErrorBoundary>
    </React.StrictMode>,
  )
}
