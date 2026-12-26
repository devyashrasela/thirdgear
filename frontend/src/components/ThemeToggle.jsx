import { Moon, Sun } from 'lucide-react'
import { useEffect, useState } from 'react'

const key = 'thirdgear-theme'

function storedTheme() {
  try {
    return localStorage.getItem(key) === 'light' ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

export function ThemeToggle() {
  const [theme, setTheme] = useState(storedTheme)

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'light' ? '#f7f7f8' : '#000000')
    try {
      localStorage.setItem(key, theme)
    } catch {
      // The theme still applies when storage is unavailable.
    }
  }, [theme])

  const light = theme === 'light'
  const Icon = light ? Moon : Sun

  return <button className="icon-button theme-toggle" type="button" aria-label={light ? 'Switch to dark theme' : 'Switch to light theme'} onClick={() => setTheme(light ? 'dark' : 'light')}>
    <Icon size={17} aria-hidden="true" />
  </button>
}
