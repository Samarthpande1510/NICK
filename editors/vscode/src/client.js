"use strict";

const cp = require("child_process");

// Talks to `nk lsp`: JSON messages with a Content-Length header, over stdin and stdout.
class Client {
  constructor(command, args, { onNotification, onExit }) {
    this.waiting = new Map();
    this.nextId = 1;
    this.buffer = Buffer.alloc(0);
    this.alive = true;
    this.onNotification = onNotification;
    const stop = () => {
      if (!this.alive) return;
      this.alive = false;
      for (const { reject } of this.waiting.values()) reject(new Error("nk lsp stopped"));
      this.waiting.clear();
      onExit();
    };
    this.process = cp.spawn(command, args, { stdio: ["pipe", "pipe", "ignore"] });
    this.process.on("error", stop);
    this.process.on("exit", stop);
    this.process.stdin.on("error", stop);
    this.process.stdout.on("data", (chunk) => this.read(chunk));
  }

  read(chunk) {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    for (;;) {
      const head = this.buffer.indexOf("\r\n\r\n");
      if (head < 0) return;
      const length = Number(/Content-Length: (\d+)/i.exec(this.buffer.toString("ascii", 0, head))[1]);
      const end = head + 4 + length;
      if (this.buffer.length < end) return;
      const msg = JSON.parse(this.buffer.toString("utf8", head + 4, end));
      this.buffer = this.buffer.subarray(end);
      this.receive(msg);
    }
  }

  receive(msg) {
    if (msg.id === undefined) {
      this.onNotification(msg.method, msg.params);
      return;
    }
    const w = this.waiting.get(msg.id);
    this.waiting.delete(msg.id);
    if (!w) return;
    if (msg.error) w.reject(new Error(msg.error.message));
    else w.resolve(msg.result);
  }

  write(msg) {
    if (!this.alive) return;
    const body = Buffer.from(JSON.stringify({ jsonrpc: "2.0", ...msg }));
    this.process.stdin.write(`Content-Length: ${body.length}\r\n\r\n`);
    this.process.stdin.write(body);
  }

  notify(method, params) {
    this.write({ method, params });
  }

  request(method, params) {
    if (!this.alive) return Promise.reject(new Error("nk lsp isn't running"));
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.waiting.set(id, { resolve, reject });
      this.write({ id, method, params });
    });
  }

  async stop() {
    if (!this.alive) return;
    await this.request("shutdown", {}).catch(() => {});
    this.notify("exit", {});
  }
}

module.exports = { Client };
