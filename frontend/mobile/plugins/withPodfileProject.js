/* eslint-disable @typescript-eslint/no-var-requires */
const { withDangerousMod } = require('@expo/config-plugins');
const fs = require('fs');
const path = require('path');

function ensureProjectLine(src) {
  // Avoid duplicating.
  if (/^\s*project\s+['"][^'"]+\.xcodeproj['"]/m.test(src)) return src;

  // Insert after prepare_react_native_project! (stable anchor in Expo Podfile templates).
  const anchor = 'prepare_react_native_project!';
  const idx = src.indexOf(anchor);
  if (idx === -1) return src;

  const insertAt = idx + anchor.length;
  return `${src.slice(0, insertAt)}\n\nproject 'StimulirConsole.xcodeproj'\n${src.slice(insertAt)}`;
}

/**
 * Fixes occasional CocoaPods error:
 * "Could not automatically select an Xcode project. Specify one in your Podfile"
 */
module.exports = function withPodfileProject(config) {
  return withDangerousMod(config, [
    'ios',
    (cfg) => {
      const podfilePath = path.join(cfg.modRequest.platformProjectRoot, 'Podfile');
      if (!fs.existsSync(podfilePath)) return cfg;

      const before = fs.readFileSync(podfilePath, 'utf8');
      const after = ensureProjectLine(before);
      if (after !== before) fs.writeFileSync(podfilePath, after);
      return cfg;
    },
  ]);
};
