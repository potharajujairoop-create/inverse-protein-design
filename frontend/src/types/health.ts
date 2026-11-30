/**
 * System Health Check response schema matching backend GET /health
 */
export interface SystemHealthResponse {
  status: 'ok' | string;
  service: string;
  version: string;
}

export interface HealthState {
  isConnected: boolean;
  isChecking: boolean;
  error?: string;
  data?: SystemHealthResponse;
  checkedAt?: Date;
}
