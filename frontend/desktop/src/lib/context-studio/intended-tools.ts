export type OpsDomain = 'finance' | 'engineering' | 'growth';

export type IntendedToolTag =
  | 'linear'
  | 'github'
  | 'notion'
  | 'accounting'
  | 'developer_worker'
  | 'radar'
  | 'leads'
  | 'experiment_lab';

export function getToolsIntendedForOpsDomain(opsDomain: OpsDomain): IntendedToolTag[] {
  if (opsDomain === 'engineering') {
    return ['linear', 'github', 'notion', 'developer_worker'];
  }
  if (opsDomain === 'growth') {
    return ['radar', 'leads', 'experiment_lab', 'developer_worker', 'notion'];
  }
  return ['accounting', 'notion', 'developer_worker'];
}
