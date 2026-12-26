import { useQuery } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { formatIstDate } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { CreditsTable, DebtorsTable } from './Balances.jsx'

export default function DebtorsPage() {
  const { token } = useAuth()
  const query = useQuery({
    queryKey: ['reports', 'debtors'],
    queryFn: () => apiRequest('/reports/debtors', { token }),
    enabled: Boolean(token),
  })

  if (query.isPending) return <PageLoading />
  if (query.isError) {
    return <Feedback title="Couldn’t load dues" description={query.error.message} action="Try again" onAction={() => query.refetch()} />
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Who still owes</h1>
          <p>Balances as of {formatIstDate(query.data.as_of)}. Open a learner to record a payment.</p>
        </div>
      </div>
      <Panel title="Dues to collect" description="Largest balance first">
        <DebtorsTable debtors={query.data.debtors} />
      </Panel>
      <Panel title="Learner credit" description="Money held for learners">
        <CreditsTable credits={query.data.learner_credits} />
      </Panel>
    </>
  )
}
