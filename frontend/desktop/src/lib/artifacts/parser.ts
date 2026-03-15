import type { ArtifactType, ParsedArtifactPayload } from '@/lib/types/artifacts';

const DEFAULT_TYPE: ArtifactType = 'text/markdown';

function normalizeType(type?: string): ArtifactType {
  if (!type) return DEFAULT_TYPE;
  const normalized = String(type).trim().toLowerCase();
  if (
    normalized === 'text/markdown' ||
    normalized === 'text/html' ||
    normalized === 'application/vnd.ant.react' ||
    normalized === 'image/svg+xml' ||
    normalized === 'application/vnd.ant.mermaid' ||
    normalized === 'application/vnd.stimulir.finance+json' ||
    normalized === 'application/vnd.stimulir.finance+json;v=1' ||
    normalized === 'application/vnd.stimulir.growth+json' ||
    normalized === 'application/vnd.stimulir.growth+json;v=1' ||
    normalized === 'application/vnd.stimulir.engineering+json' ||
    normalized === 'application/vnd.stimulir.engineering+json;v=1' ||
    normalized === 'application/vnd.stimulir.grid+json'
  ) {
    if (
      normalized === 'application/vnd.stimulir.finance+json' ||
      normalized === 'application/vnd.stimulir.finance+json;v=1'
    ) {
      return 'application/vnd.stimulir.finance+json';
    }
    if (
      normalized === 'application/vnd.stimulir.growth+json' ||
      normalized === 'application/vnd.stimulir.growth+json;v=1'
    ) {
      return 'application/vnd.stimulir.growth+json';
    }
    if (
      normalized === 'application/vnd.stimulir.engineering+json' ||
      normalized === 'application/vnd.stimulir.engineering+json;v=1'
    ) {
      return 'application/vnd.stimulir.engineering+json';
    }
    return normalized as ArtifactType;
  }
  return DEFAULT_TYPE;
}

function normalizeMarkdownArtifactContent(content: string): string {
  if (!content) return '';
  // Keep markdown payloads as-authored by the model. Aggressive table "repair"
  // heuristics were mutating valid content and breaking artifact formatting.
  return String(content || '')
    .replace(/\r\n/g, '\n')
    .trim();
}

function splitPipeCells(value: string): string[] {
  const cells = String(value || '')
    .split('|')
    .map((part) => part.trim());
  while (cells.length && cells[0] === '') cells.shift();
  while (cells.length && cells[cells.length - 1] === '') cells.pop();
  return cells;
}

function isMarkdownSeparatorLine(value: string): boolean {
  const cells = splitPipeCells(value);
  if (cells.length < 2) return false;
  return cells.every((cell) => /^:?-{2,}:?$/.test(cell.replace(/\s+/g, '')));
}

function formatMarkdownRow(cells: string[], colCount: number): string {
  const normalized = [...cells.slice(0, colCount)];
  while (normalized.length < colCount) normalized.push('');
  return `| ${normalized.join(' | ')} |`;
}

function coercePseudoPipeSeparators(line: string): string {
  let raw = String(line || '');
  if (!raw.trim()) return raw;

  const pseudoSeparatorCount = (raw.match(/\sI\s/g) || []).length;
  const hasPipe = raw.includes('|');
  if (pseudoSeparatorCount < 3) return raw;

  // Some providers emit uppercase "I" as a visual table separator.
  // Normalize that pattern into markdown pipes so ReactMarkdown can parse tables.
  if (!hasPipe) {
    raw = raw.replace(/^\s*I\s+/, '| ');
  }
  raw = raw.replace(/\s+I\s+/g, ' | ');
  raw = raw.replace(/\s+I\s*$/g, ' |');
  if (!/\|\s*$/.test(raw.trim()) && raw.includes('|')) {
    raw = `${raw.trim()} |`;
  }
  return raw;
}

