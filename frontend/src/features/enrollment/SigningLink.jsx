import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import './enrollment.css'

// The office's way to get a learner's signature without the learner having a sign-in.
export function SigningLink({ enrollment }) {
  const { token } = useAuth()
  const [copied, setCopied] = useState('')
  const link = useMutation({
    mutationFn: () => apiRequest(`/enrollments/${enrollment.id}/signing-link`, { method: 'POST', token }),
    onSuccess: () => setCopied(''),
  })

  if (!link.data) {
    return (
      <div className="signing-link">
        <Button onClick={() => link.mutate()} disabled={link.isPending}>
          {link.isPending ? 'Creating…' : 'Get signing link'}
        </Button>
        {link.isError && <p className="form-error" role="alert">{link.error.message}</p>}
      </div>
    )
  }

  const url = `${window.location.origin}/sign#${link.data.token}`
  const message = `Please sign your ${enrollment.course} enrolment form: ${url}`

  async function copy() {
    try {
      await navigator.clipboard.writeText(url)
      setCopied('Link copied.')
    } catch {
      // Clipboard access can be refused; the link is on screen to copy by hand.
      setCopied('Couldn’t copy. Select the link and copy it.')
    }
  }

  return (
    <div className="signing-link">
      <input readOnly value={url} aria-label="Signing link" onFocus={(e) => e.target.select()} />
      <div className="signing-actions">
        <Button onClick={copy}>Copy link</Button>
        <a className="button button-secondary" href={`https://wa.me/${link.data.phone.replace(/\D/g, '')}?text=${encodeURIComponent(message)}`} target="_blank" rel="noreferrer">
          Send on WhatsApp
        </a>
        <a className="button button-secondary" href={url} target="_blank" rel="noreferrer">
          Open here
        </a>
      </div>
      <small role="status">{copied || `Works until ${formatIstDateTime(link.data.expires_at)}. Anyone with the link can sign.`}</small>
    </div>
  )
}
