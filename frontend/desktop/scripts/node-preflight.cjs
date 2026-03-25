const MIN_NODE_MAJOR = 18;
const RECOMMENDED_NODE = '22';

function main() {
  const major = Number(process.versions.node.split('.')[0] || 0);

  if (major >= MIN_NODE_MAJOR) {
    return;
  }

  // eslint-disable-next-line no-console
  console.error(
    [
      `Node ${MIN_NODE_MAJOR}+ is required for frontend/desktop (Vite + TypeScript + Electron tooling).`,
      `Current Node: ${process.version}`,
      '',
      'Fix:',
      '  1) export NVM_DIR="$HOME/.nvm"',
      '  2) [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"',
      `  3) nvm install ${RECOMMENDED_NODE} && nvm use ${RECOMMENDED_NODE}`,
      '  4) node -v',
    ].join('\n')
  );

  process.exit(1);
}

main();
