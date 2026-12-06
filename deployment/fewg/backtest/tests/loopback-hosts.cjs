// Test process only: no host/Docker DNS changes or production network.
const dns = require("node:dns");
const records = { "fewg-openclaw": "127.0.0.2", "fewg-openclaw-backtest": "127.0.0.3", "fewg-reverse-proxy": "127.0.0.1" };
const lookup = dns.lookup.bind(dns);
dns.lookup = (name, options, callback) => {
  if (!Object.hasOwn(records, name)) return lookup(name, options, callback);
  const address = records[name];
  if (typeof options === "function") return options(null, address, 4);
  return options?.all ? callback(null, [{ address, family: 4 }]) : callback(null, address, 4);
};
const lookupAsync = dns.promises.lookup.bind(dns.promises);
dns.promises.lookup = async (name, options) => Object.hasOwn(records, name)
  ? options?.all ? [{ address: records[name], family: 4 }] : { address: records[name], family: 4 }
  : lookupAsync(name, options);
