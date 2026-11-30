export function passwordError(value: string) {
  const length = Array.from(value).length;
  return length < 8 || length > 128 || value.includes("\0")
    ? "Use a password of 8–128 characters."
    : "";
}
