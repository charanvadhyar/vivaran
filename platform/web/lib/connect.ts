/** One-click "add Vivaran" links for the apps that have them. Each opens the app with Vivaran's
    name and address filled in; the user confirms there, then signs in to Vivaran and presses Allow. */

export function connectorUrl(): string {
  return `${(process.env.SITE_URL ?? "http://localhost:3000").replace(/\/$/, "")}/mcp`;
}

/** Claude (web, desktop, mobile): opens Connectors with the "Add custom connector" form filled in. */
export function addToClaude(url = connectorUrl()): string {
  const q = new URLSearchParams({ modal: "add-custom-connector", connectorName: "Vivaran", connectorUrl: url });
  return `https://claude.ai/customize/connectors?${q}`;
}

/** Cursor: its install link takes the server config as base64 JSON. */
export function addToCursor(url = connectorUrl()): string {
  const config = Buffer.from(JSON.stringify({ url })).toString("base64");
  return `https://cursor.com/install-mcp?name=vivaran&config=${encodeURIComponent(config)}`;
}

/** VS Code: a redirect page that opens VS Code's MCP install prompt. */
export function addToVsCode(url = connectorUrl()): string {
  return `https://insiders.vscode.dev/redirect/mcp/install?name=vivaran&config=${encodeURIComponent(JSON.stringify({ type: "http", url }))}`;
}
