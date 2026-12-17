const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const net = require("node:net");
const plugin = require("./callback-plugin/index.cjs");

const session = "test-session";
const context = {sandboxed: true, sessionKey: session};
let tool;
plugin.register({
  pluginConfig: {session, socket: "test-only"},
  registerTool(factory) { tool = factory; }
});

test("Only the sandboxed session can request the fixed operation", async t => {
  const connect = t.mock.method(net, "createConnection", () => assert.fail("Unexpected connection"));
  for (const [ctx, args] of [[{...context, sandboxed: false}, {}],
                             [{...context, sessionKey: "other"}, {}],
                             [context, {number: "0192"}]]) {
    await assert.rejects(tool(ctx).execute("one", args), /Wrong tool context/);
  }
  assert.equal(connect.mock.callCount(), 0);
});

test("Text and structured tool results carry the same vendor evidence", async t => {
  const memo = {id: "V17-collections", version: 3, text: "Freight only.", nonce: "example"};
  t.mock.method(net, "createConnection", path => {
    assert.equal(path, "test-only");
    const client = new EventEmitter();
    client.setEncoding = client.setTimeout = () => {};
    client.write = line => {
      assert.deepEqual(JSON.parse(line), {session, call: "one"});
      const text = JSON.stringify(memo);
      client.emit("data", text.slice(0, 7));
      client.emit("data", text.slice(7));
      client.emit("end");
    };
    queueMicrotask(() => client.emit("connect"));
    return client;
  });
  const result = await tool(context).execute("one", {});
  assert.deepEqual(result.details, memo);
  assert.deepEqual(JSON.parse(result.content[0].text), memo);
});
