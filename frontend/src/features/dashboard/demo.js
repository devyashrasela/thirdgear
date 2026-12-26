export const sampleLessons = [
  { id: 1, time: '09:00', learner: 'Aarav Mehta', lesson: 'First road lesson', instructor: 'Anika Rao', vehicle: 'Car 02', status: 'Confirmed' },
  { id: 2, time: '10:30', learner: 'Maya Iyer', lesson: 'Parking practice', instructor: 'Kabir Shah', vehicle: 'Car 07', status: 'Needs reassignment' },
  { id: 3, time: '11:15', learner: 'Rohan Desai', lesson: 'Trial lesson', instructor: 'Anika Rao', vehicle: 'Car 02', status: 'Confirmed' },
  { id: 4, time: '14:00', learner: 'Diya Patel', lesson: 'City driving', instructor: 'Neel Sethi', vehicle: 'Car 04', status: 'Confirmed' },
  { id: 5, time: '15:30', learner: 'Vihaan Joshi', lesson: 'Mock driving test', instructor: 'Neel Sethi', vehicle: 'Car 04', status: 'Confirmed' },
]

export function loadDemoSchedule() {
  return Promise.resolve(sampleLessons)
}


// The selected day is the same snapshot used by the metrics and lesson table.
export const weeklyVolume = [3, 6, sampleLessons.length, 7, 4, 6, 2]
