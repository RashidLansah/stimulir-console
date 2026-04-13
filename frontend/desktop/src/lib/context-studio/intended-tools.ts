export type OpsDomain = 'finance' | 'engineering' | 'growth';

export type IntendedToolTag =
  | 'linear'
  | 'github'
  | 'notion'
  | 'google_workspace'
  | 'accounting'
  | 'developer_worker'
  | 'radar'
  | 'leads'
  | 'experiment_lab';

export function getToolsIntendedForOpsDomain(opsDomain: OpsDomain): IntendedToolTag[] {
  if (opsDomain === 'engineering') {
    return ['linear', 'github', 'notion', 'google_workspace', 'developer_worker'];
  }
  if (opsDomain === 'growth') {
    return ['radar', 'leads', 'experiment_lab', 'developer_worker', 'notion', 'google_workspace'];
  }
  return ['accounting', 'notion', 'google_workspace', 'developer_worker'];
}
