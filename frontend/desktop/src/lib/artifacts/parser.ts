import type { ArtifactType, ParsedArtifactPayload } from '@/lib/types/artifacts';

const DEFAULT_TYPE: ArtifactType = 'text/markdown';

function normalizeType(type?: string): ArtifactType {
  if (!type) return DEFAULT_TYPE;
  if (
    type === 'text/markdown' ||
    type === 'text/html' ||
    type === 'application/vnd.ant.react' ||
    type === 'image/svg+xml' ||
    type === 'application/vnd.ant.mermaid'
  ) {
    return type;
  }
  return DEFAULT_TYPE;
}

// Parses Claude-style artifact tags in assistant output.
// Example:
// <antArtifact identifier="jan-report" title="Jan Report" type="text/markdown"> ... </antArtifact>
export function parseArtifactsFromText(text: string): ParsedArtifactPayload[] {
  const results: ParsedArtifactPayload[] = [];
  const pattern = /<antArtifact([^>]*)>([\s\S]*?)<\/antArtifact>/gi;
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(text)) !== null) {
    const attrs = match[1] || '';
    const content = (match[2] || '').trim();
    const id = /\bidentifier="([^"]+)"/i.exec(attrs)?.[1] || /\bid="([^"]+)"/i.exec(attrs)?.[1];
    const title = /\btitle="([^"]+)"/i.exec(attrs)?.[1] || 'Generated artifact';
    const rawType = /\btype="([^"]+)"/i.exec(attrs)?.[1];

    results.push({
      id,
      identifier: id,
      title,
      type: normalizeType(rawType),
      content,
    });
  }

  return results;
}

export function stripArtifactMarkupFromText(text: string): string {
  if (!text) return '';

  let cleaned = text.replace(/<antArtifact\b[^>]*>[\s\S]*?<\/antArtifact>/gi, '').trim();

  let lowered = cleaned.toLowerCase();
  let lastCloseTag = lowered.lastIndexOf('</antartifact>');
  const lastPartial = lowered.lastIndexOf('<ant');
  if (lastPartial !== -1 && lastPartial > lastCloseTag) {
    cleaned = cleaned.slice(0, lastPartial).trimEnd();
    lowered = cleaned.toLowerCase();
    lastCloseTag = lowered.lastIndexOf('</antartifact>');
  }

  // Trim dangling '<' prefixes that could become '<antArtifact' (or '</antArtifact') on the next delta.
  // We only trim when the tail is a prefix of the artifact tags to avoid eating legitimate '<' characters.
  const lastLt = lowered.lastIndexOf('<');
  if (lastLt !== -1 && lastLt > lastCloseTag) {
    const tail = lowered.slice(lastLt);
    const candidates = ['<antartifact', '</antartifact', '<antartifactcontent', '</antartifactcontent'];
    if (candidates.some((candidate) => candidate.startsWith(tail))) {
      cleaned = cleaned.slice(0, lastLt).trimEnd();
    }
  }

  cleaned = cleaned
    .replace(/<\/?antArtifact[^>]*>/gi, '')
    .replace(/^\[Image\s+\d+\]\s*$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();

  return cleaned;
}

export function toArtifactType(type?: string): ArtifactType {
  return normalizeType(type);
}
