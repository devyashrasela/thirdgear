import { apiFetch, apiRequest } from '../../api/client.js'

export const DOCUMENTS = [
  { id: 'identity', label: 'ID proof' },
  { id: 'address', label: 'Address proof' },
  { id: 'photo', label: 'Photo' },
]
export const VEHICLE_DOCUMENTS = [
  { id: 'insurance', label: 'Insurance policy' },
  { id: 'puc', label: 'PUC certificate' },
  { id: 'fitness', label: 'Fitness certificate' },
  { id: 'permit', label: 'Permit' },
  { id: 'registration', label: 'Registration certificate' },
]
export const ACCEPTED = 'image/jpeg,image/png,application/pdf'
const MAX_BYTES = 2 * 1024 * 1024
const MAX_SIDE = 1600

const UNREADABLE = 'Could not read that image. Choose another JPG or PNG.'
const BY_EXTENSION = { jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', pdf: 'application/pdf' }

// Phone photos are usually larger than the upload limit, so images are scaled down first.
async function shrink(file, type) {
  if (!type.startsWith('image/') || file.size <= MAX_BYTES / 2) return file
  let image
  try {
    image = await createImageBitmap(file)
  } catch {
    throw new Error(UNREADABLE)
  }
  const scale = Math.min(1, MAX_SIDE / Math.max(image.width, image.height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(image.width * scale)
  canvas.height = Math.round(image.height * scale)
  const context = canvas.getContext('2d')
  // JPEG has no transparency, which would otherwise come out black.
  context.fillStyle = '#fff'
  context.fillRect(0, 0, canvas.width, canvas.height)
  context.drawImage(image, 0, 0, canvas.width, canvas.height)
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.85))
  if (!blob) throw new Error(UNREADABLE)
  return blob
}

function toBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1])
    reader.onerror = () => reject(new Error('Could not read that file.'))
    reader.readAsDataURL(blob)
  })
}

// `base` is "/me" for a learner, or "/learners/{id}" or "/vehicles/{id}" for the office.
export async function uploadDocument(base, kind, file, token) {
  // Some phones give no type, so the file name decides.
  const type = file.type || BY_EXTENSION[file.name.split('.').pop().toLowerCase()]
  if (!ACCEPTED.split(',').includes(type)) throw new Error('Choose a JPG, PNG or PDF file.')
  const blob = await shrink(file, type)
  if (blob.size > MAX_BYTES) throw new Error('Keep files under 2 MB.')
  return apiRequest(`${base}/files/${kind}`, {
    method: 'POST',
    token,
    body: { content_type: blob === file ? type : blob.type, data_base64: await toBase64(blob) },
  })
}

export async function downloadDocument(base, file, token) {
  const response = await apiFetch(`${base}/files/${file.id}`, { token })
  if (!response.ok) throw new Error('Could not download that file.')
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = `${file.document}.${file.content_type.split('/')[1].replace('jpeg', 'jpg')}`
  link.click()
  // Some browsers start the download after click() returns.
  setTimeout(() => URL.revokeObjectURL(url), 60000)
}
