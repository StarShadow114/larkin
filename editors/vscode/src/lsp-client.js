'use strict';
// Minimal JSON-RPC / LSP client for the bundled Larkin language server.
// No npm dependencies: only Node built-ins and (in extension.js) the VSCode API.
// This file is intentionally free of `require("vscode")` so it can be unit
// tested with plain `node`.

const { spawn } = require('node:child_process');

function encodeMessage(message) {
  const body = Buffer.from(JSON.stringify(message), 'utf8');
  return Buffer.concat([Buffer.from(`Content-Length: ${body.length}\r\n\r\n`, 'ascii'), body]);
}

function decodeMessages(buffer) {
  const messages = [];
  let rest = Buffer.from(buffer);
  for (;;) {
    const headerEnd = rest.indexOf('\r\n\r\n');
    if (headerEnd < 0) break;
    const header = rest.subarray(0, headerEnd).toString('ascii');
    const match = /^Content-Length:\s*(\d+)\s*$/im.exec(header);
    if (!match) throw new Error(`invalid LSP header: ${header}`);
    const length = Number(match[1]);
    const start = headerEnd + 4;
    if (rest.length < start + length) break;
    const body = rest.subarray(start, start + length).toString('utf8');
    rest = rest.subarray(start + length);
    messages.push(JSON.parse(body));
  }
  return { messages, rest };
}

class LspClient {
  constructor(options = {}) {
    this.spawn = options.spawn || spawn;
    this.command = options.command;
    this.args = options.args || [];
    this.env = options.env;
    this.cwd = options.cwd;
    this.process = null;
    this.buffer = Buffer.alloc(0);
    this.nextId = 1;
    this.pending = new Map();
    this.handlers = new Map();
    this.onError = options.onError || (() => {});
    this.onExit = options.onExit || (() => {});
    this.requestTimeoutMs = options.requestTimeoutMs || 30000;
  }

  start() {
    if (this.process) return this.process;
    this.process = this.spawn(this.command, this.args, {
      cwd: this.cwd,
      env: this.env,
      stdio: ['pipe', 'pipe', 'pipe'],
    });
    this.process.stdout.on('data', (chunk) => this._onData(chunk));
    let stderr = '';
    this.process.stderr.on('data', (chunk) => { stderr += chunk.toString('utf8'); });
    this.process.on('error', (error) => this.onError(error));
    this.process.on('close', (code, signal) => {
      this.process = null;
      for (const [id, entry] of this.pending) {
        clearTimeout(entry.timer);
        entry.reject(new Error(`language server exited (${code ?? signal})`));
        this.pending.delete(id);
      }
      this.onExit(code, signal, stderr);
    });
    return this.process;
  }

  _onData(chunk) {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    try {
      const { messages, rest } = decodeMessages(this.buffer);
      this.buffer = rest;
      for (const message of messages) this._dispatch(message);
    } catch (error) {
      this.onError(error);
      this.buffer = Buffer.alloc(0);
    }
  }

  _dispatch(message) {
    if (message.id !== undefined && (message.result !== undefined || message.error !== undefined)) {
      const entry = this.pending.get(message.id);
      if (!entry) return;
      this.pending.delete(message.id);
      clearTimeout(entry.timer);
      if (message.error) entry.reject(new Error(message.error.message || 'LSP request failed'));
      else entry.resolve(message.result);
      return;
    }
    if (message.method) {
      const handler = this.handlers.get(message.method);
      if (handler) {
        try { handler(message.params); } catch (error) { this.onError(error); }
      }
      // Server-initiated requests (workspace/configuration, etc.) are answered
      // with a null result; the Larkin server never requires a real value.
      if (message.id !== undefined && !message.result && !message.error) {
        this._write({ jsonrpc: '2.0', id: message.id, result: null });
      }
    }
  }

  _write(message) {
    if (!this.process) throw new Error('language server is not running');
    this.process.stdin.write(encodeMessage(message));
  }

  request(method, params) {
    this.start();
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`LSP request timed out: ${method}`));
      }, this.requestTimeoutMs);
      this.pending.set(id, { resolve, reject, timer });
      try { this._write({ jsonrpc: '2.0', id, method, params }); }
      catch (error) { clearTimeout(timer); this.pending.delete(id); reject(error); }
    });
  }

  notify(method, params) {
    if (!this.process) return false;
    try { this._write({ jsonrpc: '2.0', method, params }); return true; }
    catch (error) { this.onError(error); return false; }
  }

  onNotification(method, handler) { this.handlers.set(method, handler); }

  async stop() {
    if (!this.process) return;
    try { await this.request('shutdown', null); } catch (_error) { /* best effort */ }
    this.notify('exit', null);
    if (this.process) this.process.stdin.end();
  }
}

module.exports = { encodeMessage, decodeMessages, LspClient };
