'use strict';
// Larkin language support for VSCode (0.2.5-PreRelease1).
//
// Starts `larkin lsp` as a child process and bridges it to VSCode through a
// small JSON-RPC client (src/lsp-client.js). No npm dependencies: the
// extension is deliberately written from scratch with Node built-ins, like the
// compiler itself. Syntax highlighting is TextMate-based (syntaxes/*.json).

const vscode = require('vscode');
const path = require('node:path');
const { LspClient } = require('./lsp-client');

const LANGUAGES = ['larkin', 'vas', 'larkinconfig'];
const SELECTOR = LANGUAGES.map((language) => ({ language, scheme: 'file' }));

let client = null;
let diagnostics = null;
let output = null;
let status = 'stopped';

function config() { return vscode.workspace.getConfiguration('larkin'); }

function settings() {
  const c = config();
  return {
    lang: c.get('lang', ''),
    light: c.get('light', false),
    diagnostics_on_change: c.get('diagnosticsOnChange', true),
    project_analysis: c.get('projectAnalysis', true),
  };
}

function serverEnvironment(root) {
  const env = { ...process.env };
  const toolchain = config().get('toolchainRoot', '');
  const project = config().get('projectRoot', '');
  if (toolchain) env.LARKIN_ROOT = toolchain;
  if (project) env.LARKIN_PROJECT = project;
  else if (root) env.LARKIN_PROJECT = root;
  const lang = config().get('lang', '');
  if (lang) env.LARKIN_LANG = lang;
  return env;
}

function rootUri() {
  const folder = vscode.workspace.workspaceFolders?.[0];
  return folder ? folder.uri.toString() : null;
}

function rootPath() {
  const folder = vscode.workspace.workspaceFolders?.[0];
  return folder ? folder.uri.fsPath : null;
}

function clientCapabilities() {
  return {
    textDocument: {
      synchronization: { dynamicRegistration: false, willSave: false, didSave: true },
      completion: {
        completionItem: {
          snippetSupport: true,
          documentationFormat: ['markdown', 'plaintext'],
          insertReplaceSupport: false,
        },
      },
      hover: { contentFormat: ['markdown', 'plaintext'] },
      publishDiagnostics: { relatedInformation: false },
    },
    workspace: { workspaceFolders: true, configuration: true },
  };
}

async function start(context) {
  const c = config();
  if (!c.get('lsp.enabled', true)) { status = 'disabled'; return; }
  const root = rootPath();
  const command = c.get('lsp.command', 'larkin');
  const args = c.get('lsp.args', ['lsp']);
  output = output || vscode.window.createOutputChannel('Larkin Language Server');
  output.appendLine(`[client] starting ${command} ${args.join(' ')}`);
  client = new LspClient({
    command,
    args,
    env: serverEnvironment(root),
    cwd: root || undefined,
    onError: (error) => output.appendLine(`[error] ${error.message || error}`),
    onExit: (code, _signal, stderr) => {
      output.appendLine(`[client] server exited (${code})`);
      if (stderr) output.appendLine(stderr.trimEnd());
      status = 'stopped';
    },
  });
  client.onNotification('textDocument/publishDiagnostics', (params) => {
    publishDiagnostics(params);
  });
  client.onNotification('window/showMessage', (params) => {
    vscode.window.showInformationMessage(params && params.message ? params.message : 'Larkin');
  });
  try {
    client.start();
    const folders = (vscode.workspace.workspaceFolders || []).map((folder) => ({
      uri: folder.uri.toString(), name: folder.name,
    }));
    await client.request('initialize', {
      processId: process.pid,
      rootUri: rootUri(),
      rootPath: root,
      capabilities: clientCapabilities(),
      workspaceFolders: folders,
      initializationOptions: { larkin: settings() },
    });
    client.notify('initialized', {});
    client.notify('workspace/didChangeConfiguration', { settings: { larkin: settings() } });
    status = 'running';
    // Send already-open documents: the server may have started after the files.
    for (const document of vscode.workspace.textDocuments) {
      if (LANGUAGES.includes(document.languageId)) didOpen(document);
    }
  } catch (error) {
    status = 'error';
    output.appendLine(`[client] initialize failed: ${error.message || error}`);
    vscode.window.showWarningMessage(`Larkin language server failed to start: ${error.message || error}`);
  }
}

async function stop() {
  if (!client) return;
  const current = client;
  client = null;
  try { await current.stop(); } catch (_error) { /* best effort */ }
  status = 'stopped';
  diagnostics?.clear();
}

async function restart(context) {
  await stop();
  await start(context);
  vscode.window.showInformationMessage(`Larkin language server: ${status}`);
}

function publishDiagnostics(params) {
  if (!diagnostics || !params || !params.uri) return;
  const uri = vscode.Uri.parse(params.uri);
  const items = (params.diagnostics || []).map((d) => {
    const item = new vscode.Diagnostic(range(d.range), d.message || '', severity(d.severity));
    item.code = d.code;
    item.source = d.source || 'larkin';
    return item;
  });
  diagnostics.set(uri, items);
}

