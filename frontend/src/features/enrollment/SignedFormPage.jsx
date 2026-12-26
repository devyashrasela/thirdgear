import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Printer } from 'lucide-react'
import { useParams } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { formatIstDateTime, formatPhone } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { SigningForm } from './SigningForm.jsx'
import './enrollment.css'

// The learner signs here; once signed, the learner and the office view and print it.
export default function SignedFormPage() {
  const { enrollmentId } = useParams()
  const { token, user } = useAuth()
  const queryClient = useQueryClient()
  const learner = user?.role === 'learner'
  const form = useQuery({
    queryKey: ['enrollment-form', enrollmentId],
    queryFn: () => apiRequest(`/enrollments/${enrollmentId}/form`, { token }),
    enabled: Boolean(token && enrollmentId),
  })
  const signing = useMutation({
    mutationFn: (values) =>
      apiRequest(`/enrollments/${enrollmentId}/acknowledge`, { method: 'POST', token, body: values }),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['me', 'enrollments'] })
      return queryClient.invalidateQueries({ queryKey: ['enrollment-form', enrollmentId] })
    },
  })

  const back = learner ? '/me/account' : '/app/learners'
  if (form.isPending) return <PageLoading />
  if (form.isError && !form.data) {
    return <Feedback title="Couldn’t load the form" description={form.error.message} action="Back" to={back} />
  }

  const data = form.data
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Enrolment form</h1>
          <p>{data.name} · {formatPhone(data.phone)} · {data.course}</p>
        </div>
        <div className="dashboard-actions">
          <Button to={learner ? back : `/app/learners/${data.learner_id}`}>Back</Button>
          {data.signed_at && (
            <Button variant="primary" onClick={() => window.print()}>
              <Printer size={16} aria-hidden="true" /> Print
            </Button>
          )}
        </div>
      </div>

      {data.signed_at ? (
        <Panel title="Signed agreement" description={`Signed ${formatIstDateTime(data.signed_at)}${data.via === 'link' ? ' through a signing link' : ''}`}>
          <div className="signed-copy">
            <p className="signing-terms">{data.terms ?? 'This form was acknowledged before the school began saving a copy of its wording.'}</p>
            {data.signature && <img className="signature-image" src={data.signature} alt={`Signature of ${data.signed_name}`} />}
            {data.signed_name && <p><strong>{data.signed_name}</strong></p>}
          </div>
        </Panel>
      ) : learner ? (
        <Panel title="Read and sign" className="signing-panel">
          <SigningForm key={data.version} form={data} busy={signing.isPending} error={signing.error?.message} onSign={signing.mutate} />
        </Panel>
      ) : (
        <Feedback title="Not signed yet">Send the learner a signing link from their profile.</Feedback>
      )}
    </>
  )
}
