import type { Animal } from '../api/types'

export function AnimalAvatar({ animal, size = 'md' }: { animal: Pick<Animal, 'profile_photo_url' | 'species' | 'local_id'>; size?: 'md' | 'lg' }) {
  const cls = size === 'lg' ? 'size-20 text-2xl' : 'size-14 text-lg'
  if (animal.profile_photo_url) {
    return <img src={animal.profile_photo_url} alt="" className={`${cls} shrink-0 rounded-xl object-cover`} />
  }
  return (
    <div className={`${cls} flex shrink-0 items-center justify-center rounded-xl font-bold ${animal.species === 'buffalo' ? 'bg-ink/80 text-paper' : 'bg-leaf-100 text-leaf-700'}`} aria-hidden>
      {animal.local_id.slice(0, 3)}
    </div>
  )
}
