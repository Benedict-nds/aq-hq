import type { ReactNode } from "react";
import { ChevronDown } from "lucide-react";

/** Native keyboard behavior with AQ's shared section treatment. */
export default function Disclosure({
  title,
  children,
  className = "",
}: {
  title: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <details className={`aq-disclosure ${className}`}>
      <summary>
        <span>{title}</span>
        <ChevronDown size={18} aria-hidden="true" />
      </summary>
      <div className="aq-disclosure-body">{children}</div>
    </details>
  );
}
