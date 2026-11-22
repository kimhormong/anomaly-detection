export interface TrendConfigInput {
  ma_window: number;
  roc_window: number;
  warning_threshold: number;
  critical_threshold: number;
  degrading_roc_threshold: number;
  enabled: boolean;
}
export interface TrendConfig extends TrendConfigInput {
  device_id: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface ApplyAllTrendResult {
  default_config: TrendConfig;
  applied_devices: number;
}
