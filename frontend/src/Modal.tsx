import { useLayoutEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

export default function Modal({
  title,
  children,
  onClose,
  canClose = true,
  className = "",
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  canClose?: boolean;
  className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  const dismissible = useRef(canClose);
  dismissible.current = canClose;
  useLayoutEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const hiddenByDisclosure = (node: HTMLElement) => {
      for (
        let parent = node.parentElement;
        parent;
        parent = parent.parentElement
      ) {
        if (
          parent instanceof HTMLDetailsElement &&
          !parent.open &&
          !(node.tagName === "SUMMARY" && node.parentElement === parent)
        )
          return true;
      }
      return false;
    };
    const nodes = () =>
      Array.from(
        ref.current?.querySelectorAll<HTMLElement>(
          'button:not(:disabled),input:not(:disabled):not([type="hidden"]),select:not(:disabled),textarea:not(:disabled),a[href],summary,[tabindex="0"]',
        ) || [],
      ).filter(
        (node) =>
          !node.closest('[hidden],[inert],[aria-hidden="true"]') &&
          node.tabIndex >= 0 &&
          !hiddenByDisclosure(node),
      );
    const focusFirst = () => {
      (nodes()[0] || ref.current)?.focus();
    };
    focusFirst();
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape" && dismissible.current) {
        event.preventDefault();
        event.stopPropagation();
        close.current();
      }
      if (event.key !== "Tab") return;
      const items = nodes(),
        first = items[0],
        last = items[items.length - 1];
      if (!items.length) {
        event.preventDefault();
        ref.current?.focus();
        return;
      }
      if (
        event.shiftKey &&
        (document.activeElement === first ||
          document.activeElement === ref.current)
      ) {
        event.preventDefault();
        last.focus();
      } else if (
        !event.shiftKey &&
        (document.activeElement === last ||
          document.activeElement === ref.current)
      ) {
        event.preventDefault();
        first.focus();
      }
    };
    const contain = (event: FocusEvent) => {
      if (!ref.current?.contains(event.target as Node)) focusFirst();
    };
    document.addEventListener("keydown", key);
    document.addEventListener("focusin", contain);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("focusin", contain);
      document.body.style.overflow = overflow;
      if (previous?.isConnected) previous.focus();
    };
  }, []);
  return createPortal(
    <div
      className="overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && canClose) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`modal ${className}`}
        ref={ref}
        tabIndex={-1}
      >
        <header>
          <div>
            <span className="eyebrow">AETHERQORE WORKSPACE</span>
            <h2>{title}</h2>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="Close dialog"
            disabled={!canClose}
            onClick={onClose}
          >
            <X aria-hidden="true" />
          </button>
        </header>
        {children}
      </div>
    </div>,
    document.body,
  );
}
