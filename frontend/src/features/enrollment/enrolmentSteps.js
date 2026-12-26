const DOCUMENTS = ['identity', 'address', 'photo']

// Where someone stands between joining a course and their first lesson.
function progress({ learner, enrollments, preferences }) {
  return {
    unsigned: enrollments.find((e) => !e.signed_at),
    joined: enrollments.length > 0,
    booked: enrollments.some((e) => e.credit_summary.reserved + e.credit_summary.consumed > 0),
    automatic: Boolean(preferences?.auto_schedule),
    timed: Boolean(preferences?.days?.length),
    checked: DOCUMENTS.every((kind) => learner.documents?.[kind]),
  }
}

export function learnerSteps(record) {
  const { unsigned, joined, booked, automatic, timed, checked } = progress(record)
  return [
    { title: 'Join a course', done: joined, text: 'Ask reception to enrol you. The next steps open up after that.' },
    {
      title: 'Sign your enrolment form',
      done: joined && !unsigned,
      text: unsigned ? `Read and sign the form for ${unsigned.course}.` : 'Ready once you join a course.',
      to: unsigned && `/me/forms/${unsigned.id}`,
      action: 'Sign now',
    },
    {
      title: 'Choose your lesson times',
      // Someone who books by hand has no need of saved times.
      done: timed || booked,
      text: 'Pick the days and hours that suit you. Your lessons are then booked for you.',
      to: '/me/account#lesson-times',
      action: 'Choose times',
    },
    {
      title: 'Get your first lesson booked',
      done: booked,
      text: timed && automatic
        ? 'Nothing is booked yet. Pick a free time, or widen your lesson times.'
        : 'Pick any free time that suits you.',
      to: joined ? '/me/lessons?book=1' : undefined,
      action: 'Book a lesson',
    },
    {
      title: 'Get your documents checked',
      done: checked,
      text: 'Upload your identity proof, address proof and photo, then show the originals at reception.',
      to: '/me/account#documents',
      action: 'Add documents',
    },
  ]
}

export function officeSteps(record) {
  const { learner } = record
  const { unsigned, joined, booked, automatic, timed, checked } = progress(record)
  const tab = (name) => `/app/learners/${learner.id}?tab=${name}`
  return [
    { title: 'Enrol in a course', done: joined, text: 'Use “Join a course” under Overview.' },
    { title: 'Get the enrolment form signed', done: joined && !unsigned, text: 'Use “Get signing link” under Overview and send it to the learner.' },
    {
      title: 'Save lesson times',
      done: timed || booked,
      text: 'Add the days and hours that suit. Lessons are booked as soon as you save.',
      to: tab('lessons'),
      action: 'Add times',
    },
    {
      title: 'Book the first lesson',
      done: booked,
      text: timed && automatic ? 'Nothing is booked yet. Widen the lesson times, or book by hand.' : 'Book by hand from the schedule.',
      to: joined ? `/app/schedule?learner=${learner.id}&view=week` : undefined,
      action: 'Open schedule',
    },
    { title: 'Check the documents', done: checked, text: 'Identity, address and photo.', to: tab('documents'), action: 'Check' },
    { title: 'Create the learner’s sign-in', done: Boolean(learner.has_login), text: 'So they can see lessons, move them and connect Telegram.', to: tab('access'), action: 'Create sign-in' },
  ]
}
