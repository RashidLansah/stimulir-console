import { useMemo } from 'react';

interface ReactArtifactSandboxProps {
  code: string;
  title: string;
}

function buildSandboxDoc(code: string, title: string): string {
  const safeCode = JSON.stringify(code);
  const safeTitle = JSON.stringify(title);

  return `<!doctype html>
<html>
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>${title}</title>
    <style>
      html, body, #root { margin: 0; padding: 0; width: 100%; height: 100%; background: #fff; color: #111827; font-family: Manrope, system-ui, sans-serif; }
      .error { white-space: pre-wrap; padding: 12px; color: #b91c1c; font-size: 12px; }
      .hint { color: #6b7280; font-size: 12px; padding: 12px; border-top: 1px solid #e5e7eb; }
    </style>
  </head>
  <body>
    <div id="root"></div>
    <div class="hint">Sandboxed artifact runner</div>
    <script type="module">
      import React from 'https://esm.sh/react@19.2.0';
      import ReactDOM from 'https://esm.sh/react-dom@19.2.0/client';
      import { Runner } from 'https://esm.sh/react-runner@1.0.0';

      const rootEl = document.getElementById('root');
      const root = ReactDOM.createRoot(rootEl);
      const code = ${safeCode};
      const artifactTitle = ${safeTitle};

      const scope = {
        React,
      };

      function App() {
        return React.createElement(
          'div',
          { style: { height: '100%', display: 'flex', flexDirection: 'column' } },
          React.createElement('div', { style: { fontSize: 12, color: '#6b7280', padding: '10px 12px', borderBottom: '1px solid #e5e7eb' } }, artifactTitle),
          React.createElement('div', { style: { flex: 1, overflow: 'auto', padding: 12 } }, React.createElement(Runner, { code, scope }))
        );
      }

      try {
        root.render(React.createElement(App));
      } catch (err) {
        root.render(React.createElement('pre', { className: 'error' }, String(err)));
      }

      window.addEventListener('error', (event) => {
        root.render(React.createElement('pre', { className: 'error' }, String(event.error || event.message)));
      });
    </script>
  </body>
</html>`;
}

export function ReactArtifactSandbox({ code, title }: ReactArtifactSandboxProps) {
  const srcDoc = useMemo(() => buildSandboxDoc(code, title), [code, title]);

  return (
    <iframe
      title={title}
      sandbox="allow-scripts"
      referrerPolicy="no-referrer"
      className="h-full min-h-0 w-full rounded-lg border border-border bg-white"
      srcDoc={srcDoc}
    />
  );
}
