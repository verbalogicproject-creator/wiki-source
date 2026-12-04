import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import { mkdtemp, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const [title, pinnedId, language = "en"] = process.argv.slice(2);
if (!/^[a-z][a-z0-9-]{0,18}$/.test(language)) throw Error("Invalid wiki language");
const wiki = language + ".wikipedia.org";
const folder = await mkdtemp(join(tmpdir(), "wiki-source-mcp-"));
const config = join(folder, "config.json");
const client = new Client({ name: "wiki-source-reader", version: "0.3.0" });
async function call(name, args) {
  const result = await client.callTool({ name, arguments: args });
  if (result.isError) throw new Error(result.content[0].text);
  return result.structuredContent;
}
try {
  await writeFile(config, JSON.stringify({defaultWiki: wiki, allowWikiManagement: false,
    wikis: { [wiki]: {sitename: "Wikipedia", server: "https://" + wiki,
                      articlepath: "/wiki", scriptpath: "/w", readOnly: true} }}));
  await client.connect(new StdioClientTransport({
    command: process.execPath, stderr: "inherit",
    args: [fileURLToPath(new URL("node_modules/@professional-wiki/mediawiki-mcp-server/dist/index.js", import.meta.url))],
    env: {CONFIG: config, MCP_CONTENT_MAX_BYTES: "12000000"}, maxBufferSize: 64000000,
  }));
  const revisionId = pinnedId ? Number(pinnedId) :
    (await call("get-page-history", { title })).revisions[0].revisionId;
  const page = await call("get-revision", { revisionId, content: "html", metadata: true });
  if (page.revisionId !== revisionId || !page.html || !page.pageId || page.truncation)
    throw new Error("Incomplete pinned revision content");
  process.stdout.write(JSON.stringify(page));
} finally {
  await client.close();
  await rm(folder, { recursive: true, force: true });
}
