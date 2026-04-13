import { useQuery } from '@tanstack/react-query'
import apiClient from '@/lib/api/client'
import type { HybriePeer } from '@/components/topology/types'

interface PeersResponse {
  peers: HybriePeer[]
  p2p_enabled: boolean
}

async function fetchPeers(): Promise<PeersResponse> {
  const { data } = await apiClient.get<PeersResponse>('/api/v1/devices/hybrie/peers')
  return data
}

export function usePeerTopology(enabled: boolean) {
  const query = useQuery({
    queryKey: ['hybrie', 'peers'],
    queryFn: fetchPeers,
    enabled,
    refetchInterval: enabled ? 10_000 : false,
    staleTime: 5_000,
    retry: 1,
  })

  return {
    peers: query.data?.peers ?? [],
    p2pEnabled: query.data?.p2p_enabled ?? false,
    isLoading: query.isLoading,
    error: query.error,
  }
}
