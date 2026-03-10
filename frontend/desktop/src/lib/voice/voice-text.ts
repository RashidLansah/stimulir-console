import { stripArtifactMarkupFromText } from '@/lib/artifacts/parser'

export function toSpokenResponseText(content: string): string {
  const stripped = stripArtifactMarkupFromText(content || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\[(.*?)\]\([^)]*\)/g, '$1')
    .replace(/(^|\n)\s*#{1,6}\s*/g, '$1')
    .replace(/\*\*|__/g, '')
    .replace(/\*|_/g, '')
    .replace(/\|/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()

  if (!stripped) return ''

  const sentences = stripped.split(/(?<=[.!?])\s+/).filter(Boolean)
  const compact = (sentences.length > 0 ? sentences.slice(0, 3).join(' ') : stripped).trim()
  if (compact.length <= 360) return compact
  return `${compact.slice(0, 357).trimEnd()}...`
}
