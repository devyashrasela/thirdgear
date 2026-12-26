import { useMutation, useQuery } from '@tanstack/react-query'
import { useLocation } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { SigningForm } from './SigningForm.jsx'

// Opened from the link the school sends. No sign-in: the token after # is the key,
// and browsers never send that part of an address to a server.
export default function SignLinkPage() {
  const token = useLocation().hash.slice(1)
  const view = useQuery({
    queryKey: ['signing', token],
    queryFn: () => apiRequest('/signing/view', { method: 'POST', body: { token } }),
    enabled: Boolean(token),
  })
  const signing = useMutation({
    mutationFn: (values) => apiRequest('/signing/sign', { method: 'POST', body: { token, ...values } }),
    // Also after a failure: the form may have changed, or been signed elsewhere.
    onSettled: () => view.refetch(),
  })

  let content
  if (!token) {
    content = <Feedback title="This link is incomplete">Open the whole link the school sent you.</Feedback>
  } else if (view.isPending) {
    content = <PageLoading />
  } else if (view.isError && !view.data) {
    content = view.error.status === 410
      ? <Feedback title="This link no longer works">It has expired or is not valid. Ask the school for a new one.</Feedback>
      : <Feedback title="Couldn’t open the form" description={view.error.message} action="Try again" onAction={() => view.refetch()} />
  } else if (view.data.signed_at) {
    content = (
      <Feedback title="Form signed">
        Your {view.data.course} enrolment form was signed on {formatIstDateTime(view.data.signed_at)}. You can close this page.
      </Feedback>
    )
  } else {
    content = (
      <section className="entry-panel signing-panel">
        <h1>Enrolment form</h1>
        <p>{view.data.name} · {view.data.course}</p>
        <SigningForm
          key={view.data.version}
          form={view.data}
          busy={signing.isPending}
          error={signing.error?.message}
          onSign={signing.mutate}
        />
      </section>
    )
  }

  return <main className="entry signing-entry">{content}</main>
}
