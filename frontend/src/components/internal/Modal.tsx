import React, { useId, useRef } from "react";
import { useDialogAccessibility } from "./DialogBase";

export interface ModalProps {
  readonly isOpen: boolean;
  readonly title: string;
  readonly description?: string;
  readonly size?: "sm" | "md" | "lg";
  readonly closeOnBackdrop?: boolean;
  readonly closeOnEscape?: boolean;
  readonly onClose: () => void;
  readonly footer?: React.ReactNode;
  readonly children: React.ReactNode;
}

export const Modal: React.FC<ModalProps> = ({
  isOpen,
  title,
  description,
  size = "md",
  closeOnBackdrop = true,
  closeOnEscape = true,
  onClose,
  footer,
  children,
}) => {
  const titleId = useId();
  const descriptionId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);

  useDialogAccessibility(dialogRef, {
    isOpen,
    onClose,
    closeOnEscape,
  });

  if (!isOpen) return null;

  return (
    <div
      className="mip-ui-overlay mip-ui-portal-root"
      onMouseDown={(event) => {
        if (closeOnBackdrop && event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        ref={dialogRef}
        className={`mip-ui-modal mip-ui-modal-${size}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        tabIndex={-1}
      >
        <div className="mip-ui-dialog-header">
          <div>
            <h2 id={titleId} className="mip-ui-dialog-title">
              {title}
            </h2>
            {description && (
              <p id={descriptionId} className="mip-ui-dialog-description">
                {description}
              </p>
            )}
          </div>
          <button
            type="button"
            className="mip-ui-dialog-close"
            aria-label="Đóng hộp thoại"
            onClick={onClose}
          >
            <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M5 5l10 10M15 5L5 15" strokeLinecap="round" />
            </svg>
          </button>
        </div>
        <div className="mip-ui-dialog-body">{children}</div>
        {footer && <div className="mip-ui-dialog-footer">{footer}</div>}
      </div>
    </div>
  );
};

