import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";
globalThis.sessionStorage = { getItem: () => null, setItem: () => {} };
const source = await readFile(
  new URL("../src/api.ts", import.meta.url),
  "utf8",
);
const compiled = ts.transpileModule(source, {
  compilerOptions: {
    target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ESNext,
  },
}).outputText;
const { stream, api, ApiError } = await import(
  `data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`
);
const encoder = new TextEncoder();
let cancelled = false;
const payload =
  ': heartbeat\r\n\r\nevent: thinking\r\ndata: {"message":"正在分析"}\r\n\r\nevent: token\r\ndata: {"delta":"肥牛库存"}\r\n\r\nevent: done\r\ndata: {"session_id":"test"}\r\n\r\nevent: token\r\ndata: {"delta":"必须忽略"}\r\n\r\n';
const bytes = encoder.encode(payload);
let offset = 0;
globalThis.fetch = async () =>
  new Response(
    new ReadableStream({
      pull(controller) {
        if (offset < bytes.length) {
          controller.enqueue(bytes.slice(offset, offset + 7));
          offset += 7;
        }
      },
      cancel() {
        cancelled = true;
      },
    }),
    { headers: { "Content-Type": "text/event-stream" } },
  );
const events = [];
await stream(
  "/chat/stream",
  { session_id: "test", message: "测试" },
  (event, data) => events.push([event, data]),
  new AbortController().signal,
);
assert.deepEqual(
  events.map(([event]) => event),
  ["thinking", "token", "done"],
);
assert.equal(events[1][1].delta, "肥牛库存");
assert.equal(cancelled, true);
console.log(
  "PASS: CRLF frames, fragmented UTF-8, comment heartbeat, explicit done, reader cancellation, no post-done tokens",
);
globalThis.fetch = async () =>
  new Response(
    JSON.stringify({
      detail: { code: "LOCK_CONFLICT", message: "上一轮智能分析仍在执行中" },
    }),
    { status: 409 },
  );
await assert.rejects(
  api("/chat/stream", {}),
  (e) =>
    e instanceof ApiError &&
    e.status === 409 &&
    e.code === "LOCK_CONFLICT" &&
    e.message === "上一轮智能分析仍在执行中",
);
console.log("PASS: HTTP 409 LOCK_CONFLICT preserves server message");
globalThis.fetch = async () =>
  new Response('event: token\ndata: {"delta":"部分内容"}\n\n');
await assert.rejects(
  stream("/chat/stream", {}, () => {}, new AbortController().signal),
  /连接提前结束/,
);
console.log(
  "PASS: premature EOF reports interrupted stream without reconnecting",
);
