import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { formatIstDateTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { ACCEPTED, DOCUMENTS, downloadDocument, uploadDocument } from './upload.js'
import { Toast } from '../../components/Toast.jsx'

export function DocumentFiles({ base, title = 'ID, address proof and photo', documents = DOCUMENTS }) {
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [error, setError] = useState('')
  const files = useQuery({
    queryKey: ['files', base],
    queryFn: () => apiRequest(`${base}/files`, { token }),
    enabled: Boolean(token),
  })
  const upload = useMutation({
    mutationFn: ({ kind, file }) => uploadDocument(base, kind, file, token),
    onMutate: () => setError(''),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['files', base] }),
    onError: (err) => setError(err.message || 'Upload failed.'),
  })

  return (
    <Panel title={title} description="JPG, PNG or PDF. A new upload replaces the old file">
      {error && <p className="form-error" role="alert">{error}</p>}
      <Toast message={upload.isSuccess ? 'File uploaded.' : ''} onClose={upload.reset} />
      {files.isError ? (
        <Feedback title="Couldn’t load documents" action="Retry" onAction={() => files.refetch()}>{files.error.message}</Feedback>
      ) : (
        documents.map(({ id, label }) => {
          const saved = files.data?.items.find((item) => item.document === id)
          return (
            <div className="attention-row" key={id}>
              <div>
                <strong>{label}</strong>
                <p>{saved ? `Uploaded ${formatIstDateTime(saved.created_at)}` : files.isPending ? 'Loading…' : 'Not uploaded yet'}</p>
                <label className="field">
                  <span>{saved ? `Replace ${label}` : `Upload ${label}`}</span>
                  <input
                    type="file"
                    accept={ACCEPTED}
                    disabled={upload.isPending}
                    onChange={(e) => {
                      const file = e.target.files[0]
                      if (file) upload.mutate({ kind: id, file })
                      e.target.value = ''
                    }}
                  />
                </label>
              </div>
              {saved && (
                <Button variant="secondary" onClick={() => downloadDocument(base, saved, token).catch((err) => setError(err.message))}>
                  Download
                </Button>
              )}
            </div>
          )
        })
      )}
    </Panel>
  )
}
