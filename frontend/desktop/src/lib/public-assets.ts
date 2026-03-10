export function publicAssetPath(assetPath: string): string {
  const normalizedAssetPath = assetPath.replace(/^\/+/, '');
  const base = (import.meta.env.BASE_URL || '/').replace(/\/?$/, '/');
  return `${base}${normalizedAssetPath}`;
}
