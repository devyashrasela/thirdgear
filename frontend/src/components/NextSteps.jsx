import { Check } from 'lucide-react'
import { Button } from './Button.jsx'
import { Panel } from './Panel.jsx'

// An ordered checklist. The first unfinished step is the one to do now.
export function NextSteps({ steps, title = 'Next steps' }) {
  const current = steps.find((step) => !step.done)
  if (!current) return null
  return (
    <Panel className="next-steps" title={title} description={`${steps.filter((step) => step.done).length} of ${steps.length} done`}>
      <ol>
        {steps.map((step) => (
          <li key={step.title} className={step.done ? 'is-done' : undefined} aria-current={step === current ? 'step' : undefined}>
            <span className="next-steps-mark" aria-hidden="true">{step.done && <Check size={14} />}</span>
            <div>
              <strong>{step.title}{step.done && <span className="skip-link"> (done)</span>}</strong>
              {!step.done && <p>{step.text}</p>}
            </div>
            {!step.done && step.to && (
              <Button to={step.to} variant={step === current ? 'primary' : 'secondary'}>{step.action}</Button>
            )}
          </li>
        ))}
      </ol>
    </Panel>
  )
}
