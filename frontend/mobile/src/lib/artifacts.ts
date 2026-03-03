export type ParsedArtifact = {
  identifier: string;
  title: string;
  type: string;
  content: string;
};

function normalizeMarkdownArtifactContent(content: string): string {
  const source = String(content || '').replace(/\r\n/g, '\n').trim();
  if (!source) return '';
  const expanded = source.split('\n').flatMap((line) => {
    const pipeCount = (line.match(/\|/g) || []).length;
    if (pipeCount < 8 || !/\|\s+\|/.test(line)) return [line];
    return line.replace(/\|\s+\|/g, '|\n|').split('\n');
  });
  return expanded.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

function normalizeArtifactContent(type: string, content: string): string {
  if (String(type || '').trim().toLowerCase() === 'text/markdown') {
    return normalizeMarkdownArtifactContent(content);
  }
  return String(content || '').trim();
}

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
      content: normalizeArtifactContent(type, content),
    });
  }

  const visibleText = input.replace(re, '').replace(/\n{3,}/g, '\n\n').trim();
  return { visibleText, artifacts };
}
