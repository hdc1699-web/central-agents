import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import "./terminal.css";

const terminal = new Terminal({
  allowProposedApi: false,
  convertEol: false,
  cursorBlink: true,
  cursorStyle: "bar",
  fontFamily: '"Cascadia Mono", "Consolas", monospace',
  fontSize: 14,
  scrollback: 5000,
  theme: {
    background: "#0e0c16",
    foreground: "#f1edf8",
    cursor: "#ff4fa3",
    cursorAccent: "#0e0c16",
    selectionBackground: "#5a467c99",
    black: "#171321",
    red: "#ff5c7c",
    green: "#50fa7b",
    yellow: "#f1fa8c",
    blue: "#66a7ff",
    magenta: "#ff79c6",
    cyan: "#8be9fd",
    white: "#f8f8f2",
    brightBlack: "#6d647d",
    brightRed: "#ff8097",
    brightGreen: "#76ff96",
    brightYellow: "#ffffaf",
    brightBlue: "#91c0ff",
    brightMagenta: "#ff9bd5",
    brightCyan: "#b2f2ff",
    brightWhite: "#ffffff"
  }
});

const fitAddon = new FitAddon();
terminal.loadAddon(fitAddon);
terminal.open(document.getElementById("terminal"));

let bridge = null;
let fitScheduled = false;

function fitTerminal() {
  if (fitScheduled) {
    return;
  }
  fitScheduled = true;
  requestAnimationFrame(() => {
    fitScheduled = false;
    fitAddon.fit();
  });
}

new QWebChannel(qt.webChannelTransport, (channel) => {
  bridge = channel.objects.terminalBridge;
  bridge.output.connect((data) => terminal.write(data));
  bridge.notice.connect((message) => {
    terminal.writeln(`\r\n\x1b[38;5;213m${message}\x1b[0m`);
  });

  terminal.onData((data) => bridge.write(data));
  terminal.onResize(({ cols, rows }) => bridge.resize(cols, rows));

  fitAddon.fit();
  bridge.ready(terminal.cols, terminal.rows);
  terminal.focus();
});

new ResizeObserver(fitTerminal).observe(document.getElementById("terminal"));
window.addEventListener("focus", () => terminal.focus());
