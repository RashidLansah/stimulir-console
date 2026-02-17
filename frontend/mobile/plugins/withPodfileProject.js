/* eslint-disable @typescript-eslint/no-var-requires */
const { withDangerousMod } = require('@expo/config-plugins');
const fs = require('fs');
const path = require('path');

function pickXcodeprojName(iosRoot, preferredBaseName) {
  try {
    const entries = fs.readdirSync(iosRoot, { withFileTypes: true });
    const candidates = entries
      .filter((e) => e.isDirectory() && e.name.endsWith('.xcodeproj'))
      .map((e) => e.name)
      .filter((name) => !name.startsWith('Pods'));

    if (!candidates.length) return null;

    if (preferredBaseName) {
      const preferred = `${preferredBaseName}.xcodeproj`;
      const hit = candidates.find((n) => n === preferred);
      if (hit) return hit;
    }

    // Deterministic: sort and pick first.
    candidates.sort();
    return candidates[0];
  } catch {
    return null;
  }
}

function ensureProjectLine(src, xcodeprojName) {
  // Avoid duplicating.
  if (/^\s*project\s+['"][^'"]+\.xcodeproj['"]/m.test(src)) return src;

  // Insert after prepare_react_native_project! (stable anchor in Expo Podfile templates).
  const anchor = 'prepare_react_native_project!';
  const idx = src.indexOf(anchor);
  if (idx === -1) return src;

  const insertAt = idx + anchor.length;
  if (!xcodeprojName) return src;
  return `${src.slice(0, insertAt)}\n\nproject '${xcodeprojName}'\n${src.slice(insertAt)}`;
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

      const xcodeprojName = pickXcodeprojName(
        cfg.modRequest.platformProjectRoot,
        cfg.modRequest.projectName
      );

      const before = fs.readFileSync(podfilePath, 'utf8');
      const after = ensureProjectLine(before, xcodeprojName);
      if (after !== before) fs.writeFileSync(podfilePath, after);
      return cfg;
    },
  ]);
};
