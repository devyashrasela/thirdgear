import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { SignaturePad } from './SignaturePad.jsx'
import './enrollment.css'

// The agreement, the typed name and the drawn signature. `form` comes from the server,
// which also writes the wording it stores.
export function SigningForm({ form, busy, error, onSign }) {
  const [name, setName] = useState('')
  const [signature, setSignature] = useState('')

  return (
    <form
      className="stack-form signing-form"
      onSubmit={(event) => {
        event.preventDefault()
        if (name.trim() && signature && !busy) onSign({ name: name.trim(), signature, version: form.version })
      }}
    >
      <p className="signing-terms">{form.terms}</p>
      <label className="field">
        <span>Your full name</span>
        <input required maxLength={250} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <div className="field">
        <span>Your signature</span>
        <SignaturePad onChange={setSignature} />
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      <Button type="submit" variant="primary" disabled={busy || !name.trim() || !signature}>
        {busy ? 'Signing…' : 'Sign form'}
      </Button>
    </form>
  )
}
