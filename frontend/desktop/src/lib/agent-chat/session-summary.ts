export interface SessionSummaryResult {
  title: string;
  summary: string;
}

function clean(text: string): string {
  return (text || '')
    .replace(/`+/g, '')
    .replace(/\*\*|__/g, '')
    .replace(/\*|_/g, '')
    .replace(/^#+\s+/g, '')
    .replace(/\[(.*?)\]\([^)]*\)/g, '$1')
    .replace(/\s+/g, ' ')
    .trim();
}

export function buildFallbackSessionSummary(userContent: string, assistantContent: string): SessionSummaryResult {
  const baseTitle = clean(userContent).slice(0, 48);
  const title = baseTitle.length < clean(userContent).length ? `${baseTitle}...` : baseTitle || 'New conversation';

  const userPart = clean(userContent).slice(0, 90);
  const assistantPart = clean(assistantContent).slice(0, 120);
  const summary = `User asked: ${userPart}${userPart.length === 90 ? '...' : ''} Agent: ${assistantPart}${assistantPart.length === 120 ? '...' : ''}`;

  return { title, summary };
}

export function parseSessionSummaryResponse(
  raw: string | undefined,
  userContent: string,
  assistantContent: string,
): SessionSummaryResult {
  if (!raw) return buildFallbackSessionSummary(userContent, assistantContent);

  const text = raw.trim().replace(/^```json\s*|```$/g, '').trim();
  try {
    const parsed = JSON.parse(text) as Partial<SessionSummaryResult>;
    const fallback = buildFallbackSessionSummary(userContent, assistantContent);
    return {
      title: clean(parsed.title || fallback.title).slice(0, 50) || fallback.title,
      summary: clean(parsed.summary || fallback.summary).slice(0, 180) || fallback.summary,
    };
  } catch {
    return buildFallbackSessionSummary(userContent, assistantContent);
  }
}
