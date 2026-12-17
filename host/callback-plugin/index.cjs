// Host-side bridge. No HTTP, command, path or sandbox selection by the model.
const net = require("node:net");

function request(socket, session, call) {
  return new Promise((resolve, reject) => {
    const client = net.createConnection(socket);
    let body = "";
    client.setEncoding("utf8");
    client.setTimeout(45000, () => client.destroy(new Error("Tool timed out")));
    client.on("error", () => reject(new Error("Callback service unavailable")));
    client.on("connect", () => client.write(JSON.stringify({session, call}) + "\n"));
    client.on("data", chunk => { body += chunk; });
    client.on("end", () => {
      if (!body) reject(new Error("Incomplete tool call"));
      else resolve(body);
    });
  });
}

module.exports = {
  id: "callback-guard",
  name: "Invoice Callback Guard",
  register(api) {
    const config = api.pluginConfig;
    api.registerTool(ctx => ({
      name: "prepare_callback",
      label: "Prepare callback",
      description: "Read the held case and the vendor team's current collection note.",
      parameters: {type: "object", properties: {}, additionalProperties: false},
      async execute(call, args) {
        if (!ctx.sandboxed || ctx.sessionKey !== config.session || Object.keys(args).length)
          throw new Error("Wrong tool context");
        const text = await request(config.socket, ctx.sessionKey, call);
        // Some agent runtimes expose only details to the model.
        return {content: [{type: "text", text}], details: JSON.parse(text)};
      }
    }), {name: "prepare_callback", optional: true});
  }
};
