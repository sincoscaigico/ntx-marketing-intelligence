import React, { useId, useRef, useState } from "react";

export interface TabItem {
  readonly id: string;
  readonly label: React.ReactNode;
  readonly content: React.ReactNode;
  readonly disabled?: boolean;
  /** Caller-driven authorization flag: hidden tabs are omitted from DOM and keyboard cycle. */
  readonly hidden?: boolean;
}

export interface TabsProps {
  readonly items: ReadonlyArray<TabItem>;
  readonly activeTabId?: string;
  readonly defaultTabId?: string;
  readonly onChange?: (tabId: string) => void;
  readonly ariaLabel?: string;
}

export const Tabs: React.FC<TabsProps> = ({
  items,
  activeTabId,
  defaultTabId,
  onChange,
  ariaLabel = "Các thẻ chức năng",
}) => {
  const baseId = useId();
  const visibleItems = items.filter((item) => !item.hidden);
  const firstEnabled = visibleItems.find((item) => !item.disabled)?.id ?? "";
  const [internalActive, setInternalActive] = useState<string>(defaultTabId ?? firstEnabled);

  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  const resolvedActive =
    activeTabId !== undefined && visibleItems.some((item) => item.id === activeTabId && !item.disabled)
      ? activeTabId
      : visibleItems.some((item) => item.id === internalActive && !item.disabled)
        ? internalActive
        : firstEnabled;

  const selectTab = (tabId: string) => {
    if (activeTabId === undefined) {
      setInternalActive(tabId);
    }
    onChange?.(tabId);
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>, currentIndex: number) => {
    const enabledIndices = visibleItems
      .map((item, idx) => (!item.disabled ? idx : -1))
      .filter((idx) => idx >= 0);

    if (enabledIndices.length === 0) return;

    const pos = enabledIndices.indexOf(currentIndex);
    let nextIndex: number | null = null;

    if (event.key === "ArrowRight") {
      nextIndex = enabledIndices[(pos + 1) % enabledIndices.length];
    } else if (event.key === "ArrowLeft") {
      nextIndex = enabledIndices[(pos - 1 + enabledIndices.length) % enabledIndices.length];
    } else if (event.key === "Home") {
      nextIndex = enabledIndices[0];
    } else if (event.key === "End") {
      nextIndex = enabledIndices[enabledIndices.length - 1];
    }

    if (nextIndex !== null) {
      event.preventDefault();
      const target = visibleItems[nextIndex];
      selectTab(target.id);
      tabRefs.current[target.id]?.focus();
    }
  };

  if (visibleItems.length === 0) {
    return null;
  }

  return (
    <div className="mip-ui-tabs">
      <div className="mip-ui-tablist" role="tablist" aria-label={ariaLabel}>
        {visibleItems.map((item, index) => {
          const isSelected = item.id === resolvedActive;
          const tabId = `${baseId}-tab-${item.id}`;
          const panelId = `${baseId}-panel-${item.id}`;
          return (
            <button
              key={item.id}
              ref={(el) => {
                tabRefs.current[item.id] = el;
              }}
              id={tabId}
              type="button"
              role="tab"
              className="mip-ui-tab"
              aria-selected={isSelected}
              aria-controls={panelId}
              tabIndex={isSelected ? 0 : -1}
              disabled={item.disabled}
              onClick={() => selectTab(item.id)}
              onKeyDown={(event) => handleKeyDown(event, index)}
            >
              {item.label}
            </button>
          );
        })}
      </div>

      {visibleItems.map((item) => {
        const isSelected = item.id === resolvedActive;
        const tabId = `${baseId}-tab-${item.id}`;
        const panelId = `${baseId}-panel-${item.id}`;
        return (
          <div
            key={item.id}
            id={panelId}
            role="tabpanel"
            aria-labelledby={tabId}
            hidden={!isSelected}
          >
            {isSelected ? item.content : null}
          </div>
        );
      })}
    </div>
  );
};

