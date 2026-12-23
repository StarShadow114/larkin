'use strict';
// End-to-end smoke test for the bundled VSCode LSP client (0.2.5-PreRelease1).
//
// Starts the real `larkin lsp` server with the same JSON-RPC framing used by
// src/extension.js, runs initialize/initialized/didOpen, requests completion,
// hover, documentSymbol and foldingRange, then shuts the server down cleanly.
// Run with `node scripts/smoke.js` from editors/vscode (or with an absolute
// path); no npm dependencies or network access are required.

const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');
const { LspClient } = require('../src/lsp-client');

const REPO_ROOT = path.resolve(__dirname, '..', '..', '..');
const command = process.env.LARKIN_LSP_COMMAND || 'python3';
const args = process.env.LARKIN_LSP_ARGS
  ? process.env.LARKIN_LSP_ARGS.split(/\s+/)
  : ['-m', 'larkin.lsp'];

async function main() {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'larkin-vscode-smoke-'));
  const source = path.join(temp, 'smoke.lk');
  fs.writeFileSync(source,
    '/// a doc comment\nfn add(a: Int, b: Int) -> Int { return a + b }\n' +
    'fn main() -> Void { println(str(add(1, 2))) }\n', 'utf8');
  const uri = 'file://' + source.replace(/\\/g, '/');
  const env = { ...process.env, PYTHONPATH: REPO_ROOT +
    (process.env.PYTHONPATH ? path.delimiter + process.env.PYTHONPATH : '') };
  const errors = [];
  const client = new LspClient({
    command, args, env, cwd: temp,
    onError: (error) => errors.push(error.message || String(error)),
  });
  let diagnosticsCount = 0;
  client.onNotification('textDocument/publishDiagnostics', (params) => {
    diagnosticsCount = (params && params.diagnostics ? params.diagnostics.length : 0);
  });

  const result = await client.request('initialize', {
    processId: process.pid,
    rootUri: 'file://' + temp.replace(/\\/g, '/'),
    capabilities: {
      textDocument: {
        completion: { completionItem: { snippetSupport: true,
          documentationFormat: ['markdown', 'plaintext'] } },
        hover: { contentFormat: ['markdown', 'plaintext'] },
      },
      workspace: { workspaceFolders: true, configuration: true },
    },
    workspaceFolders: [{ uri: 'file://' + temp.replace(/\\/g, '/'), name: 'smoke' }],
    initializationOptions: { larkin: { light: false, project_analysis: true } },
  });
  if (!result || !result.capabilities) throw new Error('initialize returned no capabilities');
  const capabilities = result.capabilities;
  for (const key of ['completionProvider', 'hoverProvider', 'definitionProvider',
                     'documentSymbolProvider', 'foldingRangeProvider']) {
    if (!capabilities[key]) throw new Error(`missing capability ${key}`);
  }
  client.notify('initialized', {});
  client.notify('workspace/didChangeConfiguration', { settings: { larkin: { lang: 'en' } } });
  client.notify('textDocument/didOpen', {
    textDocument: { uri, languageId: 'larkin', version: 1,
                    text: fs.readFileSync(source, 'utf8') },
  });

  const doc = { textDocument: { uri } };
  const completion = await client.request('textDocument/completion',
    { ...doc, position: { line: 2, character: 21 } });
  const items = Array.isArray(completion) ? completion : (completion && completion.items) || [];
  if (!items.length) throw new Error('completion returned no items');

  const hover = await client.request('textDocument/hover',
    { ...doc, position: { line: 1, character: 4 } });
  if (!hover) throw new Error('hover request failed');

  const symbols = await client.request('textDocument/documentSymbol', doc);
  if (!Array.isArray(symbols) || !symbols.length) throw new Error('documentSymbol returned nothing');

  const folding = await client.request('textDocument/foldingRange', doc);
  if (!Array.isArray(folding)) throw new Error('foldingRange returned nothing');

  // Give the server a chance to publish diagnostics for the open document.
  await new Promise((resolve) => setTimeout(resolve, 250));
  await client.stop();
  if (errors.length) throw new Error(`client errors: ${errors.join('; ')}`);
  fs.rmSync(temp, { recursive: true, force: true });
  console.log(`vscode lsp smoke passed (${items.length} completions, ` +
              `${symbols.length} symbols, ${folding.length} folding ranges, ` +
              `${diagnosticsCount} diagnostics)`);
}

main().then(() => process.exit(0)).catch((error) => {
  console.error(`vscode lsp smoke FAILED: ${error.message || error}`);
  process.exit(1);
});
