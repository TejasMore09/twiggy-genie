/** Stands in the examples until the user has created a key. */
const NO_KEY = "YOUR_ACCESS_KEY";

/** What goes into `~/.cursor/mcp.json`. */
export function cursorConfig(mcpUrl: string, key: string = NO_KEY): string {
  const twiggy = { url: mcpUrl, headers: { Authorization: `Bearer ${key}` } };
  return JSON.stringify({ mcpServers: { twiggy } }, null, 2);
}
