export type OpsDomain = 'finance' | 'engineering' | 'growth' | 'legal';

export type IntendedToolTag =
  | 'linear'
  | 'github'
  | 'notion'
  | 'google_workspace'
  | 'accounting'
  | 'developer_worker'
  | 'radar'
  | 'research'
  | 'leads'
  | 'experiment_lab'
  | 'companies_house';

export function getToolsIntendedForOpsDomain(opsDomain: OpsDomain): IntendedToolTag[] {
  if (opsDomain === 'engineering') {
    return ['linear', 'github', 'notion', 'google_workspace', 'developer_worker'];
  }
  if (opsDomain === 'growth') {
    return ['radar', 'research', 'leads', 'experiment_lab', 'developer_worker', 'notion', 'google_workspace'];
  }
  if (opsDomain === 'legal') {
    return ['companies_house', 'notion', 'google_workspace', 'developer_worker'];
  }
  return ['accounting', 'notion', 'google_workspace', 'developer_worker'];
}
