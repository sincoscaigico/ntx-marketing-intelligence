import React from "react";
import { Modal } from "./Modal";

export interface ConfirmDialogProps {
  readonly isOpen: boolean;
  readonly title: string;
  readonly description: string;
  readonly confirmLabel?: string;
  readonly cancelLabel?: string;
  readonly tone?: "default" | "danger";
  readonly isConfirming?: boolean;
  readonly onConfirm: () => void;
  readonly onCancel: () => void;
  readonly children?: React.ReactNode;
}

/**
 * Reusable confirmation dialog built on top of `Modal`.
 * Supports destructive action styling and submission lock; performs zero API operations itself.
 */
export const ConfirmDialog: React.FC<ConfirmDialogProps> = ({
  isOpen,
  title,
  description,
  confirmLabel = "Xác nhận",
  cancelLabel = "Hủy",
  tone = "default",
  isConfirming = false,
  onConfirm,
  onCancel,
  children,
}) => (
  <Modal
    isOpen={isOpen}
    title={title}
    description={description}
    size="sm"
    closeOnBackdrop={!isConfirming}
    closeOnEscape={!isConfirming}
    onClose={onCancel}
    footer={
      <>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={onCancel}
          disabled={isConfirming}
        >
          {cancelLabel}
        </button>
        <button
          type="button"
          className={`btn btn-sm ${tone === "danger" ? "mip-ui-btn-danger" : "btn-primary"}`}
          onClick={onConfirm}
          disabled={isConfirming}
          aria-busy={isConfirming}
        >
          {isConfirming ? "Đang xử lý..." : confirmLabel}
        </button>
      </>
    }
  >
    {children}
  </Modal>
);

