import React from "react";
import { SkeletonBlock } from "./InternalStates";

export interface KpiCardProps {
  readonly label: string;
  /** Caller-supplied formatted value only; KpiCard never computes or fabricates metrics. */
  readonly value: React.ReactNode;
  readonly helperText?: string;
  readonly badge?: React.ReactNode;
  readonly isLoading?: boolean;
}

export const KpiCard: React.FC<KpiCardProps> = ({
  label,
  value,
  helperText,
  badge,
  isLoading = false,
}) => (
  <article className="mip-ui-kpi-card" aria-busy={isLoading || undefined}>
    <div className="mip-ui-kpi-header">
      <span className="mip-ui-kpi-label">{label}</span>
      {badge}
    </div>
    {isLoading ? (
      <SkeletonBlock height="28px" width="60%" />
    ) : (
      <div className="mip-ui-kpi-value">{value}</div>
    )}
    {helperText && <div className="mip-ui-kpi-helper">{helperText}</div>}
  </article>
);

