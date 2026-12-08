/** Display-only substitutions. Canonical IDs and stored text remain unchanged. */
export function readableReferences(text: string, known: { id: string; reference?: string }[]) {
  const labels = new Map(known.filter(row => row.reference).map(row => [row.id, row.reference!]));
  return text
    .replace(/\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi, id => labels.get(id) || id)
    .replace(/\b[0-9a-f]{40}\b/gi, hash => hash.slice(0, 7));
}
