import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type InputHTMLAttributes,
} from "react";

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & {
  label: string;
};
export default function PasswordField({ label, id, ...props }: Props) {
  const generated = useId();
  const inputId = id || generated;
  const input = useRef<HTMLInputElement>(null);
  const [visible, setVisible] = useState(false);
  const selection = useRef<{ start: number | null; end: number | null } | null>(
    null,
  );
  useLayoutEffect(() => {
    if (!selection.current) return;
    const field = input.current;
    field?.focus();
    const { start, end } = selection.current;
    if (start != null && end != null) field?.setSelectionRange(start, end);
    selection.current = null;
  }, [visible]);
  return (
    <div className="password-field">
      <label htmlFor={inputId}>{label}</label>
      <div className="password-control">
        <input
          {...props}
          id={inputId}
          ref={input}
          type={visible ? "text" : "password"}
        />
        <button
          type="button"
          className="password-toggle"
          disabled={props.disabled}
          aria-label={`${visible ? "Hide" : "Show"} ${label.toLowerCase()}`}
          aria-controls={inputId}
          aria-pressed={visible}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            selection.current = {
              start: input.current?.selectionStart ?? null,
              end: input.current?.selectionEnd ?? null,
            };
            setVisible((v) => !v);
          }}
        >
          {visible ? "Hide" : "Show"}
        </button>
      </div>
    </div>
  );
}
