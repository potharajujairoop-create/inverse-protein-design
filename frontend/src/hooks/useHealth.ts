import { useQuery } from '@tanstack/react-query';
import apiClient from '@/lib/apiClient';
import { SystemHealthResponse } from '@/types/health';

/**
 * Fetch health status from backend GET /health
 */
export async function fetchHealth(): Promise<SystemHealthResponse> {
  const response = await apiClient.get<SystemHealthResponse>('/health');
  return response.data;
}

/**
 * Hook to poll or query backend connectivity and service version
 */
export function useHealth(refetchInterval: number = 30000) {
  return useQuery<SystemHealthResponse, Error>({
    queryKey: ['system-health'],
    queryFn: fetchHealth,
    refetchInterval,
    retry: 1,
  });
}
