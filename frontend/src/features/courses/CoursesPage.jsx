import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatInr } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'

export default function CoursesPage() {
  const { token, user } = useAuth()
  const queryClient = useQueryClient()
  const isOwner = user?.role === 'owner'
  const [name, setName] = useState('')
  const [feeRupees, setFeeRupees] = useState('7500')
  const [lessonMinutes, setLessonMinutes] = useState('45')
  const [lessons, setLessons] = useState('20')
  const [vehicleClass, setVehicleClass] = useState('car')
  const [description, setDescription] = useState('')
  const [formError, setFormError] = useState('')

  const coursesQuery = useQuery({
    queryKey: ['courses'],
    queryFn: () => apiRequest('/courses', { token }),
    enabled: Boolean(token),
  })

  const createMutation = useMutation({
    mutationFn: (payload) => apiRequest('/courses', { method: 'POST', token, body: payload }),
    onSuccess: () => {
      setName('')
      setDescription('')
      setFormError('')
      queryClient.invalidateQueries({ queryKey: ['courses'] })
    },
    onError: (err) => setFormError(err.message || 'Could not create course.'),
  })

  if (coursesQuery.isPending) return <PageLoading />
  if (coursesQuery.isError) {
    return <Feedback title="Couldn’t load courses" description={coursesQuery.error.message} action="Try again" onAction={() => coursesQuery.refetch()} />
  }

  const courses = coursesQuery.data?.items ?? []

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Courses</h1>
          <p>Driving school packages, lesson durations, and INR fees.</p>
        </div>
      </div>

      <div className="management-grid">
        {isOwner && (
          <Panel title="Add course" description="Price changes apply to new enrollments only">
            <form
              className="stack-form"
              onSubmit={(e) => {
                e.preventDefault()
                createMutation.mutate({
                  name: name.trim(),
                  fee_paise: Math.round(Number(feeRupees) * 100),
                  lesson_minutes: Number(lessonMinutes),
                  lessons: Number(lessons),
                  vehicle_class: vehicleClass,
                  description: description.trim(),
                })
              }}
            >
              {formError && <p className="form-error" role="alert">{formError}</p>}
              <label className="field">
                <span>Course name</span>
                <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="Highway Refresher" />
              </label>
              <label className="field">
                <span>Fee (INR)</span>
                <input required type="number" min="100" value={feeRupees} onChange={(e) => setFeeRupees(e.target.value)} />
              </label>
              <label className="field">
                <span>Minutes per lesson</span>
                <input required type="number" min="15" max="180" value={lessonMinutes} onChange={(e) => setLessonMinutes(e.target.value)} />
              </label>
              <label className="field">
                <span>Included lessons</span>
                <input required type="number" min="1" max="100" value={lessons} onChange={(e) => setLessons(e.target.value)} />
              </label>
              <label className="field">
                <span>Vehicle class</span>
                <select value={vehicleClass} onChange={(e) => setVehicleClass(e.target.value)}>
                  <option value="car">Car</option>
                  <option value="scooter">Scooter</option>
                </select>
              </label>
              <label className="field">
                <span>Description</span>
                <textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Included theory and practice" />
              </label>
              <Button type="submit" variant="primary" disabled={createMutation.isPending}>
                {createMutation.isPending ? 'Saving…' : 'Create course'}
              </Button>
            </form>
          </Panel>
        )}

        <Panel title="Course catalogue" description={`${courses.length} active packages`}>
          {courses.length === 0 ? (
            <Feedback title="No courses configured" />
          ) : (
            <table className="lesson-table">
              <thead>
                <tr>
                  <th scope="col">Course</th>
                  <th scope="col">Class</th>
                  <th scope="col">Lessons</th>
                  <th scope="col">Fee</th>
                </tr>
              </thead>
              <tbody>
                {courses.map((course) => (
                  <tr key={course.id}>
                    <td>
                      <strong>{course.name}</strong>
                      <small>{course.description}</small>
                    </td>
                    <td><StatusBadge tone="neutral">{course.vehicle_class}</StatusBadge></td>
                    <td>{course.lessons} × {course.lesson_minutes} min</td>
                    <td><strong>{formatInr(course.fee_paise)}</strong></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
      </div>
    </>
  )
}
