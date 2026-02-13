import { describe, expect, it } from 'vitest';
import { parseArtifactsFromText, stripArtifactMarkupFromText, toArtifactType } from './parser';

describe('artifact parser', () => {
  it('extracts antArtifact blocks', () => {
    const text = `hello\n<antArtifact identifier="jan-report" title="Jan Report" type="text/markdown"># Report\nline</antArtifact>\nbye`;
    const parsed = parseArtifactsFromText(text);

    expect(parsed).toHaveLength(1);
    expect(parsed[0].identifier).toBe('jan-report');
    expect(parsed[0].title).toBe('Jan Report');
    expect(parsed[0].type).toBe('text/markdown');
    expect(parsed[0].content).toContain('# Report');
  });

  it('returns empty array when no artifacts', () => {
    expect(parseArtifactsFromText('plain response')).toEqual([]);
  });

  it('extracts antArtifact blocks case-insensitively', () => {
    const text = `hello\n<antartifact identifier="jan-report" title="Jan Report" type="text/markdown"># Report</antartifact>\nbye`;
    const parsed = parseArtifactsFromText(text);
    expect(parsed).toHaveLength(1);
    expect(parsed[0].identifier).toBe('jan-report');
  });

  it('normalizes unknown types to markdown', () => {
    expect(toArtifactType('application/unknown')).toBe('text/markdown');
    expect(toArtifactType('application/vnd.ant.react')).toBe('application/vnd.ant.react');
  });

  it('strips complete artifact markup from visible content', () => {
    const text = `Intro\n<antArtifact identifier="a1" type="text/markdown" title="T"># hello</antArtifact>\nTail`;
    expect(stripArtifactMarkupFromText(text)).toBe('Intro\n\nTail');
  });

  it('strips incomplete artifact markup while streaming', () => {
    const text = 'Working...\n<antArtifact identifier="a1" type="text/markdown"';
    expect(stripArtifactMarkupFromText(text)).toBe('Working...');
  });

  it('strips partial < prefixes while streaming', () => {
    const prefixes = ['<', '<a', '<an', '<ant', '<antA', '</', '</a', '</an', '</ant', '</antA'];
    for (const prefix of prefixes) {
      expect(stripArtifactMarkupFromText(`Working...\n${prefix}`)).toBe('Working...');
    }
  });
});
