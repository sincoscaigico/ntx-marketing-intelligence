import React from "react";

export interface FilterBarProps {
  readonly ariaLabel?: string;
  readonly children: React.ReactNode;
  readonly actions?: React.ReactNode;
}

export const FilterBar: React.FC<FilterBarProps> = ({
  ariaLabel = "Bộ lọc dữ liệu",
  children,
  actions,
}) => (
  <section className="mip-ui-filter-bar" role="search" aria-label={ariaLabel}>
    <div className="mip-ui-filter-fields">{children}</div>
    {actions && <div className="mip-ui-filter-actions">{actions}</div>}
  </section>
);

export interface FilterGroupProps {
  readonly label: string;
  readonly htmlFor?: string;
  readonly children: React.ReactNode;
}

export const FilterGroup: React.FC<FilterGroupProps> = ({ label, htmlFor, children }) => (
  <div className="mip-ui-filter-group">
    {htmlFor ? (
      <label htmlFor={htmlFor} className="mip-ui-filter-label">
        {label}
      </label>
    ) : (
      <span className="mip-ui-filter-label">{label}</span>
    )}
    {children}
  </div>
);