function range(r) {
  const start = r?.start || {};
  const end = r?.end || start;
  return new vscode.Range(start.line || 0, start.character || 0,
                          end.line || start.line || 0, end.character || start.character || 0);
}

function position(p) { return new vscode.Position(p.line, p.character); }

function severity(value) {
  switch (value) {
    case 1: return vscode.DiagnosticSeverity.Error;
    case 2: return vscode.DiagnosticSeverity.Warning;
    case 3: return vscode.DiagnosticSeverity.Information;
    case 4: return vscode.DiagnosticSeverity.Hint;
    default: return vscode.DiagnosticSeverity.Error;
  }
}

function didOpen(document) {
  client?.notify('textDocument/didOpen', {
    textDocument: {
      uri: document.uri.toString(), languageId: document.languageId,
      version: document.version, text: document.getText(),
    },
  });
}

function didChange(event) {
  const document = event.document;
  if (!client || !LANGUAGES.includes(document.languageId)) return;
  // textDocumentSync.change = 2 (incremental) in the Larkin server.
  const changes = event.contentChanges.map((change) => ({
    range: change.range
      ? { start: { line: change.range.start.line, character: change.range.start.character },
          end: { line: change.range.end.line, character: change.range.end.character } }
      : undefined,
    rangeLength: change.rangeLength,
    text: change.text,
  }));
  client.notify('textDocument/didChange', {
    textDocument: { uri: document.uri.toString(), version: document.version },
    contentChanges: changes,
  });
}

function didSave(document) {
  client?.notify('textDocument/didSave', {
    textDocument: { uri: document.uri.toString() }, text: document.getText(),
  });
}

function didClose(document) {
  client?.notify('textDocument/didClose', {
    textDocument: { uri: document.uri.toString() },
  });
}

function markdown(value) {
  if (value === undefined || value === null) return '';
  if (typeof value === 'string') return new vscode.MarkdownString(value);
  if (Array.isArray(value)) return value.map((v) => markdown(v).value || '').join('\n\n');
  if (typeof value === 'object') {
    if (typeof value.value === 'string') {
      return value.kind === 'markdown' ? new vscode.MarkdownString(value.value)
                                       : new vscode.MarkdownString().appendText(value.value);
    }
    if (typeof value.language === 'string' && typeof value.value === 'string') {
      return new vscode.MarkdownString(`\`\`\`${value.language}\n${value.value}\n\`\`\``);
    }
  }
  return new vscode.MarkdownString(String(value));
}

function completionKind(kind) {
  const table = [vscode.CompletionItemKind.Text, vscode.CompletionItemKind.Method,
    vscode.CompletionItemKind.Function, vscode.CompletionItemKind.Constructor,
    vscode.CompletionItemKind.Field, vscode.CompletionItemKind.Variable,
    vscode.CompletionItemKind.Class, vscode.CompletionItemKind.Interface,
    vscode.CompletionItemKind.Module, vscode.CompletionItemKind.Property,
    vscode.CompletionItemKind.Unit, vscode.CompletionItemKind.Value,
    vscode.CompletionItemKind.Enum, vscode.CompletionItemKind.Keyword,
    vscode.CompletionItemKind.Snippet, vscode.CompletionItemKind.Color,
    vscode.CompletionItemKind.File, vscode.CompletionItemKind.Reference,
    vscode.CompletionItemKind.Folder, vscode.CompletionItemKind.EnumMember,
    vscode.CompletionItemKind.Constant, vscode.CompletionItemKind.Struct,
    vscode.CompletionItemKind.Event, vscode.CompletionItemKind.Operator,
    vscode.CompletionItemKind.TypeParameter];
  return table[kind - 1] || vscode.CompletionItemKind.Text;
}

function symbolKind(kind) {
  const table = [vscode.SymbolKind.File, vscode.SymbolKind.Module,
    vscode.SymbolKind.Namespace, vscode.SymbolKind.Package, vscode.SymbolKind.Class,
    vscode.SymbolKind.Method, vscode.SymbolKind.Property, vscode.SymbolKind.Field,
    vscode.SymbolKind.Constructor, vscode.SymbolKind.Enum, vscode.SymbolKind.Interface,
    vscode.SymbolKind.Function, vscode.SymbolKind.Variable, vscode.SymbolKind.Constant,
    vscode.SymbolKind.String, vscode.SymbolKind.Number, vscode.SymbolKind.Boolean,
    vscode.SymbolKind.Array, vscode.SymbolKind.Object, vscode.SymbolKind.Key,
    vscode.SymbolKind.Null, vscode.SymbolKind.EnumMember, vscode.SymbolKind.Struct,
    vscode.SymbolKind.Event, vscode.SymbolKind.Operator, vscode.SymbolKind.TypeParameter];
  return table[kind - 1] || vscode.SymbolKind.Variable;
}

