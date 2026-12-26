import { Children, useRef, useState } from 'react'
import { Check, ChevronDown, Search } from 'lucide-react'
import { FieldPopover } from './FieldPopover.jsx'

function optionText(children) {
  return Children.toArray(children).join('')
}

export function SearchSelect({ label, hideLabel, value, onChange, required, placeholder = 'Select an option', children }) {
  const searchInput = useRef(null)
  const [query, setQuery] = useState('')
  const [activeIndex, setActiveIndex] = useState(-1)
  const options = Children.toArray(children).map(({ props }) => ({
    value: String(props.value ?? optionText(props.children)),
    label: optionText(props.children),
  }))
  const selected = options.find((option) => option.value === String(value) && option.value !== '')
  const search = query.trim().toLowerCase()
  const filtered = options.filter((option) => (!required || option.value !== '') && option.label.toLowerCase().includes(search))

  return (
    <FieldPopover
      label={label}
      hideLabel={hideLabel}
      valueLabel={selected?.label ?? placeholder}
      icon={ChevronDown}
      required={required}
      invalidMessage={!selected ? 'Select an option.' : ''}
      onOpen={() => { setQuery(''); setActiveIndex(-1) }}
      initialFocus={searchInput}
    >
      {({ id, close }) => {
        function choose(option) {
          onChange(option.value)
          close()
        }

        return <>
          <div className="picker-search">
            <Search size={16} aria-hidden="true" />
            <input
              ref={searchInput}
              placeholder="Search options…"
              aria-label={`Search ${label.toLowerCase()}`}
              role="combobox"
              aria-autocomplete="list"
              aria-expanded="true"
              aria-controls={`${id}-options`}
              aria-activedescendant={filtered[activeIndex] ? `${id}-option-${activeIndex}` : undefined}
              value={query}
              onChange={(event) => { setQuery(event.target.value); setActiveIndex(-1) }}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  const option = filtered[activeIndex === -1 ? 0 : activeIndex]
                  if (option) choose(option)
                }
                if (['ArrowDown', 'ArrowUp'].includes(event.key) && filtered.length) {
                  event.preventDefault()
                  const step = event.key === 'ArrowDown' ? 1 : -1
                  const next = activeIndex === -1
                    ? (step === 1 ? 0 : filtered.length - 1)
                    : (activeIndex + step + filtered.length) % filtered.length
                  setActiveIndex(next)
                  document.getElementById(`${id}-option-${next}`)?.scrollIntoView({ block: 'nearest' })
                }
              }}
            />
          </div>
          <ul className="picker-options" id={`${id}-options`} role="listbox" aria-label={label}>
            {filtered.map((option, index) => (
              <li key={option.value} id={`${id}-option-${index}`} role="option" aria-selected={option.value === String(value)}
                data-active={index === activeIndex} onMouseDown={(event) => event.preventDefault()} onClick={() => choose(option)}>
                {option.label}{option.value === String(value) && <Check size={16} aria-hidden="true" />}
              </li>
            ))}
          </ul>
          {!filtered.length && <p className="picker-empty" role="status">No matching options</p>}
        </>
      }}
    </FieldPopover>
  )
}
