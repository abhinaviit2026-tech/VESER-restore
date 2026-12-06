'use strict';

const vscode = require('vscode');
const fs = require('fs');
const path = require('path');

let terminalTail = [];
let writeTimer;

function rootPath() {
  const configured = vscode.workspace.getConfiguration('vesper').get('workspaceRoot', '').trim();
  if (configured) return configured;
  const folders = vscode.workspace.workspaceFolders || [];
  const vesper = folders.find(folder => folder.name.toLowerCase() === 'veser' || folder.name.toLowerCase() === 'vesper');
  return (vesper || folders[0])?.uri.fsPath || '';
}

function diagnosticSnapshot(uri) {
  if (!uri) return [];
  return vscode.languages.getDiagnostics(uri).slice(0, 100).map(([range, diagnostic]) => ({
    severity: ['error', 'warning', 'information', 'hint'][diagnostic.severity] || String(diagnostic.severity),
    message: diagnostic.message,
    source: diagnostic.source || '',
    code: typeof diagnostic.code === 'object' ? diagnostic.code.value : diagnostic.code,
    line: range.start.line + 1,
    column: range.start.character + 1
  }));
}

function snapshot() {
  const editor = vscode.window.activeTextEditor;
  const document = editor?.document;
  const root = rootPath();
  if (!root) return null;
  const selection = editor?.selection;
  const includeSelection = vscode.workspace.getConfiguration('vesper').get('includeSelection', true);
  const selectedText = includeSelection && document && selection && !selection.isEmpty
    ? document.getText(selection).slice(0, 4000) : '';
  return {
    source: 'vesper-ide-bridge',
    captured_at: Date.now() / 1000,
    editor: document ? {
      path: document.uri.fsPath,
      relative_path: vscode.workspace.asRelativePath(document.uri, false),
      language: document.languageId,
      dirty: document.isDirty,
      line_count: document.lineCount,
      cursor: selection ? { line: selection.active.line + 1, column: selection.active.character + 1 } : null,
      selection: selectedText
    } : null,
    diagnostics: diagnosticSnapshot(document?.uri),
    terminals: vscode.window.terminals.map(terminal => ({ name: terminal.name, exit_status: terminal.exitStatus?.code ?? null })),
    terminal_tail: terminalTail.slice(-200),
    workspace: { name: vscode.workspace.name || '', folders: (vscode.workspace.workspaceFolders || []).map(x => x.uri.fsPath) }
  };
}

function writeContext() {
  if (!vscode.workspace.getConfiguration('vesper').get('enabled', true)) return;
  const data = snapshot();
  if (!data) return;
  const output = path.join(rootPath(), 'data', 'action_mode', 'ide_context.json');
  try {
    fs.mkdirSync(path.dirname(output), { recursive: true });
    const temp = `${output}.tmp`;
    fs.writeFileSync(temp, JSON.stringify(data, null, 2), 'utf8');
    fs.renameSync(temp, output);
  } catch (error) {
    console.warn('Vesper IDE context write failed:', error.message);
  }
}

function scheduleWrite() {
  clearTimeout(writeTimer);
  writeTimer = setTimeout(writeContext, 120);
}

async function captureExecution(event) {
  terminalTail.push({ terminal: event.terminal.name, command: event.execution.commandLine?.value || '', started_at: Date.now() / 1000 });
  scheduleWrite();
  try {
    let output = '';
    for await (const chunk of event.execution.read()) output = (output + chunk).slice(-16000);
    terminalTail.push({ terminal: event.terminal.name, output, finished_at: Date.now() / 1000 });
    scheduleWrite();
  } catch { /* shell integration is optional */ }
}

function activate(context) {
  context.subscriptions.push(
    vscode.commands.registerCommand('vesper.captureContext', writeContext),
    vscode.window.onDidChangeActiveTextEditor(scheduleWrite),
    vscode.window.onDidChangeTextEditorSelection(scheduleWrite),
    vscode.workspace.onDidChangeTextDocument(scheduleWrite),
    vscode.languages.onDidChangeDiagnostics(scheduleWrite),
    vscode.window.onDidOpenTerminal(scheduleWrite),
    vscode.window.onDidCloseTerminal(scheduleWrite)
  );
  if (vscode.window.onDidStartTerminalShellExecution) {
    context.subscriptions.push(vscode.window.onDidStartTerminalShellExecution(captureExecution));
  }
  writeContext();
}

function deactivate() { clearTimeout(writeTimer); writeContext(); }

module.exports = { activate, deactivate };