async function call(method, params) {
  if (!client) return null;
  try { return await client.request(method, params); }
  catch (error) { output?.appendLine(`[client] ${method}: ${error.message || error}`); return null; }
}

function params(document, position) {
  return { textDocument: { uri: document.uri.toString() }, position };
}

function registerProviders(context) {
  context.subscriptions.push(
    vscode.languages.registerCompletionItemProvider(SELECTOR, {
      async provideCompletionItems(document, position) {
        const result = await call('textDocument/completion', params(document, position));
        const list = Array.isArray(result) ? result : (result && result.items) || [];
        return list.map((item) => {
          const completion = new vscode.CompletionItem(item.label, completionKind(item.kind));
          completion.detail = item.detail;
          if (item.documentation) completion.documentation = markdown(item.documentation);
          if (item.insertText) {
            completion.insertText = item.insertTextFormat === 2
              ? new vscode.SnippetString(item.insertText) : item.insertText;
          }
          if (item.filterText) completion.filterText = item.filterText;
          return completion;
        });
      },
    }, '.', ':', '<', '('),
    vscode.languages.registerHoverProvider(SELECTOR, {
      async provideHover(document, position) {
        const result = await call('textDocument/hover', params(document, position));
        if (!result) return null;
        return new vscode.Hover(markdown(result.contents), result.range ? range(result.range) : undefined);
      },
    }),
    vscode.languages.registerDefinitionProvider(SELECTOR, {
      async provideDefinition(document, position) {
        const result = await call('textDocument/definition', params(document, position));
        if (!result) return null;
        const items = Array.isArray(result) ? result : [result];
        return items.map((item) => new vscode.Location(vscode.Uri.parse(item.uri), range(item.range)));
      },
    }),
    vscode.languages.registerDocumentSymbolProvider(SELECTOR, {
      async provideDocumentSymbols(document) {
        const result = await call('textDocument/documentSymbol', {
          textDocument: { uri: document.uri.toString() },
        });
        return (Array.isArray(result) ? result : []).map(convertSymbol);
      },
    }),
    vscode.languages.registerWorkspaceSymbolProvider({
      async provideWorkspaceSymbols(query) {
        const result = await call('workspace/symbol', { query: query || '' });
        return (Array.isArray(result) ? result : []).map((item) => {
          const location = item.location || {};
          const symbol = new vscode.SymbolInformation(item.name, symbolKind(item.kind),
            '', new vscode.Location(vscode.Uri.parse(location.uri || ''),
                                    range(location.range)));
          symbol.containerName = item.containerName || '';
          return symbol;
        });
      },
    }),
    vscode.languages.registerSignatureHelpProvider(SELECTOR, {
      async provideSignatureHelp(document, position) {
        const result = await call('textDocument/signatureHelp', params(document, position));
        if (!result) return null;
        const help = new vscode.SignatureHelp();
        help.signatures = (result.signatures || []).map((signature) => {
          const item = new vscode.SignatureInformation(signature.label || '');
          item.documentation = markdown(signature.documentation);
          item.parameters = (signature.parameters || []).map((p) =>
            new vscode.ParameterInformation(p.label || '', markdown(p.documentation)));
          return item;
        });
        help.activeSignature = result.activeSignature || 0;
        help.activeParameter = result.activeParameter || 0;
        return help;
      },
    }, '(', ','),
    vscode.languages.registerFoldingRangeProvider(SELECTOR, {
      async provideFoldingRanges(document) {
        const result = await call('textDocument/foldingRange', {
          textDocument: { uri: document.uri.toString() },
        });
        return (Array.isArray(result) ? result : []).map((item) =>
          new vscode.FoldingRange(item.startLine, item.endLine,
            item.kind === 'comment' ? vscode.FoldingRangeKind.Comment :
            item.kind === 'imports' ? vscode.FoldingRangeKind.Imports :
            vscode.FoldingRangeKind.Region));
      },
    }),
  );
}

function convertSymbol(item) {
  const selection = item.selectionRange || item.range || {};
  const symbol = new vscode.DocumentSymbol(item.name || '', item.detail || '',
    symbolKind(item.kind), range(item.range || selection), range(selection));
  symbol.children = (item.children || []).map(convertSymbol);
  return symbol;
}

async function activate(context) {
  diagnostics = vscode.languages.createDiagnosticCollection('larkin');
  context.subscriptions.push(diagnostics);
  context.subscriptions.push(
    vscode.commands.registerCommand('larkin.restartServer', () => restart(context)),
    vscode.commands.registerCommand('larkin.serverStatus', () =>
      vscode.window.showInformationMessage(`Larkin language server: ${status}`)),
    vscode.workspace.onDidOpenTextDocument(didOpen),
    vscode.workspace.onDidChangeTextDocument(didChange),
    vscode.workspace.onDidSaveTextDocument(didSave),
    vscode.workspace.onDidCloseTextDocument(didClose),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration('larkin')) restart(context);
    }),
  );
  registerProviders(context);
  await start(context);
}

async function deactivate() { await stop(); }

module.exports = { activate, deactivate };
