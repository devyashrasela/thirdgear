import { useEffect, useRef, useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Panel } from '../../components/Panel.jsx'

export const SECONDS_PER_QUESTION = 30
const NOT_ANSWERED = -1

const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`

export function TimedTest({ questions, busy, onSubmit, onCancel }) {
  const [deadline] = useState(() => Date.now() + questions.length * SECONDS_PER_QUESTION * 1000)
  const [left, setLeft] = useState(questions.length * SECONDS_PER_QUESTION)
  const [answers, setAnswers] = useState({})
  const sent = useRef(false)
  const submit = () => onSubmit(questions.map((_, i) => answers[i] ?? NOT_ANSWERED))

  useEffect(() => {
    const timer = setInterval(() => setLeft(Math.max(0, Math.ceil((deadline - Date.now()) / 1000))), 500)
    return () => clearInterval(timer)
  }, [deadline])

  // When time runs out, whatever is ticked is marked; the rest counts as wrong.
  useEffect(() => {
    if (left === 0 && !sent.current) {
      sent.current = true
      submit()
    }
  })

  return (
    <Panel title="Road signs test" description={`${questions.length} questions`} actions={<strong role="timer">{clock(left)} left</strong>}>
      <form
        className="stack-form"
        onSubmit={(e) => {
          e.preventDefault()
          sent.current = true
          submit()
        }}
      >
        {questions.map((q, i) => (
          <fieldset className="question" key={q.text} disabled={left === 0}>
            <legend>{i + 1}. {q.text}</legend>
            {q.options.map((option, n) => (
              <label className="checkbox-field" key={option}>
                <input type="radio" required name={`q${i}`} checked={answers[i] === n} onChange={() => setAnswers({ ...answers, [i]: n })} />
                <span>{option}</span>
              </label>
            ))}
          </fieldset>
        ))}
        <div className="dashboard-actions">
          <Button type="submit" variant="primary" disabled={busy}>Submit test</Button>
          <Button variant="secondary" onClick={onCancel}>Cancel test</Button>
        </div>
      </form>
    </Panel>
  )
}
