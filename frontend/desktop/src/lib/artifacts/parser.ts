import type { ArtifactType, ParsedArtifactPayload } from '@/lib/types/artifacts';

export type MessageRenderBlock =
  | { type: 'text'; content: string }
  | { type: 'artifact'; artifact: ParsedArtifactPayload };

export type InlineContentBlock =
  | { kind: 'text'; content: string }
  | { kind: 'html_widget'; html: string }
  | { kind: 'html_widget_loading' };

const DEFAULT_TYPE: ArtifactType = 'text/markdown';
const INLINE_WIDGET_ROOT_TAGS = '(?:div|section|article|form|main|aside|svg|html)';
const INLINE_WIDGET_ROOT_TAG_NAMES = 'div|section|article|form|main|aside|svg|html';
const INLINE_WIDGET_ROOT_OPEN_RE = new RegExp(`(<${INLINE_WIDGET_ROOT_TAGS}\\b[^>]*>)`, 'i');
const INLINE_WIDGET_ROOT_PARTIAL_RE = new RegExp(`<${INLINE_WIDGET_ROOT_TAGS}\\b[^>]*(?:style\\s*=\\s*"[^"]*)?$`, 'i');
const INLINE_WIDGET_ROOT_OPEN_GLOBAL_RE = new RegExp(`<${INLINE_WIDGET_ROOT_TAGS}\\b[^>]*>`, 'gi');
const INLINE_WIDGET_ROOT_CLOSE_GLOBAL_RE = new RegExp(`</${INLINE_WIDGET_ROOT_TAGS}\\s*>`, 'gi');
const STREAMING_WIDGET_PREFIX_SHARD_RE = /^[|I`~\u2502\u2503\u2506\u2507\u258c\u258d\u258e\u258f\u2590]+$/i;

export function stripControlMarkupFromText(content: string): string {
  if (!content) return '';
  return String(content)
    .replace(/<tool_intent_schema\b[^>]*>[\s\S]*?<\/tool_intent_schema>/gi, '')
    .replace(/<tool_intents\b[^>]*>[\s\S]*?<\/tool_intents>/gi, '')
    .replace(/<available_capabilities\b[^>]*>[\s\S]*?<\/available_capabilities>/gi, '')
    .replace(/<minimax:tool_call\b[^>]*>[\s\S]*?<\/minimax:tool_call>/gi, '')
    .replace(/<tool_call\b[^>]*>[\s\S]*?<\/tool_call>/gi, '')
    .replace(/(?:\s*<invoke\b[^>]*>[\s\S]*?<\/invoke>\s*)+/gi, '')
    .replace(/&lt;minimax:tool_call\b[\s\S]*?&lt;\/minimax:tool_call&gt;/gi, '')
    .replace(/&lt;tool_call\b[\s\S]*?&lt;\/tool_call&gt;/gi, '')
    .replace(/(?:\s*&lt;invoke\b[\s\S]*?&lt;\/invoke&gt;\s*)+/gi, '')
    .replace(/<think\b[^>]*>[\s\S]*?<\/think>/gi, '')
    .replace(/```(?:json)?\s*\n?\s*\{\s*"tool_intents"\s*:\s*\[[\s\S]*?\]\s*\}\s*\n?\s*```/gi, '')
    .replace(/(?:^|\n)\s*\{\s*"tool_intents"\s*:\s*\[[\s\S]*?\]\s*\}\s*(?=\n|$)/gi, '')
    .replace(/```(?:json)?\s*\{[\s\S]*?"(?:tool(?:_name)?|tol|name)"\s*:\s*"send_via_email"[\s\S]*?\}\s*```/gi, '')
    .replace(/(?:^|\n)\s*(?:json)?\s*\{[\s\S]*?"(?:tool(?:_name)?|tol|name)"\s*:\s*"send_via_email"[\s\S]*?\}\s*(?=\n|$)/gi, '')
    .replace(/["',\s]*"(?:template_id|sender_identity|attach_xlsx|artifact_title|artifact_type|artifact_content|to_email|cc|bcc|subject|body)"\s*:\s*[\s\S]*?\}\s*\]\s*\}\s*$/gi, '')
    .replace(/\b(?:formal_report|internal_update|client_deliverable|brief_summary)\b\s+\b(?:gmail|stimulir)\b\s+\b(?:true|false)\b[\s\S]*?(?:text\/html|text\/markdown|application\/vnd\.stimulir\.[^\s]+)\s*$/gi, '')
    .replace(/<\/?tool_intent_schema[^>]*>/gi, '')
    .replace(/<\/?tool_intents[^>]*>/gi, '')
    .replace(/<\/?available_capabilities[^>]*>/gi, '')
    .replace(/&lt;\/?(?:minimax:tool_call|tool_call|invoke|parameter)[\s\S]*?&gt;/gi, '')
    .replace(/<\/?minimax:tool_call[^>]*>/gi, '')
    .replace(/<\/?tool_call[^>]*>/gi, '')
    .replace(/<\/?invoke[^>]*>/gi, '')
    .replace(/<\/?parameter[^>]*>/gi, '')
    .replace(/\bminimax:tool_call\b/gi, '')
    .replace(/<\/?think[^>]*>/gi, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

function looksLikeInlineWidgetHtml(value: string): boolean {
  const html = String(value || '').trim();
  if (!html) return false;
  const lower = html.toLowerCase();
  const hasInteractiveBridge =
    lower.includes('sendprompt(') ||
    lower.includes('data-stimulir-widget') ||
    /\bonclick\s*=/.test(lower);
  const hasWidgetRoot = INLINE_WIDGET_ROOT_OPEN_RE.test(html);
  if (!hasWidgetRoot) return false;
  const tagCount = (html.match(/<[a-z][^>]*>/gi) || []).length;
  return hasInteractiveBridge || (tagCount >= 3 && html.length >= 180);
}

function unwrapInlineWidgetCodeFences(value: string): string {
  return String(value || '').replace(
    /```(?:html|svg|xml|markup)\s*\n([\s\S]*?)```/gi,
    (match, body) => {
      const html = String(body || '').trim();
      return looksLikeInlineWidgetHtml(html) ? `\n${html}\n` : match;
    },
  );
}

function isSubstantialInlineWidgetHtml(value: string): boolean {
  const html = String(value || '').trim();
  if (!html) return false;
  const tagCount = (html.match(/<[a-z][^>]*>/gi) || []).length;
  return looksLikeInlineWidgetHtml(html) || (tagCount >= 3 && html.length >= 200);
}

function trimStreamingWidgetPrefixNoise(value: string): { content: string; loading: boolean; changed: boolean } {
  const source = String(value || '');
  if (!source.trim()) return { content: '', loading: false, changed: source.length > 0 };

  const fencePrefixMatch = /(?:^|\n)(```(?:html|svg|xml|markup)?\s*(?:\n\s*[|I`~\u2502\u2503\u2506\u2507\u258c\u258d\u258e\u258f\u2590\s]*)?)$/i.exec(source);
  if (fencePrefixMatch && typeof fencePrefixMatch.index === 'number') {
    return {
      content: source.slice(0, fencePrefixMatch.index).trimEnd(),
      loading: true,
      changed: true,
    };
  }

  const trailingLineMatch = /(?:^|\n)([^\n]*)$/.exec(source);
  const trailingLine = String(trailingLineMatch?.[1] || '');
  const trimmedLine = trailingLine.trim();
  if (!trimmedLine) return { content: source, loading: false, changed: false };

  const isStructuralShard =
    trimmedLine.length <= 12 &&
    (
      STREAMING_WIDGET_PREFIX_SHARD_RE.test(trimmedLine) ||
      /^<\/?$/.test(trimmedLine) ||
      /^<\/?(?:d|di|div|s|se|sec|sect|secti|sectio|section|a|ar|art|arti|artic|articl|article|f|fo|for|form|sv|svg|h|ht|htm|html)$/i.test(trimmedLine)
    );
  if (!isStructuralShard) return { content: source, loading: false, changed: false };

  const lineStart = Math.max(
    source.lastIndexOf('\n'),
    0,
  );
  const content = lineStart > 0 ? source.slice(0, lineStart).trimEnd() : '';
  return {
    content,
    loading: true,
    changed: true,
  };
}

function normalizeType(type?: string): ArtifactType {
  if (!type) return DEFAULT_TYPE;
  const normalized = String(type).trim().toLowerCase();
  if (
    normalized === 'text/markdown' ||
    normalized === 'text/html' ||
    normalized === 'application/vnd.ant.react' ||
    normalized === 'image/svg+xml' ||
    normalized === 'application/vnd.stimulir.widget+html' ||
    normalized === 'application/vnd.stimulir.widget+svg' ||
    normalized === 'application/vnd.ant.mermaid' ||
    normalized === 'application/vnd.stimulir.finance+json' ||
    normalized === 'application/vnd.stimulir.finance+json;v=1' ||
    normalized === 'application/vnd.stimulir.growth+json' ||
    normalized === 'application/vnd.stimulir.growth+json;v=1' ||
    normalized === 'application/vnd.stimulir.engineering+json' ||
    normalized === 'application/vnd.stimulir.engineering+json;v=1' ||
    normalized === 'application/vnd.stimulir.grid+json' ||
    normalized === 'application/vnd.stimulir.workbook+json'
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

  const pseudoSeparatorCount = (raw.match(/(?<![A-Za-z])I(?![A-Za-z])/g) || []).length;
  const hasPipe = raw.includes('|');
  const looksLikeStandalonePseudoTable =
    pseudoSeparatorCount >= 3 &&
    (
      raw.trimStart().startsWith('I ') ||
      raw.includes('---') ||
      hasPipe
    );
  if (!looksLikeStandalonePseudoTable) return raw;

  // Some providers emit uppercase "I" as a visual table separator.
  // Normalize that pattern into markdown pipes so ReactMarkdown can parse tables.
  raw = raw.replace(/(?<![A-Za-z])I(?![A-Za-z])/g, '|');
  raw = raw.replace(/\s*\|\s*/g, ' | ');
  raw = raw.replace(/^\s*\|\s*/, '| ');
  raw = raw.replace(/\s+\|\s*$/g, ' |');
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
      if (!rowTrimmed.includes('|')) break;
      // Skip duplicate separator rows (model sometimes emits two).
      if (isMarkdownSeparatorLine(rowTrimmed)) { index += 1; continue; }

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

function isMarkdownTableLine(value: string): boolean {
  const trimmed = String(value || '').trim();
  return trimmed.includes('|') && splitPipeCells(trimmed).length >= 2;
}

/**
 * Detect runs of pipe-delimited lines that are missing a separator row
 * (e.g. `| A | B |\n| 1 | 2 |`) and inject `| --- | --- |` after the
 * first line so markdown parsers recognise them as GFM tables.
 */
function injectMissingSeparatorRows(lines: string[]): string[] {
  const out: string[] = [];
  let i = 0;
  while (i < lines.length) {
    const trimmed = String(lines[i] || '').trim();
    if (!isMarkdownTableLine(trimmed) || isMarkdownSeparatorLine(trimmed)) {
      out.push(lines[i]);
      i += 1;
      continue;
    }
    // Already has a separator on the next line — skip injection.
    const nextTrimmed = String(lines[i + 1] || '').trim();
    if (isMarkdownSeparatorLine(nextTrimmed)) {
      out.push(lines[i]);
      i += 1;
      continue;
    }
    // Check if the next line is also a pipe-delimited row with a similar column count.
    if (!isMarkdownTableLine(nextTrimmed)) {
      out.push(lines[i]);
      i += 1;
      continue;
    }
    const headerCells = splitPipeCells(trimmed);
    const nextCells = splitPipeCells(nextTrimmed);
    if (headerCells.length < 2 || Math.abs(headerCells.length - nextCells.length) > 1) {
      out.push(lines[i]);
      i += 1;
      continue;
    }
    // Inject separator after header.
    const colCount = headerCells.length;
    out.push(formatMarkdownRow(headerCells, colCount));
    out.push(`| ${new Array(colCount).fill('---').join(' | ')} |`);
    i += 1;
    // Push remaining body rows.
    while (i < lines.length) {
      const rowTrimmed = String(lines[i] || '').trim();
      if (!isMarkdownTableLine(rowTrimmed)) break;
      if (isMarkdownSeparatorLine(rowTrimmed)) break;
      const rowCells = splitPipeCells(rowTrimmed);
      out.push(formatMarkdownRow(rowCells, colCount));
      i += 1;
    }
  }
  return out;
}

function isLikelySectionHeading(line: string, nextLine: string): boolean {
  const trimmed = String(line || '').trim();
  const nextTrimmed = String(nextLine || '').trim();
  if (!trimmed || !nextTrimmed) return false;
  if (/^#{1,6}\s/.test(trimmed)) return false;
  if (/^[-*+]\s/.test(trimmed)) return false;
  if (/^\d+[.)]\s/.test(trimmed)) return false;
  if (/^>/.test(trimmed)) return false;
  if (/^```/.test(trimmed)) return false;
  if (/^\|/.test(trimmed)) return false;
  if (/[:.!?]$/.test(trimmed)) return false;
  if (/:[^\s]/.test(trimmed)) return false;
  if (/^[A-Za-z][A-Za-z0-9 /&()'-]{1,64}$/.test(trimmed) === false) return false;

  if (
    /^(task status breakdown|pending tasks(?:\s*\([^)]*\))?|approved tasks|risk assessment|recommended actions|summary|breakdown|findings)$/i.test(
      trimmed,
    )
  ) {
    return true;
  }

  return isMarkdownTableLine(nextTrimmed) || /^[-*+]\s/.test(nextTrimmed) || /^\d+[.)]\s/.test(nextTrimmed);
}

function promoteBareSectionHeadings(lines: string[]): string[] {
  return lines.map((line, index) => {
    const nextNonEmpty = lines.slice(index + 1).find((candidate) => String(candidate || '').trim()) || '';
    if (!isLikelySectionHeading(line, nextNonEmpty)) return line;
    return `### ${String(line || '').trim()}`;
  });
}

function ensureMarkdownBlockSpacing(lines: string[]): string[] {
  const spaced: string[] = [];

  for (let index = 0; index < lines.length; index += 1) {
    const current = String(lines[index] || '');
    const trimmed = current.trim();
    const previous = spaced.length > 0 ? spaced[spaced.length - 1] : undefined;
    const previousTrimmed = (previous ?? '').trim();
    const nextTrimmed = String(lines[index + 1] || '').trim();
    const isHeading = /^#{1,6}\s/.test(trimmed);
    const isTable = isMarkdownTableLine(trimmed);
    const previousIsTable = previousTrimmed ? isMarkdownTableLine(previousTrimmed) : false;

    // Add blank line before headings and before the FIRST table row
    // (but never between consecutive table rows — that breaks GFM tables).
    if (isHeading && previous !== undefined && previousTrimmed !== '') {
      spaced.push('');
    } else if (isTable && !previousIsTable && previous !== undefined && previousTrimmed !== '') {
      spaced.push('');
    }

    spaced.push(current);

    if (isHeading && nextTrimmed && !/^#{1,6}\s/.test(nextTrimmed)) {
      spaced.push('');
    }

    // Add blank line after the last table row before non-table content.
    if (isTable && nextTrimmed && !isMarkdownTableLine(nextTrimmed)) {
      spaced.push('');
    }
  }

  return spaced;
}

function normalizeInlineMetricLine(value: string): string {
  const trimmed = String(value || '').trim();
  if (!trimmed) return '';

  const repairedTotalTasks = /^tal\s+tasks:\*\*\s*(.+)$/i.exec(trimmed);
  if (repairedTotalTasks) {
    return `- **Total Tasks:** ${repairedTotalTasks[1].trim()}`;
  }

  if (/^-\s+/.test(trimmed)) return trimmed;
  if (/^\*\*[^*]+:\*\*\s*.+$/.test(trimmed)) return `- ${trimmed}`;

  const bareStrongMetric = /^([A-Za-z][A-Za-z0-9 /&()'-]{1,40}):\*\*\s*(.+)$/.exec(trimmed);
  if (bareStrongMetric) {
    return `- **${bareStrongMetric[1]}:** ${bareStrongMetric[2].trim()}`;
  }

  return trimmed;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

const STRUCTURED_MARKDOWN_HEADINGS = [
  'Executive Summary',
  'Task Stack',
  'Summary Metrics',
  'Confidence Signals',
  'Next Actions',
  'Situation',
  'Stance',
  'Business Stake',
  'Confidence',
  'Confidence Reason',
  'Decision',
  'Bottom Line',
  'Next Action',
  'Next Move',
  'Integration Surface',
  'Runtime Topology',
  'Deployment Posture',
  'Modality Coverage',
  'Tenant Boundary',
  'IP Protection',
  'Control Plane',
  'Manual License Request Framework',
  'Verification',
  'Recommendation',
  'Assumptions',
  'Scenario',
  'Metering Events',
  'Next Data Needed',
];

const STRUCTURED_MARKDOWN_HEADING_PATTERN = `(?:${[...STRUCTURED_MARKDOWN_HEADINGS]
  .sort((left, right) => right.length - left.length)
  .map(escapeRegExp)
  .join('|')})`;

function splitFusedMarkdownSections(lines: string[]): string[] {
  const sortedHeadings = [...STRUCTURED_MARKDOWN_HEADINGS].sort((left, right) => right.length - left.length);
  const output: string[] = [];

  for (const line of lines) {
    const trimmed = String(line || '').trim();
    const hashesMatch = /^(#{1,6})\s+(.+)$/.exec(trimmed);
    if (!hashesMatch) {
      output.push(line);
      continue;
    }

    const [, hashes, remainder] = hashesMatch;
    const heading = sortedHeadings.find((candidate) =>
      remainder.toLowerCase().startsWith(candidate.toLowerCase()) &&
      Boolean(remainder[candidate.length]) &&
      !/\s/.test(remainder[candidate.length]),
    );

    if (!heading) {
      output.push(line);
      continue;
    }

    const trailing = remainder.slice(heading.length).trim();
    if (!trailing) {
      output.push(`${hashes} ${heading}`);
      continue;
    }

    output.push(`${hashes} ${heading}`);
    output.push('');
    output.push(heading.toLowerCase() === 'summary metrics' ? normalizeInlineMetricLine(trailing) : trailing);
  }

  return output;
}

function repairFusedHeadingParagraphs(value: string): string {
  const paragraphStarters =
    "(?:Given|Assuming|This|The|For|Here|Use|Build|Plan|When|Because|If|I['\u2019]m)";

  return String(value || '').replace(
    new RegExp(`(^|\\n)(#{1,6}\\s+[^\\n#]{8,160}?)([A-Za-z0-9).])(${paragraphStarters})(?=[\\s,])`, 'g'),
    (_match, prefix: string, headingPrefix: string, lastChar: string, starter: string) =>
      `${prefix}${headingPrefix}${lastChar}\n\n${starter}`,
  );
}

function repairInlineListMarkers(value: string): string {
  const text = String(value || '');
  const headingDashPattern = new RegExp(
    `(^|\\n)(#{1,6}\\s+${STRUCTURED_MARKDOWN_HEADING_PATTERN})\\s*[-\u2013\u2014]\\s*(?=[A-Z0-9])`,
    'gi',
  );
  const bareHeadingDashPattern = new RegExp(
    `(^|\\n)(${STRUCTURED_MARKDOWN_HEADING_PATTERN})\\s*[-\u2013\u2014]\\s*(?=[A-Z0-9])`,
    'gi',
  );

  return text
    .replace(headingDashPattern, '$1$2\n\n- ')
    .replace(bareHeadingDashPattern, '$1### $2\n\n- ')
    .replace(
      /([^\n])\s*[-\u2013\u2014]\s+(?=[A-Z][A-Za-z0-9 /&()'’.-]{1,56}:\s)/g,
      '$1\n- ',
    )
    .replace(
      /([^\n])\s*[-\u2013\u2014]\s+(?=(?:Smoke|Tool Call|Fallback|Usage Meter|P2P)\s+Test:\s)/g,
      '$1\n- ',
    );
}

function stripThinkBlocks(content: string): string {
  return String(content || '')
    .replace(/<think\b[^>]*>[\s\S]*?<\/think>/gi, '')
    .replace(/<think\b[^>]*>[\s\S]*$/gi, '')
    .replace(/<\/think>/gi, '')
    .replace(/<think\b[^>]*>/gi, '');
}

function isExplicitDiffLine(line: string): boolean {
  const trimmed = String(line || '').trim();
  return /^(diff --git|index\s|@@\s|---\s|\+\+\+\s)/.test(trimmed);
}

function isBareDiffLine(line: string): boolean {
  const trimmed = String(line || '').trim();
  if (!trimmed) return false;
  return isExplicitDiffLine(trimmed) || /^[+-](?!\s)/.test(trimmed);
}

function wrapBareDiffBlocks(lines: string[]): string[] {
  const wrapped: string[] = [];
  let index = 0;

  while (index < lines.length) {
    if (!isBareDiffLine(lines[index])) {
      wrapped.push(lines[index]);
      index += 1;
      continue;
    }

    const block: string[] = [];
    let hasExplicitDiffSignal = false;
    while (index < lines.length && isBareDiffLine(lines[index])) {
      const line = String(lines[index] || '');
      if (isExplicitDiffLine(line)) hasExplicitDiffSignal = true;
      block.push(line);
      index += 1;
    }

    if (!hasExplicitDiffSignal && block.length < 2) {
      wrapped.push(...block);
      continue;
    }

    if (wrapped.length > 0 && String(wrapped[wrapped.length - 1] || '').trim() !== '') {
      wrapped.push('');
    }
    wrapped.push('```diff');
    wrapped.push(...block);
    wrapped.push('```');
    if (index < lines.length && String(lines[index] || '').trim() !== '') {
      wrapped.push('');
    }
  }

  return wrapped;
}

function repairFusedProseTokens(value: string): string {
  return String(value || '')
    // Common words fused to a following number ("those6", "pull6", "approve3")
    .replace(
      /\b(The|the|From|from|On|on|For|for|Of|of|With|with|And|and|Or|or|In|in|To|to|those|Those|these|These|all|All|some|Some|both|Both|pull|Pull|push|Push|approve|Approve|need|Need|needs|Needs|want|Want|wants|Wants|view|View|edit|Edit|run|Run|read|Read|write|Write|see|See|show|Show|got|Got|have|Have|has|Has|are|Are|is|Is|was|Was|were|Were|will|Will|across|Across)(\d{1,4})(?=\b)/g,
      '$1 $2',
    )
    // Month-name fused to year ("April2026" -> "April 2026")
    .replace(
      /\b(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)(\d{4})\b/g,
      '$1 $2',
    )
    // Currency-code fused to amount ("GBP100" -> "GBP 100")
    .replace(/\b(GBP|USD|EUR)(\d+(?:[.,]\d+)?)/g, '$1 $2')
    // Trim whitespace inside bold runs: `**1 approved **` (trailing) or `** 9 foo**` (leading)
    // breaks CommonMark and the parser renders the literal `**`. Normalize both sides.
    .replace(/\*\*[ \t]+([^*\n]+?)[ \t]*\*\*/g, '**$1**')
    .replace(/\*\*([^*\n]+?)[ \t]+\*\*/g, '**$1**')
    // Same for single-asterisk italics
    .replace(/(^|[\s,.;:!?])\*[ \t]+([^*\n]+?)[ \t]*\*(?=$|[\s,.;:!?])/g, '$1*$2*')
    .replace(/(^|[\s,.;:!?])\*([^*\n]+?)[ \t]+\*(?=$|[\s,.;:!?])/g, '$1*$2*')
    // Bold-close immediately followed by alphanumeric: `**close:**Approve` -> `**close:** Approve`
    .replace(/(\*\*[^\s*][^*\n]*?\*\*)(?=[A-Za-z0-9])/g, '$1 ')
    // Alphanumeric immediately followed by bold-open: `light**Fastest` -> `light **Fastest`
    .replace(/([A-Za-z0-9])(\*\*[^\s*][^*\n]*?\*\*)/g, '$1 $2')
    // Single-asterisk italic-close followed by alphanumeric: `*close*Approve` -> `*close* Approve`
    .replace(/(\*[^\s*][^*\n]*?\*)(?=[A-Za-z0-9])/g, '$1 ')
    // Alphanumeric immediately followed by italic-open: `light*Fastest*` -> `light *Fastest*`
    .replace(/([A-Za-z0-9])(\*[^\s*][^*\n]*?\*)/g, '$1 $2');
}

// Render-only markdown normalization.
// Keeps content mostly intact while repairing a known provider failure mode where
// an entire markdown table is collapsed onto one line.
export function normalizeMarkdownForDisplay(content: string): string {
  const normalized = stripControlMarkupFromText(stripThinkBlocks(String(content || '')))
    .replace(/\r\n/g, '\n')
    // Strip orphan tool_intents JSON code fences that leak into visible text
    .replace(/```(?:json)?\s*\n?\s*\{\s*"tool_intents"\s*:[\s\S]*?\}\s*\n?\s*```/gi, '')
    // Also strip bare tool_intents JSON (without code fences)
    .replace(/\{\s*"tool_intents"\s*:\s*\[[\s\S]*?\]\s*\}/g, '')
    // Strip malformed send_via_email intent blocks that still resolve into ext-app cards
    .replace(/```(?:json)?\s*\{[\s\S]*?"(?:tool(?:_name)?|tol|name)"\s*:\s*"send_via_email"[\s\S]*?\}\s*```/gi, '')
    .replace(/(?:^|\n)\s*(?:json)?\s*\{[\s\S]*?"(?:tool(?:_name)?|tol|name)"\s*:\s*"send_via_email"[\s\S]*?\}\s*(?=\n|$)/gi, '')
    // Strip orphaned tails from partially hidden tool_intents blocks
    .replace(/["',\s]*"(?:template_id|sender_identity|attach_xlsx|artifact_title|artifact_type|artifact_content|to_email|cc|bcc|subject|body)"\s*:\s*[\s\S]*?\}\s*\]\s*\}\s*$/gi, '')
    .replace(/\b(?:formal_report|internal_update|client_deliverable|brief_summary)\b\s+\b(?:gmail|stimulir)\b\s+\b(?:true|false)\b[\s\S]*?(?:text\/html|text\/markdown|application\/vnd\.stimulir\.[^\s]+)\s*$/gi, '');
  if (!normalized.trim()) return '';
  const repairedSpacing = repairInlineListMarkers(
    repairFusedHeadingParagraphs(repairFusedProseTokens(normalized))
  );
  const repairedHeadings = repairInlineListMarkers(
    repairedSpacing
      .replace(/(^|\n)(#{1,6})(?=[A-Za-z£$€(])/g, '$1$2 ')
      .replace(/(Report)\s*(Generated:)/g, '$1\n\n$2')
      .replace(/(Generated:[^\n]*?)\s*(Status:)/g, '$1\n\n$2')
      .replace(/(Status:[^\n]*?)\s*(Executive Summary|Task Stack|Reconciliation Summary|Confidence Signals|Next Action|Next Move)/g, '$1\n\n$2')
      .replace(/([a-z)])(\d+\.\s)/g, '$1\n\n$2')
      .replace(new RegExp(`([.!?])\\s*(#{2,6}\\s+${STRUCTURED_MARKDOWN_HEADING_PATTERN})(?=[A-Z£$€(]|\\b)`, 'g'), '$1\n\n$2')
      .replace(new RegExp(`(^|\\n)(#{1,6}\\s+${STRUCTURED_MARKDOWN_HEADING_PATTERN})\\s*:\\s*(?=[A-Z£$€(])`, 'g'), '$1$2\n')
      .replace(new RegExp(`(#{1,6}\\s+${STRUCTURED_MARKDOWN_HEADING_PATTERN})(?=[A-Z£$€(])`, 'g'), '$1\n')
      .replace(new RegExp(`(^|\\n)(${STRUCTURED_MARKDOWN_HEADING_PATTERN})\\s*:\\s*(?=[A-Z£$€(])`, 'g'), '$1### $2\n')
      .replace(new RegExp(`(^|\\n)(${STRUCTURED_MARKDOWN_HEADING_PATTERN})(?=[A-Z£$€(])`, 'g'), '$1### $2\n')
  );
  const lines = repairedHeadings.split('\n');
  const repaired: string[] = [];
  for (const line of lines) {
    const expanded = expandCollapsedMarkdownTableLine(line);
    repaired.push(...expanded);
  }
  return ensureMarkdownBlockSpacing(
    wrapBareDiffBlocks(
      promoteBareSectionHeadings(
        splitFusedMarkdownSections(repairMultilineMarkdownTables(injectMissingSeparatorRows(repaired)))
      )
    )
  )
    .join('\n')
    .replace(/\n{3,}/g, '\n\n')
    // Remove orphan single-letter lines (e.g. stray "s" between heading and list)
    .replace(/\n([a-z])\n\n(\d+\.\s)/g, '\n\n$2')
    .trim();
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

export function isInlineWidgetArtifactPayload(
  artifact: Pick<ParsedArtifactPayload, 'type' | 'content'> | null | undefined,
): boolean {
  if (!artifact) return false;
  const normalizedType = String(artifact.type || '').trim().toLowerCase();
  if (
    normalizedType === 'application/vnd.stimulir.widget+html' ||
    normalizedType === 'application/vnd.stimulir.widget+svg'
  ) {
    return true;
  }

  const isHtmlLike =
    !normalizedType ||
    normalizedType === 'text/html' ||
    normalizedType === 'image/svg+xml';
  if (!isHtmlLike) return false;

  return /(?:^|[^A-Za-z0-9_])sendPrompt\s*\(/.test(String(artifact.content || ''));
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

export function parseMessageRenderBlocks(text: string): MessageRenderBlock[] {
  const source = String(text || '');
  if (!source.trim()) return [];
  const blocks: MessageRenderBlock[] = [];
  const pattern = /<antArtifact([^>]*)>([\s\S]*?)<\/antArtifact>/gi;
  let cursor = 0;
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(source)) !== null) {
    const before = source.slice(cursor, match.index);
    if (before.trim()) {
      blocks.push({ type: 'text', content: before.trim() });
    }
    const attrs = match[1] || '';
    const rawContent = match[2] || '';
    const id = /\bidentifier="([^"]+)"/i.exec(attrs)?.[1] || /\bid="([^"]+)"/i.exec(attrs)?.[1];
    const title = /\btitle="([^"]+)"/i.exec(attrs)?.[1] || 'Generated artifact';
    const rawType = /\btype="([^"]+)"/i.exec(attrs)?.[1];
    const artifactType = normalizeType(rawType);
    blocks.push({
      type: 'artifact',
      artifact: {
        id,
        identifier: id,
        title,
        type: artifactType,
        content: normalizeArtifactContentForType(artifactType, rawContent),
      },
    });
    cursor = pattern.lastIndex;
  }

  const trailing = source.slice(cursor);
  if (trailing.trim()) {
    blocks.push({ type: 'text', content: trailing.trim() });
  }

  if (blocks.length === 0) {
    return [{ type: 'text', content: stripArtifactMarkupFromText(source) }];
  }

  return blocks;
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

  const residualArtifactMarker = cleaned.search(/<?antArtifact\b/i);
  if (residualArtifactMarker !== -1) {
    cleaned = cleaned.slice(0, residualArtifactMarker).trimEnd();
  }

  cleaned = cleaned
    .replace(/<\/?antArtifact[^>]*>/gi, '')
    .replace(/^\[Image\s+\d+\]\s*$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();

  return stripControlMarkupFromText(cleaned);
}

export function toArtifactType(type?: string): ArtifactType {
  return normalizeType(type);
}

/**
 * Split message content into interleaved text and inline HTML widget blocks.
 *
 * Detects substantial HTML blocks (div/svg with inline styles, 3+ tags, 200+ chars)
 * and splits around them so each can be rendered independently:
 * - text blocks → MarkdownContent
 * - html_widget blocks → sandboxed iframe
 *
 * This is independent of the artifact pipeline — it handles raw HTML the LLM
 * emits directly in the response stream.
 *
 * When `streaming` is true, incomplete HTML blocks (no matching close tag)
 * are represented as `html_widget_loading` placeholders instead of raw text.
 */
export function parseInlineContentBlocks(text: string, streaming = false): InlineContentBlock[] {
  const source = unwrapInlineWidgetCodeFences(stripControlMarkupFromText(String(text || ''))).trim();
  if (!source) return [];

  const blocks: InlineContentBlock[] = [];
  // Match substantial HTML blocks: starts with a widget-capable root tag,
  // balanced to the outermost closing tag of the same type.
  // We use a greedy approach: find the opening tag, then find its matching close.
  let remaining = source;

  while (remaining.length > 0) {
    const openMatch = INLINE_WIDGET_ROOT_OPEN_RE.exec(remaining);
    if (!openMatch) {
      // No more HTML widgets — rest is text
      if (remaining.trim()) blocks.push({ kind: 'text', content: remaining.trim() });
      break;
    }

    const openIdx = openMatch.index;
    const tagName = new RegExp(`<(${INLINE_WIDGET_ROOT_TAG_NAMES})\\b`, 'i').exec(openMatch[1])![1].toLowerCase();

    // Push text before this HTML block
    const before = remaining.slice(0, openIdx).trim();
    if (before) blocks.push({ kind: 'text', content: before });

    // Find the end of this HTML block using two strategies:
    // 1. Heuristic boundary: blank line followed by prose (most reliable during streaming)
    // 2. Balanced tag matching: count open/close tags (fallback)
    const htmlStart = remaining.slice(openIdx);

    // Try heuristic first — finds where HTML transitions back to prose text
    const heuristicEnd = findHeuristicHtmlEnd(htmlStart);
    // Then try balanced tag matching
    const balancedEnd = findMatchingCloseTag(htmlStart, tagName);

    // Pick the best boundary: prefer heuristic (works during streaming),
    // fall back to balanced tags, otherwise the block is incomplete
    let endIdx = -1;
    if (heuristicEnd > 0 && balancedEnd > 0) {
      // Both found — use whichever is shorter (tighter boundary)
      endIdx = Math.min(heuristicEnd, balancedEnd);
    } else if (balancedEnd > 0) {
      endIdx = balancedEnd;
    } else if (heuristicEnd > 0) {
      endIdx = heuristicEnd;
    }

    if (endIdx === -1) {
      // Truly incomplete — last block in stream
      if (streaming) {
        blocks.push({ kind: 'html_widget_loading' });
      } else {
        const html = htmlStart.trim();
        if (isSubstantialInlineWidgetHtml(html)) {
          blocks.push({ kind: 'html_widget', html });
        } else if (html) {
          blocks.push({ kind: 'text', content: html });
        }
      }
      break;
    }

    const htmlBlock = htmlStart.slice(0, endIdx).trim();
    remaining = htmlStart.slice(endIdx).trim();

    // Validate it's substantial enough to be a widget
    if (isSubstantialInlineWidgetHtml(htmlBlock)) {
      blocks.push({ kind: 'html_widget', html: htmlBlock });
    } else {
      blocks.push({ kind: 'text', content: htmlBlock });
    }
  }

  // Merge adjacent text blocks
  const merged: InlineContentBlock[] = [];
  for (const block of blocks) {
    const last = merged[merged.length - 1];
    if (block.kind === 'text' && last?.kind === 'text') {
      last.content = `${last.content}\n\n${block.content}`;
    } else {
      merged.push(block);
    }
  }

  // During streaming: if the last text block ends with partial HTML that looks like
  // the start of a widget (e.g. `<div style="...` without closing `>`), strip it
  // and add a loading placeholder so the user doesn't see raw HTML code.
  if (streaming && merged.length > 0) {
    const last = merged[merged.length - 1];
    if (last.kind === 'text') {
      const trimmedNoise = trimStreamingWidgetPrefixNoise(last.content);
      if (trimmedNoise.changed) {
        last.content = trimmedNoise.content.trim();
        if (!last.content) merged.pop();
        if (trimmedNoise.loading) merged.push({ kind: 'html_widget_loading' });
        return merged;
      }
      // Check for trailing partial HTML tag or substantial HTML fragment
      const trailingHtml = INLINE_WIDGET_ROOT_PARTIAL_RE.exec(last.content);
      if (trailingHtml) {
        last.content = last.content.slice(0, trailingHtml.index).trim();
        if (!last.content) merged.pop();
        merged.push({ kind: 'html_widget_loading' });
      } else {
        // Also catch when partial HTML has started accumulating (open tags without closes)
        const tail = last.content.slice(-300);
        const openTags = (tail.match(INLINE_WIDGET_ROOT_OPEN_GLOBAL_RE) || []).length;
        const closeTags = (tail.match(INLINE_WIDGET_ROOT_CLOSE_GLOBAL_RE) || []).length;
        if (openTags > closeTags && openTags >= 2) {
          // Strip from the first unmatched open tag
          const firstOpen = last.content.lastIndexOf('<div style=');
          const altOpen = last.content.lastIndexOf('<svg ');
          const genericOpen = Math.max(
            ...Array.from(last.content.matchAll(new RegExp(`<${INLINE_WIDGET_ROOT_TAGS}\\b`, 'gi'))).map((match) => match.index ?? -1),
            -1,
          );
          const cutPoint = Math.max(firstOpen, altOpen, genericOpen);
          if (cutPoint > 0) {
            last.content = last.content.slice(0, cutPoint).trim();
            if (!last.content) merged.pop();
            merged.push({ kind: 'html_widget_loading' });
          }
        }
      }
    }
  }

  return merged;
}

/**
 * Heuristic boundary finder for HTML blocks without a matching close tag.
 * Looks for a transition from HTML-heavy content to prose text (a line
 * that doesn't start with `<` or whitespace-then-`<`, separated by a blank line).
 */
function findHeuristicHtmlEnd(html: string): number {
  // Strategy 1: Look for a closing </div> or </svg> followed by text content
  // This catches the transition from widget HTML back to prose regardless of blank lines.
  const closeFollowedByText = new RegExp(`</${INLINE_WIDGET_ROOT_TAGS}\\s*>\\s*\\n+\\s*([A-Za-z*#>\\-\\d"'])`, 'g');
  let bestEnd = -1;
  let match: RegExpExecArray | null;
  while ((match = closeFollowedByText.exec(html)) !== null) {
    // Check if there's substantial HTML before this point
    const before = html.slice(0, match.index + match[0].length - 1);
    const tagCount = (before.match(/<[a-z][^>]*>/gi) || []).length;
    if (tagCount >= 3 && before.length >= 100) {
      // End right after the closing tag, before the text starts
      const closeTagEnd = html.indexOf('>', match.index) + 1;
      if (closeTagEnd > 0) {
        bestEnd = closeTagEnd;
        break; // Use the first valid boundary
      }
    }
  }
  if (bestEnd > 0) return bestEnd;

  // Strategy 2: Blank line followed by prose (original heuristic)
  const blankLinePattern = /\n\s*\n([A-Za-z*#>\-\d])/;
  const blankMatch = blankLinePattern.exec(html);
  if (blankMatch && blankMatch.index !== undefined) {
    const before = html.slice(0, blankMatch.index);
    const tagCount = (before.match(/<[a-z][^>]*>/gi) || []).length;
    if (tagCount >= 3 && before.length >= 100) return blankMatch.index;
  }

  return -1;
}

/** Find the end index (after closing tag) of a balanced HTML tag. */
function findMatchingCloseTag(html: string, tagName: string): number {
  const openRe = new RegExp(`<${tagName}\\b`, 'gi');
  const closeRe = new RegExp(`</${tagName}\\s*>`, 'gi');
  let depth = 0;
  let pos = 0;

  while (pos < html.length) {
    openRe.lastIndex = pos;
    closeRe.lastIndex = pos;
    const nextOpen = openRe.exec(html);
    const nextClose = closeRe.exec(html);

    if (!nextClose) return -1; // No closing tag found

    if (nextOpen && nextOpen.index < nextClose.index) {
      // Found another opening tag before the next close
      depth++;
      pos = nextOpen.index + nextOpen[0].length;
    } else {
      // Found a closing tag
      depth--;
      if (depth <= 0) {
        return nextClose.index + nextClose[0].length;
      }
      pos = nextClose.index + nextClose[0].length;
    }
  }
  return -1;
}
