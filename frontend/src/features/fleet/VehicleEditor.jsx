import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Panel } from '../../components/Panel.jsx'
import { CalendarField } from '../../components/fields/CalendarField.jsx'

function VehicleForm({ car, onClose, run, busy }) {
  const [label, setLabel] = useState(car?.label ?? '')
  const [vehicleClass, setVehicleClass] = useState(car?.vehicle_class ?? 'car')
  // Only sent when picked here, so an old form cannot undo a breakdown or repair.
  const [status, setStatus] = useState(null)
  const [insurance, setInsurance] = useState('')
  const [service, setService] = useState('')
  const openIncident = Boolean(car?.open_incident_id)

  function save(e) {
    e.preventDefault()
    const details = { label: label.trim(), vehicle_class: vehicleClass }
    if (car) {
      // While a breakdown is open, status is changed by marking it repaired.
      const body = openIncident || !status ? details : { ...details, status }
      const offRoad = body.status && body.status !== 'available' && body.status !== car.status
      if ((offRoad || vehicleClass !== car.vehicle_class)
        && !window.confirm('Lessons booked in this vehicle will be flagged for reassignment. Continue?')) return
      run({
        path: `/vehicles/${car.id}`,
        method: 'PATCH',
        body,
        done: 'Vehicle saved.',
        then: () => setStatus(null),
      })
      return
    }
    run({
      path: '/vehicles',
      body: { ...details, insurance_due: insurance || null, service_due: service || null },
      done: `${details.label} added.`,
      then: () => {
        setLabel('')
        setInsurance('')
        setService('')
      },
    })
  }

  return (
    <Panel title={car ? `Edit ${car.label}` : 'Add vehicle'} actions={<Button onClick={onClose}>Close</Button>}>
      <form className="stack-form" onSubmit={save}>
        <label className="field">
          <span>Name or registration number</span>
          <input required maxLength={250} pattern=".*\S.*" value={label} onChange={(e) => setLabel(e.target.value)} />
        </label>
        <label className="field">
          <span>Type</span>
          <select value={vehicleClass} onChange={(e) => setVehicleClass(e.target.value)}>
            <option value="car">Car</option>
            <option value="scooter">Scooter</option>
          </select>
        </label>
        {car ? (
          <>
            <label className="field">
              <span>Status</span>
              <select value={status ?? car.status} disabled={openIncident} onChange={(e) => setStatus(e.target.value)}>
                <option value="available">Available</option>
                <option value="garage">In garage</option>
                <option value="inactive">Inactive</option>
              </select>
            </label>
            <p><small>{openIncident ? 'A breakdown is open. Use Mark repaired to change the status.' : 'Changing the type, or taking the vehicle out of service, flags its booked lessons for reassignment. For a breakdown, use Report breakdown to move them.'}</small></p>
          </>
        ) : (
          <>
            <CalendarField label="Insurance valid until (optional)" value={insurance} onChange={setInsurance} />
            <CalendarField label="Next service due (optional)" value={service} onChange={setService} />
          </>
        )}
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? 'Saving…' : car ? 'Save changes' : 'Add vehicle'}
        </Button>
      </form>
    </Panel>
  )
}

export function VehicleEditor({ car, run, busy }) {
  // null: closed, 'new': adding, otherwise the id of the vehicle being edited.
  const [open, setOpen] = useState(null)
  const editing = car && open === car.id

  return (
    <div className="column mb-4">
      <div className="dashboard-actions">
        <Button variant="primary" onClick={() => setOpen('new')}>Add vehicle</Button>
        {car && <Button onClick={() => setOpen(car.id)}>Edit {car.label}</Button>}
      </div>
      {open === 'new' && <VehicleForm key="new" run={run} busy={busy} onClose={() => setOpen(null)} />}
      {editing && <VehicleForm key={car.id} car={car} run={run} busy={busy} onClose={() => setOpen(null)} />}
    </div>
  )
}
