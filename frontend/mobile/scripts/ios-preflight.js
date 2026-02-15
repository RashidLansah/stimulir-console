const { execSync } = require('child_process');

function run(cmd) {
  return execSync(cmd, { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim();
}

function main() {
  if (process.platform !== 'darwin') return;

  let devDir = '';
  try {
    devDir = run('xcode-select -p');
  } catch {
    // ignore
  }

  if (devDir && devDir.includes('/CommandLineTools')) {
    // eslint-disable-next-line no-console
    console.error(
      [
        'iOS build tools not configured: xcode-select points at Command Line Tools.',
        'CocoaPods needs the iPhoneOS SDK (Xcode).',
        '',
        'Fix:',
        '  1) Install Xcode (Applications/Xcode.app)',
        '  2) sudo xcode-select -s /Applications/Xcode.app/Contents/Developer',
        '  3) sudo xcodebuild -license accept',
        '',
        `Current: ${devDir}`,
      ].join('\n')
    );
    process.exit(1);
  }
}

main();