function expandCollapsedMarkdownTableLine(line: string): string[] {
  const original = String(line || '');
  const raw = coercePseudoPipeSeparators(original);
  const fallback = raw === original ? [line] : [raw];
  if ((raw.match(/\|/g) || []).length < 8) return fallback;

  const separatorMatch = raw.match(/\|\s*[-: ]{2,}(?:\|\s*[-: ]{2,}\s*)+\|?/);
  if (!separatorMatch || separatorMatch.index === undefined) return fallback;

  const separatorStart = separatorMatch.index;
  const separatorEnd = separatorStart + separatorMatch[0].length;
  let prefix = raw.slice(0, separatorStart).trim();
  const suffix = raw.slice(separatorEnd).trim();

  const separatorCells = splitPipeCells(separatorMatch[0]).filter((cell) => /[-:]/.test(cell));
  const separatorCount = separatorCells.length;

  let leadingText = '';
  if (prefix && !prefix.startsWith('|')) {
    const firstPipe = prefix.indexOf('|');
    if (firstPipe < 0) return fallback;
    leadingText = prefix.slice(0, firstPipe).trim();
    prefix = prefix.slice(firstPipe).trim();
  }

  const headerCells = splitPipeCells(prefix);
  // Recover missing leading pipe cases:
  // "Task | Amount | Status | Type | ------|..."
  const couldBeHeaderCell =
    !!leadingText &&
    !/[.:;!?]/.test(leadingText) &&
    leadingText.split(/\s+/).filter(Boolean).length <= 4;
  if (couldBeHeaderCell) {
    leadingText = leadingText.replace(/^I\s+/i, '').trim();
    headerCells.unshift(leadingText);
    leadingText = '';
  }
  const colCount = Math.max(headerCells.length, separatorCount);
  if (headerCells.length < colCount || colCount < 2) return fallback;

  const rows: string[] = [
    `| ${headerCells.slice(0, colCount).join(' | ')} |`,
    `| ${new Array(colCount).fill('---').join(' | ')} |`,
  ];

  if (suffix) {
    let bodyCells = splitPipeCells(suffix);
    if (bodyCells.length % colCount !== 0 && bodyCells.some((cell) => cell === '')) {
      bodyCells = bodyCells.filter((cell) => cell !== '');
    }
    for (let idx = 0; idx < bodyCells.length; idx += colCount) {
      const chunk = bodyCells.slice(idx, idx + colCount);
      if (!chunk.length) break;
      while (chunk.length < colCount) chunk.push('');
      rows.push(`| ${chunk.join(' | ')} |`);
    }
  }

  return leadingText ? [leadingText, ...rows] : rows;
}

function repairMultilineMarkdownTables(lines: string[]): string[] {
  if (!lines.length) return lines;

  const repaired: string[] = [];
  let index = 0;

  while (index < lines.length) {
    const currentRaw = String(lines[index] || '');
    const currentTrimmed = currentRaw.trim();
    const nextRaw = index + 1 < lines.length ? String(lines[index + 1] || '') : '';
    const nextTrimmed = nextRaw.trim();

    const headerCells = currentTrimmed.includes('|') ? splitPipeCells(currentTrimmed) : [];
    const separatorCells = nextTrimmed ? splitPipeCells(nextTrimmed) : [];
    const isTableHeader =
      headerCells.length >= 2 &&
      nextTrimmed.includes('|') &&
      isMarkdownSeparatorLine(nextTrimmed);

    if (!isTableHeader) {
      repaired.push(currentRaw);
      index += 1;
      continue;
    }

    const colCount = Math.max(headerCells.length, separatorCells.length);
    repaired.push(formatMarkdownRow(headerCells, colCount));
    repaired.push(`| ${new Array(colCount).fill('---').join(' | ')} |`);
    index += 2;

    while (index < lines.length) {
      const rowRaw = String(lines[index] || '');
      const rowTrimmed = rowRaw.trim();
      if (!rowTrimmed) {
        repaired.push(rowRaw);
        index += 1;
        break;
      }
      if (!rowTrimmed.includes('|') || isMarkdownSeparatorLine(rowTrimmed)) break;

      const rowCells = splitPipeCells(rowTrimmed);
      if (rowCells.length < 2) break;

      if (rowCells.length > colCount && rowCells.length % colCount === 0) {
        for (let offset = 0; offset < rowCells.length; offset += colCount) {
          repaired.push(formatMarkdownRow(rowCells.slice(offset, offset + colCount), colCount));
        }
      } else {
        repaired.push(formatMarkdownRow(rowCells, colCount));
      }
      index += 1;
    }
  }

  return repaired;
}

