export type ParsedArtifact = {
  identifier: string;
  title: string;
  type: string;
  content: string;
};

// Minimal parser for Stimulir/ANT-style artifacts in assistant output.
// Matches: <antArtifact identifier="..." type="..." title="..."> ... </antArtifact>
export function parseArtifactsFromText(text: string): {
  visibleText: string;
  artifacts: ParsedArtifact[];
} {
  const input = String(text || '');
  const artifacts: ParsedArtifact[] = [];

  const re = /<antArtifact\s+([^>]*)>([\s\S]*?)<\/antArtifact>/gi;
  let match: RegExpExecArray | null;
  while ((match = re.exec(input)) !== null) {
    const attrs = match[1] || '';
    const content = match[2] || '';

    const identifier = /identifier\s*=\s*"([^"]+)"/i.exec(attrs)?.[1]
      || /identifier\s*=\s*'([^']+)'/i.exec(attrs)?.[1]
      || `artifact-${artifacts.length + 1}`;

    const type = /type\s*=\s*"([^"]+)"/i.exec(attrs)?.[1]
      || /type\s*=\s*'([^']+)'/i.exec(attrs)?.[1]
      || 'text/markdown';

    const title = /title\s*=\s*"([^"]+)"/i.exec(attrs)?.[1]
      || /title\s*=\s*'([^']+)'/i.exec(attrs)?.[1]
      || identifier;

    artifacts.push({
      identifier,
      title,
      type,
      content: String(content).trim(),
    });
  }

  const visibleText = input.replace(re, '').replace(/\n{3,}/g, '\n\n').trim();
  return { visibleText, artifacts };
}
