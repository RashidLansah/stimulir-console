import { useMemo, useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { License } from '@/lib/api/licenses';

const HYBRIE_IMAGE_DEFAULT = 'ghcr.io/tosi-n/hybrie-server:0.1.41';

function buildDockerComposeSnippet(license: License, image: string): string {
  const lines: string[] = [
    'services:',
    '  hybrie:',
    `    image: ${image}`,
    '    environment:',
    '      HYBRIE_LICENSE: ${HYBRIE_LICENSE}',
    '      HYBRIE_API_KEY: ${HYBRIE_API_KEY}',
  ];

  if (license.inference_mode === 'byo_keys') {
    const providers = license.allowed_providers || [];
    if (providers.includes('openai')) {
      lines.push('      OPENAI_API_KEY: ${OPENAI_API_KEY}    # openai in allowed_providers');
    }
    if (providers.includes('anthropic')) {
      lines.push('      ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY}    # anthropic in allowed_providers');
    }
    if (providers.includes('gemini')) {
      lines.push('      GEMINI_API_KEY: ${GEMINI_API_KEY}    # gemini in allowed_providers');
    }
    if (providers.length === 0) {
      lines.push('      # No providers selected. Add OPENAI_API_KEY / ANTHROPIC_API_KEY / GEMINI_API_KEY');
      lines.push('      # for any provider you intend to enable.');
    }
  } else if (license.inference_mode === 'byo_cloud') {
    const cloudUrl = license.byo_cloud_base_url || '<your-private-cloud-url>';
    lines.push(`      HYBRIE_CLOUD_BASE_URL: ${cloudUrl}`);
    lines.push('      HYBRIE_CLOUD_API_KEY: ${HYBRIE_CLOUD_API_KEY}');
  } else if (license.inference_mode === 'hybrie_cloud') {
    lines.push('      # No additional config needed; license carries cloud_endpoint + routing_token.');
  }

  lines.push('    ports:');
  lines.push('      - "8001:8080"');
  return lines.join('\n');
}

function buildCosignSnippet(image: string): string {
  return [
    `cosign verify ${image} \\`,
    "  --certificate-identity-regexp '^https://github\\.com/tosi-n/hybrie/\\.github/workflows/release\\.yml@refs/tags/v.*$' \\",
    '  --certificate-oidc-issuer https://token.actions.githubusercontent.com',
  ].join('\n');
}

interface CodeBlockProps {
  title: string;
  language: string;
  code: string;
}

function CodeBlock({ title, language, code }: CodeBlockProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard) {
        await navigator.clipboard.writeText(code);
      }
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Best-effort copy.
    }
  };

  return (
    <div className="rounded-lg border border-border bg-card">
      <div className="flex items-center justify-between border-b border-border px-3 py-2">
        <div className="flex items-center gap-2 text-xs">
          <span className="font-semibold text-foreground">{title}</span>
          <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] uppercase text-muted-foreground">
            {language}
          </span>
        </div>
        <button
          type="button"
          onClick={handleCopy}
          className={cn(
            'inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-xs font-medium transition-colors',
            copied ? 'bg-primary text-primary-foreground border-primary' : 'bg-card text-foreground hover:bg-secondary'
          )}
        >
          {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre className="m-0 overflow-x-auto px-3 py-3 text-xs leading-relaxed">
        <code className="font-mono">{code}</code>
      </pre>
    </div>
  );
}

interface IntegrationSnippetProps {
  license: License;
  className?: string;
}

export function IntegrationSnippet({ license, className }: IntegrationSnippetProps) {
  const image = license.image_tag || HYBRIE_IMAGE_DEFAULT;
  const compose = useMemo(() => buildDockerComposeSnippet(license, image), [license, image]);
  const cosign = useMemo(() => buildCosignSnippet(image), [image]);

  return (
    <div className={cn('flex flex-col gap-3', className)}>
      <CodeBlock
        title={`docker-compose.yml (${license.inference_mode})`}
        language="yaml"
        code={compose}
      />
      <CodeBlock
        title="Verify the image signature"
        language="bash"
        code={cosign}
      />
      <p className="text-xs text-muted-foreground">
        Set <code className="font-mono">HYBRIE_LICENSE</code> to your JWT and <code className="font-mono">HYBRIE_API_KEY</code> to
        the api key shown on issuance. Keys are not stored anywhere on this page — copy now or rotate later.
      </p>
    </div>
  );
}

export default IntegrationSnippet;