// Render-only markdown normalization.
// Keeps content mostly intact while repairing a known provider failure mode where
// an entire markdown table is collapsed onto one line.
export function normalizeMarkdownForDisplay(content: string): string {
  const normalized = String(content || '').replace(/\r\n/g, '\n');
  if (!normalized.trim()) return '';
  const financeHeading =
    '(?:Situation|Stance|Business Stake|Confidence(?: Reason)?|Next (?:Action|Move)|Decision|Bottom Line)';
  const repairedHeadings = normalized
    .replace(/(^|\n)(#{1,6})(?=[A-Za-z£$€(])/g, '$1$2 ')
    .replace(new RegExp(`([.!?])\\s*(#{2,6}\\s+${financeHeading})(?=[A-Z£$€(]|\\b)`, 'g'), '$1\n\n$2')
    .replace(new RegExp(`(^|\\n)(#{1,6}\\s+${financeHeading})\\s*:\\s*(?=[A-Z£$€(])`, 'g'), '$1$2\n')
    .replace(new RegExp(`(#{1,6}\\s+${financeHeading})(?=[A-Z£$€(])`, 'g'), '$1\n')
    .replace(new RegExp(`(^|\\n)(${financeHeading})\\s*:\\s*(?=[A-Z£$€(])`, 'g'), '$1### $2\n')
    .replace(new RegExp(`(^|\\n)(${financeHeading})(?=[A-Z£$€(])`, 'g'), '$1### $2\n');
  const lines = repairedHeadings.split('\n');
  const repaired: string[] = [];
  for (const line of lines) {
    const expanded = expandCollapsedMarkdownTableLine(line);
    repaired.push(...expanded);
  }
  return repairMultilineMarkdownTables(repaired).join('\n').trim();
}

function normalizeArtifactContent(type: ArtifactType, content: string): string {
  if (type === 'text/markdown') {
    return normalizeMarkdownArtifactContent(content);
  }
  return String(content || '').trim();
}

export function normalizeArtifactContentForType(type: ArtifactType | string | undefined, content: string): string {
  return normalizeArtifactContent(normalizeType(type), content);
}

function artifactAttr(attrs: string, name: string): string | undefined {
  return new RegExp(`\\b${name}="([^"]+)"`, 'i').exec(attrs)?.[1];
}

function looksLikeArtifactAttrs(attrs: string): boolean {
  return /\b(identifier|id|title|type)=/i.test(String(attrs || ''));
}

function extractLooseArtifacts(text: string): ParsedArtifactPayload[] {
  const results: ParsedArtifactPayload[] = [];
  const pattern = /antArtifact([^>]*)>([\s\S]*?)(?:<\/antArtifact>|$)/gi;
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > 0 && text[match.index - 1] === '<') continue;
    const attrs = match[1] || '';
    if (!looksLikeArtifactAttrs(attrs)) continue;
    const rawType = artifactAttr(attrs, 'type');
    const artifactType = normalizeType(rawType);
    results.push({
      id: artifactAttr(attrs, 'id'),
      identifier: artifactAttr(attrs, 'identifier') || artifactAttr(attrs, 'id'),
      title: artifactAttr(attrs, 'title') || 'Generated artifact',
      type: artifactType,
      content: normalizeArtifactContentForType(artifactType, match[2] || ''),
    });
  }

  return results;
}

function findLastLooseArtifactIndex(text: string): number {
  const pattern = /antArtifact([^>]*)>/gi;
  let lastIndex = -1;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > 0 && text[match.index - 1] === '<') continue;
    if (!looksLikeArtifactAttrs(match[1] || '')) continue;
    lastIndex = match.index;
  }
  return lastIndex;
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
    const rawContent = match[2] || '';
    const id = /\bidentifier="([^"]+)"/i.exec(attrs)?.[1] || /\bid="([^"]+)"/i.exec(attrs)?.[1];
    const title = /\btitle="([^"]+)"/i.exec(attrs)?.[1] || 'Generated artifact';
    const rawType = /\btype="([^"]+)"/i.exec(attrs)?.[1];
    const artifactType = normalizeType(rawType);
    const content = normalizeArtifactContentForType(artifactType, rawContent);

    results.push({
      id,
      identifier: id,
      title,
      type: artifactType,
      content,
    });
  }

  if (results.length > 0) return results;

  const looseArtifacts = extractLooseArtifacts(text);
  if (looseArtifacts.length > 0) return looseArtifacts;

  return results;
}

export function stripArtifactMarkupFromText(text: string): string {
  if (!text) return '';

  let cleaned = text
    .replace(/<antArtifact\b[^>]*>[\s\S]*?<\/antArtifact>/gi, '')
    .replace(/(?<!<)antArtifact\b[^>]*>[\s\S]*?(?:<\/antArtifact>|$)/gi, '')
    .trim();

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

  const looseArtifactIndex = findLastLooseArtifactIndex(cleaned);
  if (looseArtifactIndex !== -1) {
    cleaned = cleaned.slice(0, looseArtifactIndex).trimEnd();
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
