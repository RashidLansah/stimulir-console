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
  const pattern = /<antArtifact([^>]*)>([\s\S]*?)<\/antArtifact>/g;
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(text)) !== null) {
    const attrs = match[1] || '';
    const content = (match[2] || '').trim();
    const id = /\bidentifier="([^"]+)"/.exec(attrs)?.[1] || /\bid="([^"]+)"/.exec(attrs)?.[1];
    const title = /\btitle="([^"]+)"/.exec(attrs)?.[1] || 'Generated artifact';
    const rawType = /\btype="([^"]+)"/.exec(attrs)?.[1];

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

  let cleaned = text.replace(/<antArtifact\b[^>]*>[\s\S]*?<\/antArtifact>/g, '').trim();

  const lastOpenTag = cleaned.lastIndexOf('<antArtifact');
  const lastCloseTag = cleaned.lastIndexOf('</antArtifact>');
  if (lastOpenTag !== -1 && lastOpenTag > lastCloseTag) {
    cleaned = cleaned.slice(0, lastOpenTag).trimEnd();
  }

  cleaned = cleaned
    .replace(/<\/?antArtifact[^>]*>/g, '')
    .replace(/^\[Image\s+\d+\]\s*$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();

  return cleaned;
}

export function toArtifactType(type?: string): ArtifactType {
  return normalizeType(type);
}
