/** Stands in the examples until the user has created a key. */
const NO_KEY = "YOUR_ACCESS_KEY";

/** Where Cursor keeps the settings, by its documentation. */
export const CURSOR_FILE = {
  windows: String.raw`C:\Users\<you>\.cursor\mcp.json`,
  others: "~/.cursor/mcp.json",
};

/** What goes into that file. */
export function cursorConfig(mcpUrl: string, key: string = NO_KEY): string {
  const twiggy = { url: mcpUrl, headers: { Authorization: `Bearer ${key}` } };
  return JSON.stringify({ mcpServers: { twiggy } }, null, 2);
}
